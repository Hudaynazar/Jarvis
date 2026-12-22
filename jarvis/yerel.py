"""Sık komutları internetsiz, Gemini'ye sormadan anlar (Vosk küçük Türkçe modeli, yalnızca işlemci).

Neden: Gemini ücretsiz katmanı yoğunken bir komut 4-7 sn sürebiliyor; "sesi kıs" gibi komutlar
burada ~0,3 sn'de çözülür. Model ekran kartı kullanmaz (oyunu etkilemez), ~60 MB.

Sınırlar (2026-12-15 ölçümü, sentetik Türkçe sesle):
- Türkçe kelimeleri çok iyi duyuyor; İngilizce uygulama adlarını duyamıyor ("Discord'u aç" ->
  "biz koyduğu ağaç", "Spotify" -> "sportif"). Bu yüzden uygulama adları, "Jarvis" için zaten açık
  olan İngilizce modelle yalnızca bilgisayardaki uygulama adlarını dinleyerek (gramer) duyulur;
  fiil ("aç", "kapat", "küçült") Türkçe modelden, adın bittiği andan sonraki kelimelerden alınır
  (2026-12-17). Türkçe sözlükte olan adlar (WhatsApp, Not Defteri, Hesap Makinesi) Türkçe modelle.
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
_en_model = None  # dinleme.Kulak'ın "Jarvis" için yüklediği İngilizce model (ingilizce_model_ver)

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


def ingilizce_model_ver(model) -> None:
    global _en_model
    _en_model = model


def _tani(model, wav: bytes, gramer: str | None = None) -> list[tuple[str, float, float, float]]:
    """(kelime, güven, başlangıç sn, bitiş sn) listesi."""
    import vosk
    tanima = vosk.KaldiRecognizer(model, 16000, gramer) if gramer else vosk.KaldiRecognizer(model, 16000)
    tanima.SetWords(True)
    tanima.AcceptWaveform(wav[44:])  # WAV başlığını atla: 16 kHz, 16 bit, tek kanal
    sonuc = json.loads(tanima.FinalResult())
    return [(k["word"], k.get("conf", 0.0), k["start"], k["end"]) for k in sonuc.get("result", [])]


def _duy(wav: bytes) -> tuple[str, list[tuple[str, float]], list[tuple[str, float, float, float]]]:
    zamanli = _tani(_model, wav)
    return " ".join(k for k, *_ in zamanli), [(k, g) for k, g, *_ in zamanli], zamanli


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
    (r"(?:biraz )?müzik (?:aç|çal|başlat)", lambda m: [_adim("spotify_cal")]),  # kaldığı yerden
    (r"(?:(?:müziği|müzik|şarkıyı|şarkı|videoyu) )?(?:başlat|oynat|devam ettir|devam et|çal)", lambda m: [_adim("medya", deger="oynat")]),
    (r"(?:sonraki şarkı(?:ya geç)?|sonraki şark[ıi](?:yı|ye|ya) geç|şarkıyı geç|sonraki şarkıyı aç)",
     lambda m: [_adim("medya", deger="sonraki")]),
    (r"(?:önceki şarkı(?:ya (?:geç|dön))?|önceki şarkıyı aç)", lambda m: [_adim("medya", deger="önceki")]),
    (r"ekran(?:ıma|a) bak|ekran(?:da|ımda) ne (?:var|yazıyor|görüyorsun)", lambda m: [_adim("ekran_bak", hedef=m[0])]),
    (r"saat kaç", lambda m: [_adim("saat")]),
    (r"(?:bugün |şu an )?(?:hava|havalar) (?:nasıl|durumu(?: nasıl)?)|hava durumu(?: nasıl)?",
     lambda m: [_adim("hava", deger="şimdi")]),
    (r"yarın (?:hava|havalar) (?:nasıl|nasıl olacak|durumu(?: nasıl)?)|yarın yağmur (?:var mı|yağacak mı)|yarın kar (?:var mı|yağacak mı)",
     lambda m: [_adim("hava", deger="1")]),
    (r"bu hafta (?:hava|havalar) (?:nasıl|nasıl olacak)", lambda m: [_adim("hava", deger="hafta")]),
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


# ---- Uygulama adı + fiil: "Spotify'ı aç", "Discord'u kapat", "Chrome'u öne getir" ----

_FIILLER = [  # (Türkçe modelin adın ardından duyduğu kısım, eylem, deger)
    (r"(?:aç|ağaç|saç|yaç|ç|başlat)", "uygulama_ac", ""),
    (r"kapat", "uygulama_kapat", ""),
    (r"(?:küçült|küçüldü|küçük|arka plana(?: al| ali)?|arkaya al|aşağı al|gizle)", "kucult", ""),
    (r"(?:öne getir|öne getirir|göster)", "one_getir", ""),
    (r"(?:\S+ )?sesini (?:kıs|azalt|düşür)", "ses", "azalt"),
    (r"(?:\S+ )?sesini (?:aç|artır|yükselt)", "ses", "artır"),
    (r"(?:\S+ )?sesini (?:kapat|sustur)", "ses", "kapat"),
    (r"(?:\S+ )?sesini yüzde " + _SAYI + _YAP, "ses", None),  # None: sayı
]
UYGULAMA_GUVEN = 0.85   # adın kelimelerini duyma güveni (İngilizce gramerde çoğunlukla 1.00)
KAPAT_GUVEN = 0.80      # "kapat" fiili için (pencere kapatılır)
_TR_DISI = {"saat", "çalıştır", "hava durumu"}  # "saat kaç", hava sorusu ile karışmasın
_MARKA = ("google ", "microsoft ", "nvidia ", "windows ")
_gramer_onbellek: tuple = (None, "", {}, None)


def _sade_ad(ad: str) -> str:
    ad = re.sub(r"\(.*?\)|[®™]", " ", ad.lower()).replace("-", " ")
    return " ".join(k for k in ad.split() if not any(c.isdigit() for c in k))


def _gramer() -> tuple[str, dict[str, str], tuple | None]:
    """İngilizce gramer (yalnızca sözlüğünde olan adlar), ad -> hedef eşlemesi, Türkçe adlar deseni."""
    global _gramer_onbellek
    from . import eylemler
    adlar = eylemler.UYGULAMA_ADLARI
    if _gramer_onbellek[0] is adlar:
        return _gramer_onbellek[1:]
    esle: dict[str, str] = {}
    tr_adlar = []
    for ad in adlar:
        sade = _sade_ad(ad)
        if not sade:
            continue
        if _en_model is not None and all(_en_model.vosk_model_find_word(k) >= 0 for k in sade.split()):
            esle.setdefault(sade, sade)
            for marka in _MARKA:  # "google chrome" -> "chrome" da
                if sade.startswith(marka) and len(sade) > len(marka):
                    esle.setdefault(sade[len(marka):], sade[len(marka):])
        if (ad not in _TR_DISI and _model is not None
                and all(_model.vosk_model_find_word(k) >= 0 for k in sade.split())):
            tr_adlar.append(sade)
    # Türkçe adın son kelimesi ek alır: "not defterini", "hesap makinesini", "whatsapp'ı"
    parcalar = []
    for ad in sorted(tr_adlar, key=len, reverse=True):
        *bas, son = ad.split()
        kok = son[:-1] if len(son) > 4 and son[-1] in "aeıioöuü" else son
        parcalar.append((re.compile(" ".join(map(re.escape, bas + [kok])) + r"[\w']*"), ad))
    tr_desen = (re.compile("(?P<ad>" + "|".join(d.pattern for d, _ in parcalar) + ") (?P<fiil>.+)"), parcalar) \
        if parcalar else None
    gramer = json.dumps(sorted(esle) + ["[unk]"], ensure_ascii=False)
    _gramer_onbellek = (adlar, gramer, esle, tr_desen)
    return gramer, esle, tr_desen


def _fiil_adimi(hedef: str, fiil: str, guven: float) -> list[Adim] | None:
    from . import eylemler
    for desen, eylem, deger in _FIILLER:
        if not (m := re.fullmatch(desen, fiil)):
            continue
        if eylem == "uygulama_kapat" and guven < KAPAT_GUVEN:
            return None
        if eylem == "uygulama_ac":
            if not eylemler.uygulama_bul(hedef):
                return None
        elif eylem in ("uygulama_kapat", "kucult", "one_getir"):
            # pencere yerelde bulunamazsa Gemini pencere listesine bakarak daha iyi seçer
            if not eylemler._pencere_bul(hedef, tepsi=eylem == "one_getir"):
                return None
        if deger is None:
            deger = str(min(100, _sayi(m["sayi"])))
        return [_adim(eylem, hedef=hedef, deger=deger)]
    return None


def _uygulama_komutu(wav: bytes, metin: str, zamanli) -> list[Adim] | None:
    gramer, esle, tr_desen = _gramer()
    # 1) Türkçe sözlükteki adlar: Türkçe model zaten doğru duyuyor
    if tr_desen and (m := tr_desen[0].fullmatch(metin)):
        n = len(m["ad"].split())
        ad_guven = min(g for _, g, *_ in zamanli[:n])
        fiil_guven = min(g for _, g, *_ in zamanli[n:])
        hedef = next(ad for desen, ad in tr_desen[1] if desen.fullmatch(m["ad"]))
        # Fiil Türkçe modelde sık düşük güvenle çıkıyor ("ağaç" 0.4); kalıba tam uyması yeterli
        if ad_guven >= GUVEN and (adim := _fiil_adimi(hedef, m["fiil"], fiil_guven)):
            return adim
    # 2) İngilizce adlar: yalnızca uygulama adlarını dinleyen İngilizce gramerle
    if _en_model is None or len(esle) == 0:
        return None
    en = _tani(_en_model, wav, gramer)
    if not en or en[0][0] == "[unk]":
        return None  # komut bir uygulama adıyla başlamıyor
    ad_kelimeleri = []
    for k, g, bas, son in en:  # baştaki ardışık kelimelerden en uzun uygulama adı
        if k == "[unk]":
            break
        ad_kelimeleri.append((k, g, bas, son))
    while ad_kelimeleri and " ".join(k for k, *_ in ad_kelimeleri) not in esle:
        ad_kelimeleri.pop()
    if not ad_kelimeleri or min(g for _, g, *_ in ad_kelimeleri) < UYGULAMA_GUVEN:
        return None
    ad_bas, ad_son = ad_kelimeleri[0][2], ad_kelimeleri[-1][3]
    if any((b + s) / 2 < ad_bas for _, _, b, s in zamanli):
        return None  # addan önce bir şey söylenmiş ("sesi kıs ve Discord'u aç")
    kuyruk = [(k, g) for k, g, b, s in zamanli if (b + s) / 2 > ad_son]
    if not kuyruk:
        return None
    hedef = esle[" ".join(k for k, *_ in ad_kelimeleri)]
    return _fiil_adimi(hedef, " ".join(k for k, _ in kuyruk), min(g for _, g in kuyruk))


# ---- Ezber: Gemini'nin çözdüğü komutlardan öğrenme (YALNIZCA BELLEKTE; kullanıcı kararı 2026-12-17) ----
# Vosk bir komutu anlayamayınca Gemini çözer. Gemini'nin planı başarıyla uygulanınca:
# 1) Vosk'un duyduğu cümle -> plan ezberlenir (aynı cümle bir daha yerelde çözülür).
# 2) Cümle "<ad> <fiil>" biçimindeyse Vosk'un o uygulamanın adını nasıl duyduğu öğrenilir
#    ("sportif ay kapat" -> "sportif ay" = spotify); sonra "sportif ayı aç", "sportif ayın sesini kıs"
#    de yerelde çalışır. Mesaj, not, dosya adı, arama gibi serbest metin içeren komutlar öğrenilmez.
# Diske hiçbir şey yazılmaz; Jarvis kapanınca ezber sıfırlanır.

EZBERLENEBILIR = {"uygulama_ac", "uygulama_kapat", "kucult", "one_getir", "monitore_tasi", "ses", "medya",
                  "saat", "hava", "discord", "zamanlayici_durum"}
_ADLI = {"uygulama_ac", "uygulama_kapat", "kucult", "one_getir", "ses"}  # hedef bir uygulama adı
EZBER_SINIRI = 300
_ezber: dict[str, list[Adim]] = {}       # Vosk'un duyduğu cümle -> adımlar
_takma_adlar: dict[str, str] = {}        # Vosk'un duyduğu ad ("sportif ay") -> uygulama ("spotify")
_son_duyulan: tuple[str, list] | None = None  # son komutta Vosk'un duyduğu (Gemini'ye gittiyse)


def _anahtar(metin: str) -> str:
    return " ".join(metin.lower().replace("'", " ").split())


def _sayi_mi(kelime: str) -> bool:
    return kelime.isdigit() or kelime in _BIRLER or kelime in _ONLAR or kelime == "yüz"


def _ezberden(metin: str, zamanli) -> tuple[list[Adim], str] | None:
    from rapidfuzz import fuzz
    anahtar = _anahtar(metin)
    if anahtar in _ezber:
        return [a.model_copy() for a in _ezber[anahtar]], "ezber"
    # Vosk aynı cümleyi her seferinde biraz farklı duyabilir: son kelime (Türkçede fiil) aynıysa
    # ve cümle çok benziyorsa aynı komut say
    son = anahtar.split()[-1]
    sayili = any(_sayi_mi(k) for k in anahtar.split())  # "yüzde kırk" ile "yüzde elli" karışmasın
    for k, adimlar in _ezber.items():
        if not sayili and k.split()[-1] == son and fuzz.ratio(k, anahtar) >= 90 \
                and not any(_sayi_mi(x) for x in k.split()):
            return [a.model_copy() for a in adimlar], "ezber"
    # Öğrenilmiş takma ad + fiil: "<ad> <fiil>" (adın kelime sayısı serbest)
    if not _takma_adlar:
        return None
    kelimeler = anahtar.split()
    for i in reversed(range(1, len(kelimeler))):  # en uzun ad önce
        ad, fiil = " ".join(kelimeler[:i]), " ".join(kelimeler[i:])
        if not any(re.fullmatch(desen, fiil) for desen, _, _ in _FIILLER):
            continue
        en_iyi = max(_takma_adlar, key=lambda t: fuzz.ratio(t, ad))
        if fuzz.ratio(en_iyi, ad) >= 85:
            guven = min([g for _, g, *_ in zamanli[i:]] or [0])
            if adimlar := _fiil_adimi(_takma_adlar[en_iyi], fiil, guven):
                return adimlar, "takma ad"
    return None


def ogren(adimlar: list[Adim]) -> None:
    """main: Gemini'nin planı başarıyla uygulandıktan sonra çağırır."""
    global _son_duyulan
    if not _son_duyulan or not adimlar or not config.YEREL_KOMUT:
        return
    metin, kelimeler = _son_duyulan
    _son_duyulan = None
    if not all(a.eylem in EZBERLENEBILIR for a in adimlar):
        return
    anahtar = _anahtar(metin)
    if len(anahtar) < 3:
        return
    if len(_ezber) >= EZBER_SINIRI:
        _ezber.pop(next(iter(_ezber)))  # en eskisi
    _ezber[anahtar] = [a.model_copy() for a in adimlar]
    # takma ad: tek adım, hedefi bir uygulama, cümle "<ad> <fiil>" ise
    if len(adimlar) == 1 and adimlar[0].eylem in _ADLI and adimlar[0].hedef.strip():
        sozcukler = anahtar.split()
        for i in reversed(range(1, len(sozcukler))):  # en uzun ad: "disk ordunun", "disk" değil
            if any(re.fullmatch(desen, " ".join(sozcukler[i:])) for desen, _, _ in _FIILLER):
                ad = " ".join(sozcukler[:i])
                if len(ad) >= 3:
                    _takma_adlar[ad] = adimlar[0].hedef.strip().lower()
                break
    gunluk.kaydet("ezber: ogrenildi")  # yalnızca olay; cümle loga yazılmaz


def _kural(metin: str) -> list[Adim] | None:
    for desen, uret in KURALLAR:
        if m := re.fullmatch(desen, metin):
            return uret(m)
    return None


def anla(wav: bytes) -> Plan | None:
    """Komutu yerel olarak anlayabildiyse planı, yoksa None (Gemini'ye gider) döndürür."""
    global _son_duyulan
    _son_duyulan = None
    if not config.YEREL_KOMUT or not wav:
        return None
    if not _hazir.wait(timeout=0.5) or _model is None:
        print("(yerel model hazır değil, Gemini'ye soruyorum)")
        return None
    try:
        metin, kelimeler, zamanli = _duy(wav)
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
    kaynak = "kural"
    if not adimlar:
        try:
            adimlar = _uygulama_komutu(wav, metin, zamanli)
        except Exception as hata:
            gunluk.hata("yerel uygulama", hata)
    if not adimlar:
        if bulunan := _ezberden(metin, zamanli):
            adimlar, kaynak = bulunan
    if not adimlar:
        _son_duyulan = (metin, kelimeler)  # Gemini çözerse öğrenilsin
        # Yalnızca ekrana (diske yazılmaz): gerçek mikrofonda neden yerelde çözülmediği görülsün
        en_dusuk = min(g for _, g in kelimeler)
        print(f"(yerel: {metin!r} duydum, en düşük güven {en_dusuk:.2f}; Gemini'ye soruyorum)")
        return None
    if kaynak != "kural":
        print("(yerel: " + {"ezber": "ezberden", "takma ad": "öğrenilmiş addan"}[kaynak] + ")")
    return Plan(duyulan=metin, adimlar=adimlar, cevap="")
