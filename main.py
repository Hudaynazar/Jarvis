"""Jarvis — sesli asistan.

  python main.py          -> "Jarvis" ile sesli mod
  python main.py --yazi   -> klavyeden yazarak test (mikrofon gerekmez)
  python main.py --otomatik-baslat ac|kapat  -> Windows açılışında başlama

Konuşmalar yalnızca ekrana yazılır; ses kayıtları ve cevaplar diske kaydedilmez.
"""
import os
import random
import re
import sys
import threading
import time

from jarvis import config, ekler, ekran, eylemler, gunluk, ses, yerel, yetenekler
from jarvis.beyin import Beyin

KARSILAMA = ["Ne oldu?", "Efendim?"]
ONAYLAR = ["Tamam.", "Hemen.", "Tamamdır."]  # HIZLI_ONAY: başarılı eylemde anında söylenir
YAPAMIYORUM = "Bunu henüz yapamıyorum."
YAZMADIM = "Ekranda gördüğümü kendiliğimden bir yere yazmam. İstiyorsan ne yazacağımı söyle."
ANLAYAMADIM = "Anlayamadım, tekrar söyler misin?"


# Ekrandan okunan bir şey bağlamdayken bu eylemler, kullanıcı o sözü kendisi söylemediyse yapılmaz:
# ekrandaki yazı (hata mesajı, kötü niyetli bir sayfa) Jarvis'e bir yere yazdırıp gönderemesin (2026-12-22)
EKRAN_SONRASI = {
    "yaz": r"\byaz|\bde\b|söyle|cevap ver|mesaj|yapıştır",
    "gonder": r"gönder|yolla|ilet|\bat\b|enter",
    "claude_gorev": r"claude|klod|cloud",
    "not_al": r"\bnot|yaz|aklımda",
}


def _ekrandan_gelmis(adim, duyulan: str) -> bool:
    kalip = EKRAN_SONRASI.get(adim.eylem)
    return bool(kalip) and not re.search(kalip, duyulan.lower())


ACAN = {"uygulama_ac", "klasor_ac", "dosya_ac"}
PENCERE_ISI = {"uygulama_kapat", "kucult", "one_getir", "monitore_tasi", "yaz"}  # yeni açılan pencere gelene kadar dene


def _uygula(adim, onceki) -> tuple[bool, str]:
    """Adımı uygular. Önceki adım bir şey açtıysa pencere/ses oturumu henüz oluşmamış olabilir:
    o durumda kısa süre tekrar dener ("Discord'u aç ve ikinci monitöre taşı")."""
    sonuc = eylemler.uygula(adim.eylem, adim.hedef, adim.konum, adim.deger)
    bekle = 10 if adim.eylem in PENCERE_ISI else 3 if adim.eylem == "ses" else 0
    if sonuc[0] or not bekle or not onceki or onceki.eylem not in ACAN:
        return sonuc
    bitis = time.monotonic() + bekle
    while not sonuc[0] and time.monotonic() < bitis:
        if adim.eylem == "yaz" and "pencere bulamadım" not in sonuc[1]:
            break  # pencere var ama yazılamadı: tekrar denersek iki kez yazabilir
        time.sleep(0.5)
        sonuc = eylemler.uygula(adim.eylem, adim.hedef, adim.konum, adim.deger)
    return sonuc


def isle(beyin: Beyin, wav: bytes | None = None, metin: str | None = None) -> tuple[str, dict]:
    """Komutu anlar ve adımları sırayla uygular. (söylenecek cevap, aşama süreleri) döndürür."""
    sureler = {}
    ekler.sohbet_degisti = False
    t = time.perf_counter()
    plan = yerel.anla(wav) if wav else None  # sık komutlar: internetsiz, ~0,3 sn
    if plan:
        sureler["yerel"] = time.perf_counter() - t
        gunluk.kaydet("yerel komut")
    ses.baglan()  # cevap hazır olduğunda ses bağlantısı da hazır olsun
    try:
        plan = plan or beyin.dusun(wav=wav, metin=metin)
    except Exception as hata:
        print(f"(beyin hatası: {hata})")
        gunluk.hata("beyin", hata)
        if getattr(hata, "code", None) in (429, 503) or isinstance(hata, TimeoutError):
            return "Google'ın ücretsiz sunucuları şu an çok yoğun, birazdan tekrar dener misin?", sureler
        return "Şu an düşünemiyorum, bağlantıda bir sorun var.", sureler
    if "yerel" not in sureler:
        sureler["beyin"] = time.perf_counter() - t
    print(f"📝 {'Yerel plan' if 'yerel' in sureler else 'Plan'}: {plan.duyulan!r} -> " + " | ".join(
        f"{a.eylem}({', '.join(x for x in (a.hedef, a.konum, a.deger) if x)})" for a in plan.adimlar))

    ses.baglan()  # düşünmek uzun sürdüyse tazele (tazeyse bir şey yapmaz)
    t = time.perf_counter()
    sohbet_var = any(a.eylem == "sohbet" for a in plan.adimlar)
    ekran_baglamda = beyin.ekran_baglamda()
    sonuclar: list[tuple[bool, str, bool]] = []
    sohbet_acilamadi = False  # (başarılı, ajanın mesajı, gerçek mesaj söylensin mi)
    onceki = None
    for adim in plan.adimlar[:5]:
        if adim.eylem == "sohbet":
            continue
        if adim.eylem not in eylemler.EYLEMLER:
            # Şema buna izin vermez ama yine de: yapılmayan bir işe "yaptım" deme
            print(f"(bilinmeyen eylem: {adim.eylem})")
            gunluk.kaydet(f"bilinmeyen eylem {adim.eylem}")
            sonuclar.append((False, YAPAMIYORUM, True))
            continue
        if ekran_baglamda and _ekrandan_gelmis(adim, plan.duyulan):
            gunluk.kaydet(f"ekran sonrasi {adim.eylem} engellendi")
            if adim.eylem != "gonder":
                sonuclar.append((False, YAZMADIM, True))
            elif not sonuclar or sonuclar[-1][0]:
                sonuclar.append((True, "Göndermedim, istersen 'gönder' de.", True))
            continue
        if adim.eylem in ("yaz", "gonder") and sohbet_acilamadi:
            continue  # kişinin sohbeti açılamadı: açık olan BAŞKA sohbete yazma/gönderme (2026-12-17)
        if adim.eylem == "gonder" and ekler.sohbet_degisti:
            # Bu komutta başka birinin sohbeti açıldı: yanlış kişiye gitmesin, önce kullanıcı duysun
            sonuclar.append((True, "Doğru kişiyse 'gönder' de, göndereyim.", True))
            onceki = adim
            continue
        basarili, sonuc = _uygula(adim, onceki)
        if adim.eylem == "sohbet_ac" and not basarili:
            sohbet_acilamadi = True
        gercek = not basarili or adim.eylem in eylemler.BILGI_VEREN or eylemler.YEDEK_KULLANILDI
        if len(plan.adimlar) > 1:
            print(f"   {'✓' if basarili else '✗'} {adim.eylem}: {sonuc}")
        sonuclar.append((basarili, sonuc, gercek))
        if basarili and adim.eylem == "yaz":
            yerel.son_yaz_hedefi = adim.hedef  # tek başına "gönder" için (yalnızca bellekte)
        gunluk.kaydet(f"eylem {adim.eylem} {'tamam' if basarili else 'basarisiz'}")
        onceki = adim
    sureler["eylem"] = time.perf_counter() - t
    if "yerel" not in sureler and sonuclar and all(b for b, _, _ in sonuclar):
        yerel.ogren([a for a in plan.adimlar if a.eylem != "sohbet"])  # bir dahakine yerelde (yalnızca bellek)

    if not sonuclar:  # sohbet
        cevap = plan.cevap or ANLAYAMADIM
    elif all(b and not g for b, _, g in sonuclar):
        # hepsi başarılı: beynin doğal cevabı (ya da anında kısa onay)
        cevap = plan.cevap or " ".join(m for _, m, _ in sonuclar)
        if config.HIZLI_ONAY and not sohbet_var:
            print(f"💬 {cevap}")
            beyin.hatirla(plan.duyulan, cevap)  # bağlam için ayrıntılı cevap kalsın
            return random.choice(ONAYLAR), sureler
    elif len(sonuclar) == 1:
        cevap = sonuclar[0][1]
    else:
        # birden çok adım, en az biri başarısız ya da bilgi veriyor: her adımın gerçek sonucu
        cevap = " ".join(m for _, m, _ in sonuclar)
    beyin.hatirla(plan.duyulan, cevap, ekrandan=any(a.eylem == "ekran_bak" for a in plan.adimlar)
                   or (ekran_baglamda and not sonuclar))  # ekranla ilgili sohbet sürüyor
    return cevap, sureler


tepsi = None  # sistem tepsisi simgesi (TEPSI=1 ve sesli modda)


def durum(ad: str) -> None:
    if tepsi:
        tepsi.durum(ad)


def bildir(metin: str) -> None:
    """Zamanlayıcı ve Claude gibi arka plan işlerinden gelen haber: ekrana yaz ve söyle."""
    print(f"\n🔔 {metin}")
    eski = tepsi.son_durum if tepsi else None
    durum("konusuyor")
    ses.konus(metin)
    if eski:
        durum(eski)


def sureleri_yaz(sureler: dict, baslangic: float) -> None:
    if ses.son_ilk_ses is not None:
        sureler["ilk ses"] = ses.son_ilk_ses
    # toplam: komutun bitişinden Jarvis'in ilk sesini duyana kadar (konuşmanın uzunluğu hariç)
    bitis = ses.son_ilk_ses_ani or time.perf_counter()
    parcalar = " · ".join(f"{ad} {sn:.2f}s" for ad, sn in sureler.items())
    print(f"⏱  {parcalar} · cevaba kadar {bitis - baslangic:.2f}s")
    gunluk.kaydet(f"sure {parcalar} · cevaba kadar {bitis - baslangic:.2f}s")


def yazi_modu(beyin: Beyin) -> None:
    yetenekler.BILDIR = bildir
    ses.hazirla(ONAYLAR + [ANLAYAMADIM, ekran.BAKIYORUM])
    print("Yazı modu. Çıkmak için boş satır.")
    while metin := input("\nSen: ").strip():
        t = time.perf_counter()
        cevap, sureler = isle(beyin, metin=metin)
        ses.konus(cevap)
        sureleri_yaz(sureler, t)


def ses_modu(beyin: Beyin) -> None:
    global tepsi
    from jarvis.dinleme import Kulak
    yetenekler.BILDIR = bildir
    simdiki = {"kulak": None}
    if config.TEPSI:
        try:
            from jarvis.tepsi import Tepsi
            tepsi = Tepsi(lambda: simdiki["kulak"], lambda: (gunluk.kaydet("kapandi (tepsi)"), os._exit(0)))
        except Exception as hata:
            print(f"(tepsi simgesi açılamadı: {hata})")
    ses.baglan()
    ses.hazirla(KARSILAMA + ONAYLAR + [ANLAYAMADIM, ekran.BAKIYORUM])
    yerel.yukle()
    kulak = simdiki["kulak"] = Kulak()
    yerel.ingilizce_model_ver(kulak.vosk)  # uygulama adlarını duymak için ("Spotify'ı aç")
    kesici = kulak.soz_kesildi_mi if config.SOZ_KESME else None
    print("🎙  Dinliyorum. 'Jarvis' de. (Çıkmak için Ctrl+C" + (" ya da tepsi simgesi > Çıkış)" if tepsi else ")"))
    while True:
        try:
            durum("dinliyor")
            wav = kulak.uyanmayi_bekle()
            print("✨ Uyandım")
            durum("kayit")
            if wav is None:  # sadece "Jarvis" dendi -> sor ve dinle
                wav = sor_ve_dinle(kulak)
            sure = (len(wav) - 44) / 32000 if wav else 0
            if wav is None or sure < 0.4:
                print(f"(komut gelmedi, kayıt {sure:.1f} sn)")
                kulak.temizle()
                continue
            print(f"🎤 Komut kaydı: {sure:.1f} sn")
            baslangic = time.perf_counter()
            durum("dusunuyor")
            cevap, sureler = isle(beyin, wav=wav)
            kulak.temizle()  # düşünürken biriken sesi at; konuşurken dinlemeye temiz başla
            durum("konusuyor")
            kesildi = ses.konus(cevap, kesici=kesici)
            sureleri_yaz(sureler, baslangic)
            if not kesildi:
                kulak.temizle()
            # kesildiyse: yakalanan "Jarvis" kulak.bekleyen'de, bir sonraki tur oradan devam eder
        except KeyboardInterrupt:
            raise
        except Exception as hata:
            print(f"(hata: {type(hata).__name__}: {hata}; devam ediyorum)")
            gunluk.hata("dongu", hata)
            kulak = simdiki["kulak"] = _kulagi_toparla(kulak)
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
    gunluk.kaydet("mikrofon akisi koptu, yeniden baglaniliyor")
    while True:
        time.sleep(3)
        try:
            yeni = Kulak()
            print("🎙  Mikrofon yeniden bağlandı.")
            gunluk.kaydet("mikrofon yeniden baglandi")
            return yeni
        except Exception as hata:
            print(f"(mikrofon bekleniyor: {hata})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--otomatik-baslat" in sys.argv:  # python main.py --otomatik-baslat ac|kapat
        from jarvis.tepsi import otomatik_baslat
        print(otomatik_baslat(sys.argv[-1] in ("ac", "aç", "1", "on")))
        sys.exit()
    gunluk.kaydet(f"basladi ({'yazi' if '--yazi' in sys.argv else 'ses'} modu)")
    beyin = Beyin()
    eylemler.SECICI = beyin.klasor_sec  # belirsiz klasör adlarında birkaç adayı Gemini'ye sor
    ekran.SORAN = beyin.ekrana_bak
    try:
        yazi_modu(beyin) if "--yazi" in sys.argv else ses_modu(beyin)
    except KeyboardInterrupt:
        print("\nGörüşürüz.")
    gunluk.kaydet("kapandi")
    # Arkada iş parçacıkları kalıyor (tepsi simgesi, cevabı beklenen Gemini isteği, ses akışı) ve
    # Python bunları bekleyip açık kalıyordu: Ctrl+C'den sonra "Görüşürüz" deyip kapanmıyordu.
    # Tepsideki "Çıkış" gibi doğrudan kapat.
    if tepsi:
        try:
            tepsi.kapat()
        except Exception:
            pass
    sys.stdout.flush()
    os._exit(0)
