"""Jarvis — sesli asistan.

  python main.py          -> "Jarvis" ile sesli mod
  python main.py --yazi   -> klavyeden yazarak test (mikrofon gerekmez)
"""
import random
import sys

from jarvis import config, eylemler, ses
from jarvis.beyin import Beyin

KARSILAMA = ["Ne oldu?", "Efendim?"]


def isle(beyin: Beyin, wav: bytes | None = None, metin: str | None = None) -> str:
    try:
        plan = beyin.dusun(wav=wav, metin=metin)
    except Exception as hata:
        print(f"(beyin hatası: {hata})")
        return "Şu an düşünemiyorum, bağlantıda bir sorun var."
    print(f"📝 Plan: {plan.model_dump()}")
    sonuc = eylemler.uygula(plan.eylem, plan.hedef, plan.konum, plan.deger)
    if sonuc is None:            # sohbet: beynin cevabı
        cevap = plan.cevap
    elif sonuc[0]:               # başarılı: beynin doğal cevabı; saat ya da yedek yol ise gerçek sonuç
        gercek = plan.eylem == "saat" or eylemler.YEDEK_KULLANILDI
        cevap = sonuc[1] if gercek else (plan.cevap or sonuc[1])
    else:                        # başarısız: neden başarısız olduğunu söyle
        cevap = sonuc[1]
    beyin.hatirla(plan.duyulan, cevap)
    return cevap


def yazi_modu(beyin: Beyin) -> None:
    print("Yazı modu. Çıkmak için boş satır.")
    while metin := input("\nSen: ").strip():
        ses.konus(isle(beyin, metin=metin))


def ses_modu(beyin: Beyin) -> None:
    from jarvis.dinleme import Kulak
    ses.hazirla(KARSILAMA + ["Anlayamadım, tekrar söyler misin?"])
    kulak = Kulak()
    print("🎙  Dinliyorum. 'Jarvis' de. (Çıkmak için Ctrl+C)")
    while True:
        wav = kulak.uyanmayi_bekle()
        print("✨ Uyandım")
        if wav is None:  # sadece "Jarvis" dendi -> sor ve dinle
            ses.konus(random.choice(KARSILAMA))
            kulak.temizle()
            wav = kulak.komutu_kaydet()
        sure = (len(wav) - 44) / 32000 if wav else 0
        if wav is None or sure < 0.4:
            print(f"(komut gelmedi, kayıt {sure:.1f} sn)")
            kulak.temizle()
            continue
        print(f"🎤 Komut kaydı: {sure:.1f} sn (onbellek/son_komut.wav)")
        (config.ONBELLEK / "son_komut.wav").write_bytes(wav)
        ses.konus(isle(beyin, wav=wav))
        kulak.temizle()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    beyin = Beyin()
    eylemler.SECICI = beyin.klasor_sec  # belirsiz klasör adlarında birkaç adayı Gemini'ye sor
    try:
        yazi_modu(beyin) if "--yazi" in sys.argv else ses_modu(beyin)
    except KeyboardInterrupt:
        print("\nGörüşürüz.")
