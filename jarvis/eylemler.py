"""Ajan: beynin yazdığı planı uygular. Yalnızca burada tanımlı işler yapılabilir."""
import json
import os
import subprocess
import threading
import time
import urllib.parse
import webbrowser
import winreg
from datetime import datetime
from pathlib import Path

from rapidfuzz import fuzz, process

from . import config

from . import pencere

EV = Path.home()


def _kabuk_klasoru(ad: str, yedek: Path) -> Path:
    """Masaüstü/Belgeler OneDrive'a taşınmış olabilir; gerçek yolu kayıt defterinden okur."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            yol = Path(os.path.expandvars(winreg.QueryValueEx(k, ad)[0]))
            if yol.exists():
                return yol
    except OSError:
        pass
    return yedek


KONUMLAR = {
    "masaüstü": _kabuk_klasoru("Desktop", EV / "Desktop"),
    "belgeler": _kabuk_klasoru("Personal", EV / "Documents"),
    "indirilenler": _kabuk_klasoru("{374DE290-123F-4565-9164-39C4925E467B}", EV / "Downloads"),
    "resimler": _kabuk_klasoru("My Pictures", EV / "Pictures"),
    "müzik": _kabuk_klasoru("My Music", EV / "Music"),
    "videolar": _kabuk_klasoru("My Video", EV / "Videos"),
    "ev": EV,
}

MASAUSTLERI = [KONUMLAR["masaüstü"], Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"]
ATLA = {"appdata", "node_modules", ".venv", "venv", "__pycache__", ".git", "windows", "program files",
        "program files (x86)", "programdata", "$recycle.bin", "system volume information", "onedrivetemp"}


_SADE = str.maketrans("şçğıöüâîû-_.", "scgiouaiu   ")


def _sade(metin: str) -> str:
    """Küçük harf, Türkçe harfler sade, tire/alt çizgi/nokta boşluk: "Resona-Deploy" -> "resona deploy"."""
    return " ".join(metin.lower().replace("i̇", "i").translate(_SADE).split())


def _ara(sorgu: str, adaylar: dict, esik=70):
    if not adaylar or not sorgu.strip():
        return None
    sade = {_sade(k): v for k, v in adaylar.items()}
    sonuc = process.extractOne(_sade(sorgu), list(sade), scorer=fuzz.WRatio)
    if sonuc and sonuc[1] >= esik:
        return sade[sonuc[0]]
    return None


# ---- Uygulamalar: Windows'un Başlat listesindeki her şey (Store uygulamaları dahil) ----

def _baslat_uygulamalari() -> dict[str, str]:
    """{'claude': 'shell:AppsFolder\\Claude_...!Claude', ...}"""
    komut = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
    try:
        cikti = subprocess.run(["powershell", "-NoProfile", "-Command", komut],
                               capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
        liste = json.loads(cikti or "[]")
    except Exception:
        liste = []
    if isinstance(liste, dict):
        liste = [liste]
    uygulamalar = {u["Name"].lower(): "shell:AppsFolder\\" + u["AppID"] for u in liste if u.get("Name")}
    for masaustu in MASAUSTLERI:  # masaüstü kısayolları da olsun
        if masaustu.exists():
            for k in masaustu.glob("*"):
                if k.suffix.lower() in (".lnk", ".url"):
                    uygulamalar.setdefault(k.stem.lower(), str(k))
    return uygulamalar


# Kaldırma/yardım kısayollarını beyne gösterme
_GURULTU = ("uninstall", "kaldır", "readme", "help", "yardım", "documentation", "website", "release notes")

# PowerShell'in Get-StartApps'i 30 saniyeye kadar sürebiliyor. Açılışı bekletmemek için:
# son liste onbellek/uygulamalar.json'dan anında okunur, güncel liste arka planda çıkarılıp
# hem belleğe hem önbelleğe yazılır. Önbellek yoksa (ilk çalıştırma) liste gerektiği an beklenir.
_UYGULAMA_ONBELLEK = config.ONBELLEK / "uygulamalar.json"
UYGULAMALAR: dict[str, str] = {}
UYGULAMA_ADLARI: list[str] = []
_uygulamalar_hazir = threading.Event()


def _uygulamalari_ayarla(yeni: dict[str, str]) -> None:
    """Sözlüğü yerinde değiştirmek yerine yenisini bağlar; okuyan iş parçacığı yarım liste görmez."""
    global UYGULAMALAR, UYGULAMA_ADLARI
    UYGULAMA_ADLARI = sorted({ad for ad in yeni if not any(g in ad for g in _GURULTU)})
    UYGULAMALAR = yeni


def _uygulamalari_yenile() -> None:
    try:
        yeni = _baslat_uygulamalari()
        if yeni:
            _uygulamalari_ayarla(yeni)
            _UYGULAMA_ONBELLEK.write_text(json.dumps(yeni, ensure_ascii=False), encoding="utf-8")
    except Exception as hata:
        print(f"(uygulama listesi yenilenemedi: {hata})")
    finally:
        _uygulamalar_hazir.set()


try:
    _uygulamalari_ayarla(json.loads(_UYGULAMA_ONBELLEK.read_text(encoding="utf-8")))
    _uygulamalar_hazir.set()
except (OSError, ValueError):
    pass  # önbellek yok ya da bozuk: arka plandaki tarama bitince dolacak

threading.Thread(target=_uygulamalari_yenile, daemon=True).start()


def uygulama_adlari() -> list[str]:
    """Beyne verilecek uygulama adları. İlk çalıştırmada tarama bitene kadar bekler."""
    _uygulamalar_hazir.wait(timeout=35)
    return UYGULAMA_ADLARI


def uygulama_bul(ad: str) -> tuple[str, str] | None:
    """(görünen ad, başlatma hedefi) döndürür."""
    _uygulamalar_hazir.wait(timeout=35)
    ad = ad.strip().lower()
    if ad in UYGULAMALAR:
        return ad, UYGULAMALAR[ad]
    hedef = _ara(ad, {k: (k, v) for k, v in UYGULAMALAR.items() if k in UYGULAMA_ADLARI}, esik=80)
    return hedef


# ---- Klasörler: açılışta arka planda kullanıcı klasörü ve diğer diskler taranır ----
# Liste artık Gemini'ye gönderilmez: Gemini sadece duyduğu adı yazar, eşleştirme burada yapılır.
# Yerel eşleşme net değilse yalnızca birkaç aday (tam yollarıyla) Gemini'ye sorulur.

_KLASORLER: dict[str, list[Path]] = {}  # sade ad -> o adı taşıyan TÜM klasörler (aynı adlılar ezilmez)
_hazir = threading.Event()
_tarama_kilidi = threading.Lock()
_son_tarama = 0.0
YENILEME_ARALIGI = 5.0  # bulunamayan klasör için en fazla 5 sn'de bir yeniden tara

NET_ESIK = 90      # bu puanın üstünde tek aday varsa doğrudan aç
FARK = 8           # ...ve ikinci adaydan en az bu kadar öndeyse
ADAY_ESIK = 55     # Gemini'ye sorulacak adayların en düşük puanı
ADAY_SAYISI = 8    # Gemini'ye en fazla bu kadar yol gider

# Gemini ile aday seçen fonksiyon: (söylenen_ad, [yol, ...]) -> seçilen sıra (0'dan) ya da None.
# main.py beyni buraya bağlar; bağlı değilse en yüksek puanlı aday kullanılır.
SECICI = None


def _tara(kok: Path, derinlik: int, tablo: dict[str, list[Path]], gorulen: set[Path]) -> None:
    if derinlik < 0:
        return
    try:
        for p in kok.iterdir():
            if p.is_dir() and not p.name.startswith((".", "$")) and p.name.lower() not in ATLA:
                if p not in gorulen:  # Masaüstü hem kendi başına hem ev klasörü içinde taranıyor
                    gorulen.add(p)
                    tablo.setdefault(_sade(p.name), []).append(p)
                _tara(p, derinlik - 1, tablo, gorulen)
    except (PermissionError, OSError):
        pass


def _klasorleri_indeksle() -> None:
    """Dizini baştan çıkarır ve tek seferde değiştirir (okuyan taraf yarım liste görmez)."""
    global _KLASORLER, _son_tarama
    with _tarama_kilidi:
        tablo: dict[str, list[Path]] = {}
        gorulen: set[Path] = set()
        for k in ("masaüstü", "belgeler", "indirilenler"):  # önce en olası yerler
            _tara(KONUMLAR[k], 3, tablo, gorulen)
        _tara(EV, 3, tablo, gorulen)
        for harf in "DEFGHIJ":  # diğer diskler
            if Path(f"{harf}:\\").exists():
                _tara(Path(f"{harf}:\\"), 2, tablo, gorulen)
        _KLASORLER = tablo
        _son_tarama = time.monotonic()
    _hazir.set()


threading.Thread(target=_klasorleri_indeksle, daemon=True).start()


def klasor_adaylari(ad: str, konum: str = "") -> list[tuple[Path, float]]:
    """Söylenen ada benzeyen klasörler, en iyiden kötüye (yol, puan). Aynı puanda önce taranan (olası) yer önde."""
    sorgu = _sade(ad)
    if not sorgu:
        return []
    kok = KONUMLAR.get(konum.strip().lower())
    tablo = {ad_: yollar for ad_, yollar in list(_KLASORLER.items())
             if not kok or any(kok in y.parents for y in yollar)}
    eslesmeler = process.extract(sorgu, list(tablo), scorer=fuzz.WRatio,
                                 limit=ADAY_SAYISI, score_cutoff=ADAY_ESIK)
    adaylar = []
    for ad_, puan, _ in eslesmeler:
        for yol in tablo[ad_]:
            if not kok or kok in yol.parents:
                adaylar.append((yol, puan))
    return adaylar[:ADAY_SAYISI]


def klasor_bul(ad: str, konum: str = "") -> Path | None:
    ad = ad.strip()
    if ad.lower() in KONUMLAR:  # "masaüstünü aç", "indirilenleri aç"
        return KONUMLAR[ad.lower()]
    _hazir.wait(timeout=10)
    if bulunan := _klasor_eslestir(ad, konum):
        return bulunan
    # Bulunamadı: Jarvis açıldıktan sonra oluşturulmuş olabilir. Dizini yenile, bir kez daha dene.
    if time.monotonic() - _son_tarama >= YENILEME_ARALIGI:
        print("(klasör bulunamadı, liste yenileniyor)")
        _klasorleri_indeksle()
        return _klasor_eslestir(ad, konum)
    return None


def _klasor_eslestir(ad: str, konum: str) -> Path | None:
    adaylar = klasor_adaylari(ad, konum) or klasor_adaylari(ad)  # konumda yoksa her yerde ara
    if not adaylar:
        return None
    tam = [y for y, _ in adaylar if _sade(y.name) == _sade(ad)]
    if len(tam) == 1:
        return tam[0]  # birebir aynı adlı tek klasör: Gemini'ye hiç sorma
    ilk_puan = adaylar[0][1]
    ikinci_puan = adaylar[1][1] if len(adaylar) > 1 else 0
    if ilk_puan >= NET_ESIK and ilk_puan - ikinci_puan >= FARK:
        return adaylar[0][0]  # net eşleşme: Gemini'ye hiç sorma
    if SECICI:
        try:
            secim = SECICI(ad, [str(y) for y, _ in adaylar])
        except Exception as hata:
            print(f"(aday seçimi başarısız: {hata})")
        else:
            return adaylar[secim][0] if secim is not None and 0 <= secim < len(adaylar) else None
    return adaylar[0][0] if ilk_puan >= 80 else None


# ---- Eylemler: her biri (başarılı_mı, sonuç_mesajı) döndürür ----

def _klasor_dene(hedef: str, konum: str) -> tuple[bool, str] | None:
    yol = klasor_bul(hedef, konum)
    if yol:
        baslat(str(yol))
        return True, f"{yol.name} klasörünü açıyorum."
    return None


def baslat(hedef: str) -> None:
    """Explorer üzerinden açar: uygulama Jarvis'in çocuğu olmaz, konsolunu paylaşmaz."""
    subprocess.Popen(
        ["explorer.exe", hedef],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def _uygulama_dene(hedef: str) -> tuple[bool, str] | None:
    bulunan = uygulama_bul(hedef)
    if bulunan:
        baslat(bulunan[1])
        return True, f"{bulunan[0].title()} uygulamasını açıyorum."
    return None


YEDEK_KULLANILDI = False


def klasor_ac(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    global YEDEK_KULLANILDI
    if sonuc := _klasor_dene(hedef, konum):
        return sonuc
    if sonuc := _uygulama_dene(hedef):  # klasör yoksa belki bir uygulamadır
        YEDEK_KULLANILDI = True
        return sonuc
    return False, f"'{hedef}' adında bir klasör bulamadım."


def uygulama_ac(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    global YEDEK_KULLANILDI
    if sonuc := _uygulama_dene(hedef):
        return sonuc
    if sonuc := _klasor_dene(hedef, konum):  # uygulama yoksa belki bir klasördür
        YEDEK_KULLANILDI = True
        return sonuc
    return False, f"'{hedef}' adında bir uygulama bulamadım."


def web_ara(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(hedef))
    return True, f"{hedef} için arama yapıyorum."


def youtube_ac(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote(hedef))
    return True, "YouTube'da açıyorum."


def saat(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    simdi = datetime.now()
    return True, f"Saat {simdi:%H:%M}."


# ---- Açık pencereler: kapat, öne getir, monitöre taşı (oyunu öne almadan, arka planda) ----

def _pencere_bul(hedef: str, tepsi: bool = False):
    """tepsi=True: görünen pencere yoksa penceresi gizli ama çalışan programlara da bak."""
    if not hedef.strip():
        return None
    bulunan = pencere.bul(hedef, _ara)
    if not bulunan and tepsi:
        bulunan = pencere.bul(hedef, _ara, pencere.tepsidekiler())
    return bulunan or None


def uygulama_kapat(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    bulunan = _pencere_bul(hedef)
    if not bulunan:
        return False, f"'{hedef}' adında açık bir pencere bulamadım."
    for p in bulunan:
        pencere.kapat(p)
    return True, f"{hedef} kapatılıyor."


def one_getir(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    bulunan = _pencere_bul(hedef, tepsi=True)
    if not bulunan:
        return False, f"'{hedef}' adında açık bir pencere bulamadım."
    if not pencere.user32.IsWindowVisible(bulunan[0].hwnd):  # tepsideydi
        pencere.user32.ShowWindow(bulunan[0].hwnd, pencere.SW_SHOW)
    pencere.one_getir(bulunan[0])
    return True, f"{hedef.split('.')[0]} önde."  # "whatsapp.root" -> "whatsapp"


def kucult(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    """Pencereyi görev çubuğuna indirir ("arka plana al"). Programı kapatmaz."""
    bulunan = _pencere_bul(hedef)
    if not bulunan:
        return False, f"'{hedef}' adında açık bir pencere bulamadım."
    for p in bulunan:
        pencere.kucult(p)
    return True, f"{hedef.split('.')[0]} küçültüldü."


def monitore_tasi(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    bulunan = _pencere_bul(hedef)
    if not bulunan:
        return False, f"'{hedef}' adında açık bir pencere bulamadım."
    rakamlar = "".join(c for c in deger if c.isdigit())
    try:
        numara = pencere.monitore_tasi(bulunan[0], int(rakamlar) if rakamlar else None)
    except RuntimeError as hata:
        return False, str(hata)
    return True, f"{hedef} {numara}. monitörde."


# ---- Ses: genel ses ya da tek bir uygulamanın sesi (ses karıştırıcı). Odağı değiştirmez. ----

ADIM = 0.10  # "artır"/"azalt" her seferinde %10


def _al(d) -> float:
    """Uygulama sesi (ISimpleAudioVolume) ile genel ses (IAudioEndpointVolume) farklı adlar kullanır."""
    if hasattr(d, "GetMasterVolumeLevelScalar"):
        return d.GetMasterVolumeLevelScalar()
    return d.GetMasterVolume()


def _ver(d, seviye: float) -> None:
    if hasattr(d, "SetMasterVolumeLevelScalar"):
        d.SetMasterVolumeLevelScalar(seviye, None)
    else:
        d.SetMasterVolume(seviye, None)


def _ses_degistir(denetim: list, komut: str, ad: str) -> tuple[bool, str]:
    komut = _sade(komut.strip())
    rakamlar = "".join(c for c in komut if c.isdigit())
    if rakamlar:
        seviye = max(0, min(100, int(rakamlar)))
        for d in denetim:
            _ver(d, seviye / 100)
            d.SetMute(0, None)
        return True, f"{ad} yüzde {seviye} yaptım."
    if komut.startswith(("kapa", "sessiz", "sustur")):
        for d in denetim:
            d.SetMute(1, None)
        return True, f"{ad} kapattım."
    if komut.startswith(("art", "yuksel", "ac")):
        for d in denetim:
            if d.GetMute():          # sessizdeyse önce sesi aç, seviyeye dokunma
                d.SetMute(0, None)
            else:
                _ver(d, min(1.0, _al(d) + ADIM))
        return True, f"{ad} artırdım."
    if komut.startswith(("azal", "kis", "dusur")):
        for d in denetim:
            _ver(d, max(0.0, _al(d) - ADIM))
        return True, f"{ad} azalttım."
    return False, "Sesi ne yapacağımı anlayamadım."


def ses_ayarla(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: uygulama adı (boşsa bilgisayarın genel sesi). deger: artır | azalt | kapat | aç | 0-100"""
    if not hedef.strip() or _sade(hedef) in ("bilgisayar", "genel", "sistem", "hoparlor"):
        return _ses_degistir([pencere.genel_ses()], deger, "Sesi")
    program = _ara(hedef, {p: p for p in pencere.ses_calan_programlar()}, esik=80)
    if not program and (bulunan := _pencere_bul(hedef)):  # "YouTube'un sesi" -> chrome
        program = bulunan[0].program
    denetim = pencere.uygulama_sesi(program) if program else []
    if not denetim:
        return False, f"{hedef} şu an ses çıkarmıyor, ses karıştırıcıda göremedim."
    return _ses_degistir(denetim, deger, f"{program.title()} sesini")


EYLEMLER = {
    "klasor_ac": klasor_ac,
    "uygulama_ac": uygulama_ac,
    "uygulama_kapat": uygulama_kapat,
    "one_getir": one_getir,
    "kucult": kucult,
    "monitore_tasi": monitore_tasi,
    "ses": ses_ayarla,
    "web_ara": web_ara,
    "youtube_ac": youtube_ac,
    "saat": saat,
}


# Bu eylemlerde beynin tahmini cevabı değil, ajanın gerçek mesajı söylenir
BILGI_VEREN = {"saat"}

# Ek yetenekler ayrı dosyada; yüklenince kendini EYLEMLER ve BILGI_VEREN'e ekler.
# (Döngüsel içe aktarma bilerek en sonda: hangi modül önce yüklenirse yüklensin çalışır.)
from . import yetenekler  # noqa: E402,F401
from . import ekler  # noqa: E402,F401
from . import ekran  # noqa: E402,F401


def uygula(eylem: str, hedef: str, konum: str, deger: str = "") -> tuple[bool, str] | None:
    """'sohbet' ya da bilinmeyen eylemlerde None döner (beynin cevabı kullanılır)."""
    global YEDEK_KULLANILDI
    YEDEK_KULLANILDI = False
    fonk = EYLEMLER.get(eylem)
    if not fonk:
        return None
    try:
        return fonk(hedef, konum, deger)
    except Exception as hata:
        from . import gunluk
        gunluk.hata(f"eylem {eylem}", hata)
        return False, f"Bunu yaparken bir sorun çıktı: {hata}"
