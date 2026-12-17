"""Ek yetenekler (2026-12-17): hava durumu, Spotify'da çalma, Discord mikrofon/sağırlaştırma.
Yüklenince kendini eylemler.EYLEMLER ve BILGI_VEREN'e ekler (yetenekler.py gibi)."""
import ctypes
import ctypes.wintypes
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

from . import config, eylemler, gunluk

# ---- Hava durumu: Open-Meteo (ücretsiz, anahtar istemiyor). Yalnızca şehir adı gönderilir. ----

_KODLAR = {  # WMO hava kodları
    0: "açık", 1: "çoğunlukla açık", 2: "parçalı bulutlu", 3: "kapalı", 45: "sisli", 48: "kırağılı sisli",
    51: "hafif çiseli", 53: "çiseli", 55: "yoğun çiseli", 56: "dondurucu çiseli", 57: "dondurucu çiseli",
    61: "hafif yağmurlu", 63: "yağmurlu", 65: "şiddetli yağmurlu", 66: "dondurucu yağmurlu", 67: "dondurucu yağmurlu",
    71: "hafif karlı", 73: "karlı", 75: "yoğun karlı", 77: "kar taneli", 80: "hafif sağanak yağışlı",
    81: "sağanak yağışlı", 82: "şiddetli sağanak yağışlı", 85: "kar sağanaklı", 86: "yoğun kar sağanaklı",
    95: "gök gürültülü fırtınalı", 96: "dolu ve fırtına ihtimalli", 99: "dolu ve fırtına ihtimalli",
}
_GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
_konumlar: dict[str, tuple[float, float, str]] = {}  # yalnızca bellekte


def _getir(url: str) -> dict:
    istek = urllib.request.Request(url, headers={"User-Agent": "jarvis-asistan"})
    with urllib.request.urlopen(istek, timeout=6) as cevap:
        return json.loads(cevap.read().decode("utf-8"))


def _konum(sehir: str) -> tuple[float, float, str] | None:
    anahtar = sehir.strip().lower()
    if anahtar not in _konumlar:
        veri = _getir("https://geocoding-api.open-meteo.com/v1/search?count=1&language=tr&name="
                      + urllib.parse.quote(sehir.strip()))
        sonuc = (veri.get("results") or [None])[0]
        if not sonuc:
            return None
        _konumlar[anahtar] = (sonuc["latitude"], sonuc["longitude"], sonuc.get("name") or sehir)
    return _konumlar[anahtar]


def _derece(x: float) -> str:
    x = round(x)
    return f"eksi {-x}" if x < 0 else str(x)  # "-2" sesli okumada kaybolmasın


def _gun_adi(fark: int, gun: date) -> str:
    return {0: "bugün", 1: "yarın"}.get(fark, _GUNLER[gun.weekday()])


def hava(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: şehir (boşsa .env SEHIR). deger: "şimdi", gün farkı ("0" bugün, "1" yarın...) ya da "hafta"."""
    sehir = hedef.strip() or config.SEHIR
    if not sehir:
        return False, "Hangi şehir için bakayım? İstersen .env dosyasına SEHIR=İstanbul gibi yaz, bir daha sormam."
    try:
        yer = _konum(sehir)
        if not yer:
            return False, f"{sehir} diye bir yer bulamadım."
        enlem, boylam, ad = yer
        veri = _getir(
            "https://api.open-meteo.com/v1/forecast?timezone=auto&forecast_days=7"
            f"&latitude={enlem}&longitude={boylam}"
            "&current=temperature_2m,weather_code,wind_speed_10m"
            "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    except Exception as hata:
        gunluk.hata("hava", hata)
        return False, "Hava durumuna şu an ulaşamadım."

    gunluk_veri = veri["daily"]
    gunler = [date.fromisoformat(g) for g in gunluk_veri["time"]]

    def gun_cumlesi(i: int, kisa: bool = False) -> str:
        durum = _KODLAR.get(gunluk_veri["weather_code"][i], "")
        en_dusuk = _derece(gunluk_veri["temperature_2m_min"][i])
        en_yuksek = _derece(gunluk_veri["temperature_2m_max"][i])
        yagis = gunluk_veri["precipitation_probability_max"][i]
        if kisa:
            return f"{_GUNLER[gunler[i].weekday()]} {durum}, {en_dusuk} ile {en_yuksek} derece"
        cumle = f"{durum}, en düşük {en_dusuk}, en yüksek {en_yuksek} derece"
        if yagis is not None:
            cumle += f". Yağış ihtimali yüzde {yagis}"
        return cumle

    secim = (deger or "").strip().lower()
    if secim == "hafta":
        return True, f"{ad} için bu hafta: " + "; ".join(gun_cumlesi(i, kisa=True) for i in range(len(gunler))) + "."
    if secim in ("", "şimdi", "simdi"):
        simdi = veri["current"]
        return True, (f"{ad} şu an {_derece(simdi['temperature_2m'])} derece, "
                      f"{_KODLAR.get(simdi['weather_code'], '')}. Bugün {gun_cumlesi(0)}.")
    fark = int("".join(c for c in secim if c.isdigit()) or 0)
    if not 0 <= fark < len(gunler):
        return False, "En fazla bir hafta sonrasının havasına bakabiliyorum."
    i = gunler.index(date.today() + timedelta(days=fark)) if date.today() + timedelta(days=fark) in gunler else fark
    return True, f"{ad} için {_gun_adi(fark, gunler[i])}: {gun_cumlesi(i)}."


# ---- Uygulama içi düğmeler (UI Automation, pencere öne gelmeden) ----

def _program_penceresi(program: str):
    """Programın ana penceresi: görünür, küçültülmüş ya da tepside (gizli) olabilir."""
    from . import klavye, pencere
    user32 = ctypes.windll.user32
    adaylar = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def topla(hwnd, _):
        if user32.GetWindow(hwnd, 4) or not klavye._sinif_adi(hwnd).startswith("Chrome_WidgetWin"):
            return True  # GW_OWNER: sahibi olan yardımcı pencere
        baslik = pencere._baslik(hwnd)
        if not baslik or "overlay" in baslik.lower() or pencere._program_adi(klavye._pid(hwnd)) != program:
            return True
        kutu = ctypes.wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(kutu))
        if kutu.right - kutu.left >= 300 and kutu.bottom - kutu.top >= 200 or user32.IsIconic(hwnd):
            adaylar.append(hwnd)
        return True

    user32.EnumWindows(topla, 0)
    adaylar.sort(key=lambda h: not user32.IsWindowVisible(h))  # görünür olan önce
    return adaylar[0] if adaylar else None


def _elemanlar(hwnd: int, derinlik: int = 40) -> list:
    """(kontrol, tür, ad) listesi. Sayfa değişirken okunursa bir iki kez yeniden dener."""
    import uiautomation as auto
    for _ in range(3):
        try:
            return [(c, c.ControlTypeName, c.Name or "")
                    for c, _ in auto.WalkControl(auto.ControlFromHandle(hwnd), maxDepth=derinlik)]
        except Exception:
            time.sleep(0.4)
    return []


# ---- Spotify: arama sayfasını aç, en iyi sonucu çal (hesap/giriş gerekmez) ----
# Arama, Spotify'ın kendi "spotify:search:..." adresiyle açılır: arama kutusuna UI Automation ile
# yazmak ana sayfadayken aramayı başlatmıyordu ve arkadaki Spotify'da sonuçlar güncellenmiyordu
# (2026-12-17). Adres Spotify'ı bir an öne getirebiliyor; Jarvis odağı hemen önceki pencereye
# (oyuna) geri verir. Sonuçlar Spotify arkada kalsa da geliyor; "Çal" düğmesine arkadan basılır.

_SPOTIFY_BOS = ("spotify", "spotify free", "spotify premium")  # çalmıyorken pencere başlığı
_CAL = ("Çal", "Play")
_son_sorgu = ""


def _sonuc_dugmeleri(hwnd: int) -> list:
    """Arama sonuçlarındaki çal düğmeleri, sırayla (ilki en iyi sonuç). Sonuçlar "Arama sonuçlarını
    filtrele" listesinden sonra gelir; öncesindeki "Çal" alttaki çalarınki."""
    hepsi = _elemanlar(hwnd)
    i = next((i for i, (_, t, ad) in enumerate(hepsi)
              if t == "ListControl" and ("filtre" in ad.lower() or "filter" in ad.lower())), None)
    if i is None:
        return []
    return [(c, ad) for c, t, ad in hepsi[i:] if t == "ButtonControl" and ad.split(":")[0] in _CAL]


def _odagi_koru(onceki: int, sure: float) -> None:
    """Spotify öne geçerse odağı hemen önceki pencereye geri ver (sure boyunca izler)."""
    from . import klavye, pencere
    u = ctypes.windll.user32
    if not onceki or not u.IsWindow(onceki):
        return
    bitis = time.monotonic() + sure
    while time.monotonic() < bitis:
        on = u.GetForegroundWindow()
        if on != onceki and pencere._program_adi(klavye._pid(on)) == "spotify":
            pencere.one_getir(pencere.Pencere(onceki, klavye._pid(onceki), "", "", ""))
        time.sleep(0.03)


def spotify_cal(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: şarkı, sanatçı ya da çalma listesi adı. Spotify'da arar, en üstteki sonucu çalar."""
    global _son_sorgu
    import os
    import uiautomation as auto
    from . import klavye, pencere
    sorgu = " ".join(hedef.split())
    if not sorgu:
        return False, "Spotify'da ne çalayım?"
    u = ctypes.windll.user32
    onceki = u.GetForegroundWindow()
    if pencere._program_adi(klavye._pid(onceki)) == "spotify":
        onceki = 0  # Spotify zaten öndeyse geri verilecek bir şey yok
    hwnd = _program_penceresi("spotify")
    acikti = hwnd is not None
    gizliydi = acikti and not u.IsWindowVisible(hwnd)
    kucuktu = acikti and bool(u.IsIconic(hwnd))
    with klavye._uia():
        eski = [ad for _, ad in _sonuc_dugmeleri(hwnd)[:4]] if acikti else []
        try:
            os.startfile("spotify:search:" + urllib.parse.quote(sorgu))  # Spotify kapalıysa açar
        except OSError:
            return False, "Spotify yüklü değil gibi."
        _odagi_koru(onceki, 1.5 if acikti else 6.0)
        dugme = None
        for _ in range(40 if not acikti else 20):  # sonuçlar gelsin (eski aramanın düğmesine basılmasın)
            time.sleep(0.5)
            hwnd = hwnd or _program_penceresi("spotify")
            if not hwnd:
                continue
            sonuclar = _sonuc_dugmeleri(hwnd)
            if sonuclar and (sorgu.lower() == _son_sorgu or [ad for _, ad in sonuclar[:4]] != eski):
                time.sleep(0.4)  # liste tam otursun
                dugme = (_sonuc_dugmeleri(hwnd) or sonuclar)[0][0]
                break
        _odagi_koru(onceki, 0.1)
        if not dugme:
            return False, f"Spotify'da {sorgu} için çalınacak bir şey bulamadım."
        _son_sorgu = sorgu.lower()
        onceki_baslik = pencere._baslik(hwnd)
        dugme.GetPattern(auto.PatternId.InvokePattern).Invoke()
        for _ in range(12):
            time.sleep(0.4)
            baslik = pencere._baslik(hwnd)
            if baslik.lower() not in _SPOTIFY_BOS and baslik != onceki_baslik:
                break
    if gizliydi:
        u.ShowWindow(hwnd, 0)   # tepsiye geri
    elif kucuktu:
        u.ShowWindow(hwnd, 7)   # SW_SHOWMINNOACTIVE
    _odagi_koru(onceki, 0.1)
    baslik = pencere._baslik(hwnd)
    if baslik.lower() in _SPOTIFY_BOS:
        return False, f"Spotify'da {sorgu} aradım ama çalmaya başlamadı."
    return True, f"Çalıyorum: {baslik.replace(' - ', ', ', 1)}."


# ---- Discord: mikrofonu sustur, sağırlaştır (düğmelere arkadan basılır; kısayol gerekmez) ----

_DISCORD_DUGMELER = {"mikrofon": ("Sustur", "Mute"), "sagir": ("Sağırlaştır", "Deafen")}


def discord(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """deger: "sustur" (mikrofonu kapat) | "konuş" (mikrofonu aç) | "sağırlaştır" | "duy" (sağırlaştırmayı kaldır)."""
    import uiautomation as auto
    from . import klavye
    istek = (deger or hedef).strip().lower()
    if istek.startswith(("sağır", "sagir")):
        hangi, kapali_olsun = "sagir", True
    elif istek.startswith(("duy", "sağırlaştırmayı", "kulak")):
        hangi, kapali_olsun = "sagir", False
    elif istek.startswith(("sustur", "kapat", "mikrofonu kapat")):
        hangi, kapali_olsun = "mikrofon", True
    elif istek.startswith(("konuş", "aç", "mikrofonu aç", "susturmayı")):
        hangi, kapali_olsun = "mikrofon", False
    else:
        return False, "Discord'da ne yapayım: susturayım mı, sağırlaştırayım mı?"
    hwnd = _program_penceresi("discord")
    if not hwnd:
        return False, "Discord açık değil."
    with klavye._uia():
        dugme = next((c for c, t, ad in _elemanlar(hwnd, 30) if t == "ButtonControl"
                      and ad in _DISCORD_DUGMELER[hangi] and c.GetPattern(auto.PatternId.TogglePattern)), None)
        if not dugme:
            return False, "Discord'da o düğmeyi bulamadım."
        anahtar = dugme.GetPattern(auto.PatternId.TogglePattern)
        if bool(anahtar.ToggleState) != kapali_olsun:
            anahtar.Toggle()
            time.sleep(0.5)
        simdi = bool(anahtar.ToggleState)
    if simdi != kapali_olsun:
        return False, "Discord düğmesine bastım ama değişmedi."
    return True, {("mikrofon", True): "Mikrofonun kapalı.", ("mikrofon", False): "Mikrofonun açık.",
                  ("sagir", True): "Sağırlaştırdım.", ("sagir", False): "Sağırlaştırmayı kaldırdım."}[hangi, kapali_olsun]


# ---- WhatsApp: adı söylenen kişinin sohbetini aç (arkadan, odak çalmadan) ----
# Arama kutusuna yazılır (UI Automation ValuePattern); "Sohbetler"/"Kişiler" bölümündeki satırların
# tam adı okunur (arama, eşleşen harfleri ayrı yazı parçası yapıyor: "Ali" + " Kaya"). WhatsApp
# odak almadan birkaç saniye üste alınır (çizsin), satıra arkadan fare tıklaması gönderilir, açılan
# sohbet başlıktan doğrulanır. UIA varsayılan eylemi ve ok tuşları tutarsızdı (2026-12-17).
# Doğrulanamazsa arama TEMİZLENMEZ: bekletilen tıklama sonradan işlenirse yine doğru satıra düşsün.
# Yanlış kişiye gitme riskine karşı: eşleşme zayıfsa
# ya da iki aday çok yakınsa açılmaz; açılan sohbet mesaj kutusunun adıyla doğrulanır; bu komutta
# "gönder" denmiş olsa bile main göndermez. Kişi adları yalnızca bellekte/ekranda; loga yazılmaz.

KISI_ESIGI = 85        # adın eşleşme puanı (rapidfuzz WRatio)
sohbet_degisti = False  # main: bu komutta sohbet_ac başarılı olduysa gönder bekletilir
_KISI_BOLUMU = re.compile(r"sohbet|kişi|chat|contact", re.I)
_son_belirsiz: tuple[str, float] = ("", 0.0)  # (sorulan ad, zaman): aynı ad tekrar söylenirse birebir olanı seç


def _ilk_yazi(satir) -> str:
    import uiautomation as auto
    return next((x.Name for x, _ in auto.WalkControl(satir, maxDepth=6)
                 if x.ControlTypeName == "TextControl" and (x.Name or "").strip()), "")


def _satir_adi(satir) -> str | None:
    """Arama sonucu satırındaki sohbet adı (parçalı yazıların birleşimi). Bölüm başlığıysa None."""
    import uiautomation as auto
    # Satır > (DataItem) > Group > Group > DataItem[ad + saat] > Group > Text parçaları
    for x, d in auto.WalkControl(satir, maxDepth=5):
        if x.ControlTypeName != "DataItemControl" or d < 2:
            continue
        grup = next((g for g in x.GetChildren() if g.ControlTypeName == "GroupControl"), None)
        parcalar = [t.Name or "" for t in (grup.GetChildren() if grup else []) if t.ControlTypeName == "TextControl"]
        if parcalar:
            return "".join(parcalar).strip() or None
    return None  # "Sohbetler", "Kişiler", "Mesajlar" gibi başlık satırı


def _mesaj_kutusu(hepsi):
    return next((c for c, t, ad in hepsi if t == "EditControl" and re.search(r"sohbetine|mesaj yaz|type a message", ad, re.I)), None)


class _UsteAl:
    """Chromium/WebView2 penceresi (WhatsApp) başka pencerelerin altında tamamen kalınca ya da
    küçültülünce sayfayı çizmeyi bırakıyor; arkadan gönderilen fare tıklaması da bir sonraki çizime
    kadar BEKLETİLİYOR (2026-12-17: tıklama sonradan, arama temizlenmiş listede başka kişinin
    sohbetine düştü). Birkaç saniyeliğine odağı almadan en üste çıkarılır, sonra eski yerine
    (z sırası, küçük/gizli hali) konur. Tam ekran bir oyunla aynı monitördeyse yapmaz."""

    SWP = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE

    def __init__(self, hwnd: int):
        self.hwnd = hwnd

    def __enter__(self):
        from . import klavye
        u = ctypes.windll.user32
        self.onceki = u.GetForegroundWindow()
        self.gizliydi = not u.IsWindowVisible(self.hwnd)
        self.kucuktu = bool(u.IsIconic(self.hwnd))
        ayni_ekran = u.MonitorFromWindow(self.hwnd, 2) == u.MonitorFromWindow(self.onceki, 2)
        if klavye.tam_ekran_mi() and ayni_ekran and not klavye.onde_mi(self.hwnd):
            raise klavye.ArkadanOlmaz("oyunla aynı ekranda")
        self.ustteki = u.GetWindow(self.hwnd, 3)  # GW_HWNDPREV: geri koymak için
        if self.gizliydi or self.kucuktu:
            u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        u.SetWindowPos(self.hwnd, 0, 0, 0, 0, 0, self.SWP)  # HWND_TOP, odak almadan
        self._koru()
        return self

    def _koru(self):
        from . import klavye, pencere
        u = ctypes.windll.user32
        if self.onceki and u.GetForegroundWindow() != self.onceki and u.IsWindow(self.onceki):
            pencere.one_getir(pencere.Pencere(self.onceki, klavye._pid(self.onceki), "", "", ""))

    def __exit__(self, *_):
        u = ctypes.windll.user32
        if self.gizliydi:
            u.ShowWindow(self.hwnd, 0)  # SW_HIDE: tepsiye geri
        elif self.kucuktu:
            u.ShowWindow(self.hwnd, 7)  # SW_SHOWMINNOACTIVE
        elif self.ustteki and u.IsWindow(self.ustteki):
            u.SetWindowPos(self.hwnd, self.ustteki, 0, 0, 0, 0, self.SWP)  # eski z sırasına
        self._koru()


def _arkadan_tikla(eleman, ornek) -> bool:
    """Elemanın ortasına, pencere öne gelmeden fare tıklaması gönderir (Chromium/WebView2 çizim
    penceresine PostMessage). UIA'nın "varsayılan eylem"i WhatsApp'ın sohbet satırını açmıyor
    (2026-12-17). ornek: aynı sayfadaki herhangi bir eleman (çizen pencereyi bulmak için).
    DİKKAT: pencere çizmiyorsa (örtülü, küçük) tıklama bekletilir: önce _UsteAl."""
    from . import klavye
    u = ctypes.windll.user32
    cizen = klavye._cizen_pencere(ornek)
    if not cizen or eleman.IsOffscreen:
        return False
    hedef = u.FindWindowExW(cizen, 0, "Chrome_RenderWidgetHostHWND", None) or cizen
    r = eleman.BoundingRectangle
    nokta = ctypes.wintypes.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    u.ScreenToClient(hedef, ctypes.byref(nokta))
    alan = ctypes.wintypes.RECT()
    u.GetClientRect(hedef, ctypes.byref(alan))
    if not (0 <= nokta.x < alan.right and 0 <= nokta.y < alan.bottom):
        return False  # satır pencerenin görünen alanında değil
    lp = (nokta.y << 16) | (nokta.x & 0xFFFF)
    u.PostMessageW(hedef, 0x0200, 0, lp)  # WM_MOUSEMOVE
    u.PostMessageW(hedef, 0x0201, 1, lp)  # WM_LBUTTONDOWN
    time.sleep(0.05)
    u.PostMessageW(hedef, 0x0202, 0, lp)  # WM_LBUTTONUP
    return True


_BASLIK = re.compile(r"^(?:kişi bilgisi|profil ayrıntıları|grup bilgisi|contact info|profile details|group info)\s+(.+)$", re.I)


def _acik_sohbet(hwnd: int) -> str:
    """Açık sohbetin adı: başlıktaki "Kişi bilgisi <ad>" düğmesinden (salt okunur sohbetlerde mesaj
    kutusu yok), yoksa mesaj kutusunun adından ("<ad> sohbetine bir mesaj yazın")."""
    hepsi = _elemanlar(hwnd, 40)
    for c, t, n in hepsi:
        m = _BASLIK.match(n) if t == "ButtonControl" else None
        if m:
            return m.group(1).strip()
    kutu = _mesaj_kutusu(hepsi)
    return kutu.Name.split(" sohbetine")[0] if kutu else ""


def _ayni_sohbet(acik: str, isim: str) -> bool:
    return acik == isim or acik.startswith(isim + " ")  # kendi sohbeti: "@ad (Siz)"


def _aday_sec(ad: str, adaylar: list) -> tuple[str, object] | str:
    """(isim, satır) ya da kullanıcıya söylenecek hata metni."""
    from rapidfuzz import fuzz
    global _son_belirsiz
    kucuk = ad.casefold()
    tam = [(isim, satir) for isim, satir in adaylar if isim.casefold() == kucuk]
    uzun = [isim for isim, _ in adaylar if isim.casefold().startswith(kucuk + " ")]
    tekrar = _son_belirsiz[0] == kucuk and time.monotonic() - _son_belirsiz[1] < 120
    if len(tam) == 1 and (not uzun or tekrar):
        _son_belirsiz = ("", 0.0)
        return tam[0]  # birebir aynı ad tek (ve "Ali Kaya" gibi uzunu yok ya da soruldu, yine bu dendi)
    if len(tam) == 1:
        _son_belirsiz = (kucuk, time.monotonic())
        adlar = [tam[0][0]] + uzun[:2]
        return (f"Birden fazla {ad} var: {', '.join(adlar[:-1])} ve {adlar[-1]}. Hangisine? Tam adını söyle; "
                f"yalnızca {tam[0][0]} olansa yine {ad} de.")
    puanli = sorted(((fuzz.WRatio(kucuk, isim.casefold()), isim, satir) for isim, satir in adaylar
                     if len(isim) >= 2 and re.search(r"\w", isim)), key=lambda x: -x[0])
    tekil = []
    for puan, isim, satir in puanli:
        if isim.casefold() not in [i.casefold() for _, i, _ in tekil]:
            tekil.append((puan, isim, satir))
    if not tekil or tekil[0][0] < KISI_ESIGI:
        return f"WhatsApp'ta {ad} adında bir sohbet bulamadım."
    yakin = [i for p, i, _ in tekil[1:] if p >= KISI_ESIGI and tekil[0][0] - p < 5]
    if yakin:
        adlar = [tekil[0][1]] + yakin[:2]
        return f"Birden fazla {ad} var: {', '.join(adlar[:-1])} ve {adlar[-1]}. Hangisine? Tam adını söyle."
    return tekil[0][1], tekil[0][2]


def sohbet_ac(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: kişi ya da grup adı ("Ali"). WhatsApp'ta o sohbeti açar; yazmaz, göndermez."""
    global sohbet_degisti
    import uiautomation as auto
    from . import klavye
    ad = re.sub(r"['’](?:[aeıioöuü]|y[aeıioöuü]|n[ıiuü]n|[ıiuü]n|d[ae]|t[ae])$", "", hedef.strip())
    if not ad:
        return False, "Kime yazayım?"
    bulunan = eylemler._pencere_bul("whatsapp", tepsi=True)
    if not bulunan:
        return False, "WhatsApp açık değil."
    hwnd = bulunan[0].hwnd
    try:
        ustte = _UsteAl(hwnd)
        ustte.__enter__()  # çizsin: yoksa tıklama bekletilir (yukarıdaki açıklama)
    except klavye.ArkadanOlmaz:
        return False, "Oyun WhatsApp'la aynı ekranda açıkken sohbet değiştiremiyorum."
    temizle = True
    try:
        with klavye._uia():
            hepsi = _elemanlar(hwnd)
            # arama kutusu: mesaj kutusu olmayan yazma kutusu (içinde yazı varken adı boş görünüyor)
            ara = next((c for c, t, n in hepsi if t == "EditControl"
                        and not re.search(r"sohbetine|mesaj yaz|type a message", n, re.I)), None)
            if not ara:
                return False, "WhatsApp'ın arama kutusunu bulamadım."
            arama = ara.GetPattern(auto.PatternId.ValuePattern)
            try:
                arama.SetValue(ad)
                adaylar = []
                for _ in range(15):  # sonuçlar gelsin
                    time.sleep(0.3)
                    tablo = next((c for c, t, n in _elemanlar(hwnd) if t == "DataGridControl"
                                  and re.match(r"arama|search", n, re.I)), None)
                    if not tablo:
                        continue
                    bolum, adaylar = "", []
                    for satir in tablo.GetChildren():
                        isim = _satir_adi(satir)
                        if isim is None:
                            bolum = _ilk_yazi(satir)
                        elif _KISI_BOLUMU.search(bolum):  # "Mesajlar", "Ortak gruplar" sonuçları değil
                            adaylar.append((isim, satir))
                    if adaylar:
                        break
                secim = _aday_sec(ad, adaylar)
                if isinstance(secim, str):
                    return False, secim
                isim, satir = secim
                if not _arkadan_tikla(satir, ara):
                    return False, f"{isim} sohbetini açamadım."
                acildi = False
                for _ in range(15):
                    time.sleep(0.3)
                    if _ayni_sohbet(_acik_sohbet(hwnd), isim):  # doğru kişi mi, kesin bil
                        acildi = True
                        break
                if not acildi:
                    temizle = False  # bekletilen tıklama sonradan başka birinin satırına düşmesin
                    gunluk.kaydet("sohbet_ac: acilmadi, arama birakildi")
                    return False, f"{isim} sohbetini açamadım. WhatsApp'ta aramayı açık bıraktım."
            finally:
                if temizle:
                    try:
                        arama.SetValue("")
                    except Exception:
                        pass
            # Arkadan tıklamayla açılan sohbette imleç mesaj kutusunda görünse de yazı düşmüyor:
            # kutuya da bir kez tıklanınca sonraki "yaz" çalışıyor (2026-12-17, kendi sohbetinde denendi)
            time.sleep(0.3)
            kutu = _mesaj_kutusu(_elemanlar(hwnd, 30))
            if kutu:
                _arkadan_tikla(kutu, kutu)
                time.sleep(0.3)
    finally:
        ustte.__exit__(None, None, None)
    sohbet_degisti = True
    gunluk.kaydet("sohbet_ac: acildi")  # ad loga yazılmaz
    return True, f"{isim} sohbetini açtım."


EYLEMLER = {"hava": hava, "spotify_cal": spotify_cal, "discord": discord, "sohbet_ac": sohbet_ac}
BILGI_VEREN = {"hava", "spotify_cal", "discord", "sohbet_ac"}

eylemler.EYLEMLER.update(EYLEMLER)
eylemler.BILGI_VEREN |= BILGI_VEREN
