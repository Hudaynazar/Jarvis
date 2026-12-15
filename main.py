"""Jarvis — sesli asistan.

  python main.py          -> "Jarvis" ile sesli mod
  python main.py --yazi   -> klavyeden yazarak test (mikrofon gerekmez)

Konuşmalar yalnızca ekrana yazılır; ses kayıtları ve cevaplar diske kaydedilmez.
"""
import random
import sys
import threading
import time

from jarvis import config, eylemler, ses
from jarvis.beyin import Beyin

KARSILAMA = ["Ne oldu?", "Efendim?"]
ONAYLAR = ["Tamam.", "Hemen.", "Tamamdır."]  # HIZLI_ONAY: başarılı eylemde anında söylenir
YAPAMIYORUM = "Bunu henüz yapamıyorum."
ANLAYAMADIM = "Anlayamadım, tekrar söyler misin?"


def isle(beyin: Beyin, wav: bytes | None = None, metin: str | None = None) -> tuple[str, dict]:
    """Komutu anlar ve uygular. (söylenecek cevap, aşama süreleri) döndürür."""
    sureler = {}
    t = time.perf_counter()
    try:
        plan = beyin.dusun(wav=wav, metin=metin)
    except Exception as hata:
        print(f"(beyin hatası: {hata})")
        return "Şu an düşünemiyorum, bağlantıda bir sorun var.", sureler
    sureler["beyin"] = time.perf_counter() - t
    print(f"📝 Plan: {plan.model_dump()}")

    t = time.perf_counter()
    if plan.eylem == "sohbet":
        cevap = plan.cevap
    elif plan.eylem not in eylemler.EYLEMLER:
        # Şema buna izin vermez ama yine de: yapılmayan bir işe "yaptım" deme
        print(f"(bilinmeyen eylem: {plan.eylem})")
        cevap = YAPAMIYORUM
    else:
        basarili, sonuc = eylemler.uygula(plan.eylem, plan.hedef, plan.konum, plan.deger)
        # başarılıysa beynin doğal cevabı; saat ya da yedek yol ise ajanın gerçek sonucu
        gercek = not basarili or plan.eylem == "saat" or eylemler.YEDEK_KULLANILDI
        cevap = sonuc if gercek else (plan.cevap or sonuc)
        if basarili and not gercek and config.HIZLI_ONAY:
            print(f"💬 {cevap}")
            beyin.hatirla(plan.duyulan, cevap)  # bağlam için ayrıntılı cevap kalsın
            sureler["eylem"] = time.perf_counter() - t
            return random.choice(ONAYLAR), sureler
    sureler["eylem"] = time.perf_counter() - t
    beyin.hatirla(plan.duyulan, cevap)
    return cevap, sureler


def sureleri_yaz(sureler: dict, baslangic: float) -> None:
    if ses.son_ilk_ses is not None:
        sureler["ilk ses"] = ses.son_ilk_ses
    # toplam: komutun bitişinden Jarvis'in ilk sesini duyana kadar (konuşmanın uzunluğu hariç)
    bitis = ses.son_ilk_ses_ani or time.perf_counter()
    parcalar = " · ".join(f"{ad} {sn:.2f}s" for ad, sn in sureler.items())
    print(f"⏱  {parcalar} · cevaba kadar {bitis - baslangic:.2f}s")


def yazi_modu(beyin: Beyin) -> None:
    ses.hazirla(ONAYLAR + [ANLAYAMADIM])
    print("Yazı modu. Çıkmak için boş satır.")
    while metin := input("\nSen: ").strip():
        t = time.perf_counter()
        cevap, sureler = isle(beyin, metin=metin)
        ses.konus(cevap)
        sureleri_yaz(sureler, t)


def ses_modu(beyin: Beyin) -> None:
    from jarvis.dinleme import Kulak
    ses.hazirla(KARSILAMA + ONAYLAR + [ANLAYAMADIM])
    kulak = Kulak()
    kesici = kulak.soz_kesildi_mi if config.SOZ_KESME else None
    print("🎙  Dinliyorum. 'Jarvis' de. (Çıkmak için Ctrl+C)")
    while True:
        try:
            wav = kulak.uyanmayi_bekle()
            print("✨ Uyandım")
            if wav is None:  # sadece "Jarvis" dendi -> sor ve dinle
                wav = sor_ve_dinle(kulak)
            sure = (len(wav) - 44) / 32000 if wav else 0
            if wav is None or sure < 0.4:
                print(f"(komut gelmedi, kayıt {sure:.1f} sn)")
                kulak.temizle()
                continue
            print(f"🎤 Komut kaydı: {sure:.1f} sn")
            baslangic = time.perf_counter()
            cevap, sureler = isle(beyin, wav=wav)
            kulak.temizle()  # düşünürken biriken sesi at; konuşurken dinlemeye temiz başla
            kesildi = ses.konus(cevap, kesici=kesici)
            sureleri_yaz(sureler, baslangic)
            if not kesildi:
                kulak.temizle()
            # kesildiyse: yakalanan "Jarvis" kulak.bekleyen'de, bir sonraki tur oradan devam eder
        except KeyboardInterrupt:
            raise
        except Exception as hata:
            print(f"(hata: {type(hata).__name__}: {hata}; devam ediyorum)")
            kulak = _kulagi_toparla(kulak)
            kesici = kulak.soz_kesildi_mi if config.SOZ_KESME else None


def sor_ve_dinle(kulak) -> bytes | None:
    """ "Ne oldu?" der ve komutu kaydeder.
    Kulaklıkta kayıt soruyla AYNI ANDA başlar: insanlar soru bitmeden konuşmaya başlar,
    soru bitince biriken sesi silmek komutun başını (ya da tamamını) kaybettiriyordu."""
    soru = random.choice(KARSILAMA)
    kulak.temizle()  # "Jarvis"ten önceki eski sesi at
    if not config.KULAKLIK:
        ses.konus(soru)
        kulak.temizle()  # hoparlörde Jarvis'in kendi sesi mikrofona girmiş olabilir
        return kulak.komutu_kaydet()
    soran = threading.Thread(target=ses.konus, args=(soru,), daemon=True)
    soran.start()
    try:
        return kulak.komutu_kaydet()
    finally:
        soran.join()


def _kulagi_toparla(kulak):
    """Mikrofon akışı koptuysa (kulaklık çıkarıldı vb.) yeniden bağlanmayı dener."""
    from jarvis.dinleme import Kulak
    if kulak.calisiyor_mu():
        kulak.temizle()
        return kulak
    kulak.kapat()
    while True:
        time.sleep(3)
        try:
            yeni = Kulak()
            print("🎙  Mikrofon yeniden bağlandı.")
            return yeni
        except Exception as hata:
            print(f"(mikrofon bekleniyor: {hata})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    beyin = Beyin()
    eylemler.SECICI = beyin.klasor_sec  # belirsiz klasör adlarında birkaç adayı Gemini'ye sor
    try:
        yazi_modu(beyin) if "--yazi" in sys.argv else ses_modu(beyin)
    except KeyboardInterrupt:
        print("\nGörüşürüz.")
