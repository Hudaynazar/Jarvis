"""Sık komutları internetsiz, Gemini'ye sormadan anlar (Vosk küçük Türkçe modeli, yalnızca işlemci).

Neden: Gemini ücretsiz katmanı yoğunken bir komut 4-7 sn sürebiliyor; "sesi kıs" gibi komutlar
burada ~0,3 sn'de çözülür. Model ekran kartı kullanmaz (oyunu etkilemez), ~60 MB.

Sınırlar (2026-12-15 ölçümü, sentetik Türkçe sesle):
- Türkçe kelimeleri çok iyi duyuyor; İngilizce uygulama adlarını duyamıyor ("Discord'u aç" ->
  "biz koyduğu ağaç", "Spotify" -> "sportif"). Bu yüzden uygulama adı gereken komutlar Gemini'de
  kalır; yalnızca doğru duyduğu "WhatsApp" istisna.
- Kurallar cümlenin TAMAMINA uymalı; fazladan bir şey varsa ("sesi kıs ve Discord'u aç") ya da
  Vosk bir kelimeden emin değilse None döner ve komut her zamanki gibi Gemini'ye gider.
- WhatsApp'a yazılacak mesajda her kelimeden çok emin olmalı (yanlış yazı birine gitmesin); "diye",
  "kalp koy" gibi yorum isteyen mesajlar Gemini'ye bırakılır.
"""
import json
import re
import threading

from . import config, gunluk
from .beyin import Adim, Plan

_model = None
_hazir = threading.Event()

GUVEN = 0.60         # komut kelimeleri için en düşük güven (kalıp cümlenin tamamına uymak zorunda)
_ONEMSIZ = {"ya", "yi", "yap", "al", "ali"}  # Vosk'un sık kırptığı/emin olamadığı son ekler
MESAJ_GUVEN = 0.90   # WhatsApp'a yazılacak mesajın her kelimesi için
son_yaz_hedefi = ""  # tek başına "gönder" denince nereye (yalnızca bellekte, bu oturum)


def yukle() -> None:
    """Modeli arka planda yükler (açılışı geciktirmesin). Model yoksa yerel komutlar kapalı kalır."""
    def calis():
        global _model
        yol = config.KOK / "vosk-model-tr"
        try:
            if not (yol / "final.mdl").exists() and not (yol / "am").exists():
                print("(Vosk Türkçe modeli yok; sık komutlar da Gemini'ye gidecek. kurulum.ps1 indirir.)")
                return
            import vosk
            vosk.SetLogLevel(-1)
            _model = vosk.Model(str(yol))
        except Exception as hata:
            gunluk.hata("yerel model", hata)
        finally:
            _hazir.set()
    threading.Thread(target=calis, daemon=True).start()


def _duy(wav: bytes) -> tuple[str, list[tuple[str, float]]]:
    import vosk
    tanima = vosk.KaldiRecognizer(_model, 16000)
    tanima.SetWords(True)
    tanima.AcceptWaveform(wav[44:])  # WAV başlığını atla: 16 kHz, 16 bit, tek kanal
    sonuc = json.loads(tanima.FinalResult())
    kelimeler = [(k["word"], k.get("conf", 0.0)) for k in sonuc.get("result", [])]
    return sonuc.get("text", "").strip(), kelimeler


# ---- Sayılar ("otuz beş" -> 35) ----

_BIRLER = {"sıfır": 0, "bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7,
           "sekiz": 8, "dokuz": 9}
_ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50, "altmış": 60, "yetmiş": 70,
          "seksen": 80, "doksan": 90}
_SAYI = (r"(?P<sayi>\d+|yüz|(?:" + "|".join(_ONLAR) + r")(?: (?:" + "|".join(_BIRLER) + r"))?|(?:"
         + "|".join(_BIRLER) + r"))")


def _sayi(metin: str) -> int:
    if metin.isdigit():
        return int(metin)
    if metin == "yüz":
        return 100
    toplam = 0
    for parca in metin.split():
        toplam += _ONLAR.get(parca, _BIRLER.get(parca, 0))
    return toplam


# ---- Kurallar: (düzenli ifade, adımları üreten fonksiyon). Cümlenin tamamı uymalı. ----

def _adim(eylem: str, hedef: str = "", deger: str = "") -> Adim:
    return Adim(eylem=eylem, hedef=hedef, konum="", deger=deger)


_WA = r"(?:whatsapp|vatsap|vatsapp)"
_YAP = r"(?: (?:yap|ya|yi yap|ayarla|getir|olsun))?"

KURALLAR: list[tuple[str, object]] = [
    (r"(?:sesi|ses) (?:kıs|azalt|düşür)", lambda m: [_adim("ses", deger="azalt")]),
    (r"(?:sesi|ses) (?:aç|artır|yükselt)", lambda m: [_adim("ses", deger="artır")]),
    (r"(?:sesi (?:kapat|sustur)|sessize al)", lambda m: [_adim("ses", deger="kapat")]),
    (r"(?:sesi|ses) yüzde " + _SAYI + _YAP,
     lambda m: [_adim("ses", deger=str(min(100, _sayi(m["sayi"]))))]),
    (r"(?:(?:müziği|müzik|şarkıyı|videoyu) )?(?:durdur|duraklat)|(?:müziği|şarkıyı) kapat", lambda m: [_adim("medya", deger="duraklat")]),
    (r"(?:(?:müziği|müzik|şarkıyı|şarkı|videoyu) )?(?:başlat|oynat|devam ettir|devam et|çal)", lambda m: [_adim("medya", deger="oynat")]),
    (r"(?:sonraki şarkı(?:ya geç)?|sonraki şark[ıi](?:yı|ye|ya) geç|şarkıyı geç|sonraki şarkıyı aç)",
     lambda m: [_adim("medya", deger="sonraki")]),
    (r"(?:önceki şarkı(?:ya (?:geç|dön))?|önceki şarkıyı aç)", lambda m: [_adim("medya", deger="önceki")]),
    (r"saat kaç", lambda m: [_adim("saat")]),
    (_WA + r"(?:'?[ıi])? (?:arka plana|arkaya|aşağı)(?: (?:al|ali))?|" + _WA + r"(?:'?[ıi])? küçült",
     lambda m: [_adim("kucult", hedef="whatsapp")]),
]


def _gonder_kurali(metin: str, kelimeler: list[tuple[str, float]]) -> list[Adim] | None:
    # gönder geri alınamaz: tek kelimeden çok emin olmalı
    if metin == "gönder" and son_yaz_hedefi and kelimeler[0][1] >= MESAJ_GUVEN:
        return [_adim("gonder", hedef=son_yaz_hedefi)]
    return None


# Mesajı yorumlamak gerekiyorsa (emoji, "... diye", "ona şunu söyle") Gemini daha iyi yapar
_YORUM_ISTER = re.compile(r"\b(diye|koy|emoji\w*|kalp\w*|surat\w*|şunu|bunu|söyle|de ki)\b")


def _whatsapp_yaz(metin: str, kelimeler: list[tuple[str, float]]) -> list[Adim] | None:
    m = (re.fullmatch(_WA + r"(?:'?(?:a|ya))? (?P<mesaj>.+?) yaz(?P<gonder> ve gönder)?", metin)
         or re.fullmatch(_WA + r"(?:'?(?:a|ya))? yazı? (?P<mesaj>.+?)(?P<gonder> ve gönder)?", metin))
    if not m or _YORUM_ISTER.search(m["mesaj"]) or min(g for _, g in kelimeler) < GUVEN:
        return None
    mesaj_kelimeleri = set(m["mesaj"].split())
    if any(g < MESAJ_GUVEN for k, g in kelimeler if k in mesaj_kelimeleri):
        return None  # mesajda emin olmadığı bir kelime var: yanlış yazı gitmesin
    mesaj = m["mesaj"][0].upper() + m["mesaj"][1:]
    adimlar = [_adim("yaz", hedef="whatsapp", deger=mesaj)]
    if m["gonder"]:
        adimlar.append(_adim("gonder", hedef="whatsapp"))
    return adimlar


def _kural(metin: str) -> list[Adim] | None:
    for desen, uret in KURALLAR:
        if m := re.fullmatch(desen, metin):
            return uret(m)
    return None


def anla(wav: bytes) -> Plan | None:
    """Komutu yerel olarak anlayabildiyse planı, yoksa None (Gemini'ye gider) döndürür."""
    if not config.YEREL_KOMUT or not wav:
        return None
    if not _hazir.wait(timeout=0.5) or _model is None:
        print("(yerel model hazır değil, Gemini'ye soruyorum)")
        return None
    try:
        metin, kelimeler = _duy(wav)
    except Exception as hata:
        gunluk.hata("yerel duyma", hata)
        return None
    if not metin or not kelimeler:
        return None
    metin = metin.replace("’", "'")
    adimlar = _whatsapp_yaz(metin, kelimeler)
    if adimlar is None:
        if min([g for k, g in kelimeler if k not in _ONEMSIZ] or [0]) < GUVEN:
            adimlar = None  # emin değil: aşağıda ekrana yazılıp Gemini'ye gider
        else:
            adimlar = _gonder_kurali(metin, kelimeler) or _kural(metin)
    if not adimlar:
        # Yalnızca ekrana (diske yazılmaz): gerçek mikrofonda neden yerelde çözülmediği görülsün
        en_dusuk = min(g for _, g in kelimeler)
        print(f"(yerel: {metin!r} duydum, en düşük güven {en_dusuk:.2f}; Gemini'ye soruyorum)")
        return None
    return Plan(duyulan=metin, adimlar=adimlar, cevap="")
