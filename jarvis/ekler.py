"""Ek yetenekler (2026-12-17): hava durumu, Discord mikrofon/sağırlaştırma; Spotify'da çalma (yarım).
Yüklenince kendini eylemler.EYLEMLER ve BILGI_VEREN'e ekler (yetenekler.py gibi)."""
import ctypes
import ctypes.wintypes
import json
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


# ---- Spotify: arama kutusuna yaz, en iyi sonucu çal ----

_SPOTIFY_BOS = ("spotify", "spotify free", "spotify premium")  # çalmıyorken pencere başlığı
_CAL = ("Çal", "Play")


def _sonuc_dugmeleri(hwnd: int) -> list:
    """Arama sonuçlarındaki çal düğmeleri, sırayla (ilki en iyi sonuç). Sonuçlar "Arama sonuçlarını
    filtrele" listesinden sonra gelir; öncesindeki "Çal" alttaki çalarınki."""
    hepsi = _elemanlar(hwnd)
    i = next((i for i, (_, t, ad) in enumerate(hepsi)
              if t == "ListControl" and ("filtre" in ad.lower() or "filter" in ad.lower())), None)
    if i is None:
        return []
    return [(c, ad) for c, t, ad in hepsi[i:] if t == "ButtonControl" and ad.split(":")[0] in _CAL]


class _UsteAl:
    """Spotify (Chromium) başka pencerelerin altında tamamen kalınca ya da küçültülünce sayfayı
    çizmeyi bırakıyor; arama sonuçları hiç gelmiyor (2026-12-17). Birkaç saniyeliğine odağı
    almadan en üste çıkarılır, sonra eski yerine (z sırası, küçük/gizli hali) konur.
    Tam ekran bir oyunla aynı monitördeyse oyunun üstünde belirmesin diye bunu yapmaz."""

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


def _spotify_baslik(hwnd: int) -> str:
    from . import pencere
    return pencere._baslik(hwnd)


def spotify_cal(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: şarkı, sanatçı ya da çalma listesi adı. Spotify'da arar, en üstteki sonucu çalar.
    Spotify öne gelmez (oyun oynarken de); küçültülmüş ya da tepsideyse görünmeden arkada açılır."""
    import uiautomation as auto
    from . import klavye, pencere
    sorgu = " ".join(hedef.split())
    if not sorgu:
        return False, "Spotify'da ne çalayım?"
    hwnd = _program_penceresi("spotify")
    if not hwnd:
        onceki = ctypes.windll.user32.GetForegroundWindow()
        basarili, _ = eylemler.uygula("uygulama_ac", "spotify", "")
        if not basarili:
            return False, "Spotify'ı bulamadım."
        for _ in range(40):  # açılması birkaç saniye sürer
            time.sleep(0.5)
            if hwnd := _program_penceresi("spotify"):
                break
        if not hwnd:
            return False, "Spotify açılmadı."
        if onceki and ctypes.windll.user32.GetForegroundWindow() != onceki:
            pencere.one_getir(pencere.Pencere(onceki, klavye._pid(onceki), "", "", ""))  # oyunu geri ver
    try:
        with klavye._uia(), _UsteAl(hwnd):
            kutu = None
            for _ in range(20):  # yeni açıldıysa arayüzün yüklenmesini bekle
                kutu = next((c for c, t, _ in _elemanlar(hwnd, 20) if t == "ComboBoxControl"), None)
                if kutu:
                    break
                time.sleep(0.5)
            if not kutu:
                return False, "Spotify'ın arama kutusunu bulamadım."
            deger_kalibi = kutu.GetPattern(auto.PatternId.ValuePattern)
            ayni_arama = deger_kalibi.Value.strip().lower() == sorgu.lower()
            eski_sonuclar = [ad for _, ad in _sonuc_dugmeleri(hwnd)[:4]]
            for _ in range(3):  # Spotify bazen sona fazladan bir harf ekliyor ("duman" -> "dumandad")
                deger_kalibi.SetValue("")
                time.sleep(0.4)
                deger_kalibi.SetValue(sorgu)
                time.sleep(0.6)
                if deger_kalibi.Value.strip().lower() == sorgu.lower():
                    break
            onceki_baslik = _spotify_baslik(hwnd)
            dugme = None
            for _ in range(16):  # yeni sonuçlar gelsin (eski aramanın düğmesine basılmasın)
                time.sleep(0.5)
                sonuclar = _sonuc_dugmeleri(hwnd)
                if sonuclar and (ayni_arama or [ad for _, ad in sonuclar[:4]] != eski_sonuclar):
                    time.sleep(0.5)  # liste tam otursun
                    dugme = (_sonuc_dugmeleri(hwnd) or sonuclar)[0][0]
                    break
            if not dugme:
                return False, f"Spotify'da {sorgu} için çalınacak bir şey bulamadım."
            dugme.GetPattern(auto.PatternId.InvokePattern).Invoke()
            for _ in range(10):
                time.sleep(0.4)
                baslik = _spotify_baslik(hwnd)
                if baslik.lower() not in _SPOTIFY_BOS and baslik != onceki_baslik:
                    break
    except klavye.ArkadanOlmaz:
        return False, ("Spotify oyunla aynı ekranda arkada kaldığı için arayamıyorum; "
                       "Spotify'ı öbür ekranda açık bırakırsan çalabilirim.")
    baslik = _spotify_baslik(hwnd)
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


# spotify_cal henüz bağlı DEĞİL (2026-12-17): Spotify başka pencerenin altında kalınca arama
# sonuçlarını güncellemiyor, aramaya bazen fazladan harf düşüyor (kullanıcı oyundayken tuşları
# olabilir). Kullanıcı oyunda değilken denenip düzeltilecek.
EYLEMLER = {"hava": hava, "discord": discord}
BILGI_VEREN = {"hava", "discord"}

eylemler.EYLEMLER.update(EYLEMLER)
eylemler.BILGI_VEREN |= BILGI_VEREN
