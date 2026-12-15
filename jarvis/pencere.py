"""Pencereler, monitörler ve uygulama sesleri (Windows API, ctypes + pycaw).

Buradaki işler odağı çalmaz: oyun oynarken "Spotify'ın sesini kıs" dendiğinde oyun önde kalır.
Bilerek öne getirme yalnızca one_getir() ile yapılır.
"""
import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass

import psutil

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

# 64 bit Python'da tanıtıcılar (HWND/HMONITOR) kesilmesin diye tipleri açıkça yaz
_H, _B, _I, _U = wintypes.HWND, wintypes.BOOL, ctypes.c_int, wintypes.UINT
for _ad, _don, _arg in [
    ("GetForegroundWindow", _H, []), ("SetForegroundWindow", _B, [_H]), ("BringWindowToTop", _B, [_H]),
    ("ShowWindow", _B, [_H, _I]), ("IsIconic", _B, [_H]), ("IsZoomed", _B, [_H]),
    ("IsWindowVisible", _B, [_H]), ("GetWindow", _H, [_H, _U]),
    ("PostMessageW", _B, [_H, _U, wintypes.WPARAM, wintypes.LPARAM]),
    ("GetWindowThreadProcessId", wintypes.DWORD, [_H, ctypes.POINTER(wintypes.DWORD)]),
    ("GetWindowRect", _B, [_H, ctypes.POINTER(wintypes.RECT)]),
    ("SetWindowPos", _B, [_H, _H, _I, _I, _I, _I, _U]),
    ("MonitorFromWindow", wintypes.HMONITOR, [_H, wintypes.DWORD]),
    ("GetClassNameW", _I, [_H, wintypes.LPWSTR, _I]), ("GetWindowTextW", _I, [_H, wintypes.LPWSTR, _I]),
    ("GetWindowTextLengthW", _I, [_H]),
    ("AttachThreadInput", _B, [wintypes.DWORD, wintypes.DWORD, _B]),
]:
    getattr(user32, _ad).restype, getattr(user32, _ad).argtypes = _don, _arg
kernel32.GetConsoleWindow.restype = _H

try:  # farklı ölçekli iki monitörde koordinatlar doğru olsun (per-monitor v2)
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass

WM_CLOSE = 0x0010
SW_MAXIMIZE, SW_SHOWNOACTIVATE, SW_SHOW, SW_MINIMIZE, SW_RESTORE = 3, 4, 5, 6, 9
GWL_STYLE, WS_DISABLED = -16, 0x08000000
ANA_PENCERE_STILI = 0x00C00000 | 0x00080000 | 0x00020000  # WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
GW_OWNER = 4
DWMWA_CLOAKED = 14
MONITORINFOF_PRIMARY = 1

# Masaüstü, görev çubuğu ve Jarvis'in kendisi: bunlara hiç dokunulmaz
KORUNAN_SINIFLAR = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
KORUNAN_PROGRAMLAR = {"python", "pythonw", "py", "windowsterminal", "conhost", "cmd", "powershell", "pwsh",
                      "openconsole"}


@dataclass
class Pencere:
    hwnd: int
    pid: int
    program: str   # "chrome", "spotify", "explorer" (.exe olmadan, küçük harf)
    baslik: str    # "YouTube - Google Chrome"
    sinif: str


def _sinif(hwnd) -> str:
    tampon = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, tampon, 256)
    return tampon.value


def _baslik(hwnd) -> str:
    uzunluk = user32.GetWindowTextLengthW(hwnd)
    tampon = ctypes.create_unicode_buffer(uzunluk + 1)
    user32.GetWindowTextW(hwnd, tampon, uzunluk + 1)
    return tampon.value


def _gizli_mi(hwnd) -> bool:
    """Arka planda bekleyen (görünmeyen) Store uygulaması pencereleri."""
    gizli = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(gizli), ctypes.sizeof(gizli))
    return gizli.value != 0


def _program_adi(pid: int) -> str:
    try:
        return os.path.splitext(psutil.Process(pid).name())[0].lower()
    except psutil.Error:
        return ""


def pencereler() -> list[Pencere]:
    """Görev çubuğunda görünen pencereler (Jarvis'in kendisi ve masaüstü hariç)."""
    liste: list[Pencere] = []
    konsol = kernel32.GetConsoleWindow()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def topla(hwnd, _):
        if (not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER)
                or hwnd == konsol or _gizli_mi(hwnd)):
            return True
        baslik, sinif = _baslik(hwnd), _sinif(hwnd)
        if not baslik or sinif in KORUNAN_SINIFLAR:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        program = _program_adi(pid.value)
        if pid.value != os.getpid() and program not in KORUNAN_PROGRAMLAR:
            liste.append(Pencere(hwnd, pid.value, program, baslik, sinif))
        return True

    user32.EnumWindows(topla, 0)
    return liste


def tepsidekiler() -> list[Pencere]:
    """Penceresi gizli ama programı çalışan ana pencereler: "kapat"ınca tepsiye inen WhatsApp,
    Discord gibi. Gizli yardımcı pencereler (IME, bildirim simgesi...) başlık çubuğu ve
    boyutla elenir."""
    liste: list[Pencere] = []
    gorunen = {p.pid for p in pencereler()}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def topla(hwnd, _):
        if user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            return True
        stil = user32.GetWindowLongW(hwnd, GWL_STYLE)
        # gerçek uygulama penceresi: başlık çubuğu, sistem menüsü ve küçültme düğmesi var, devre dışı değil
        # (NVIDIA servislerinin gizli pencereleri devre dışı; Steam'in yardımcıları menüsüz)
        if stil & ANA_PENCERE_STILI != ANA_PENCERE_STILI or stil & WS_DISABLED:
            return True
        kutu = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(kutu))
        if kutu.right - kutu.left < 300 or kutu.bottom - kutu.top < 200:
            return True
        baslik, sinif = _baslik(hwnd), _sinif(hwnd)
        if not baslik or sinif in KORUNAN_SINIFLAR:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in gorunen or pid.value == os.getpid():
            return True
        program = _program_adi(pid.value)
        if program not in KORUNAN_PROGRAMLAR and program not in {"explorer", "applicationframehost",
                                                                "textinputhost", "systemsettings"}:
            liste.append(Pencere(hwnd, pid.value, program, baslik, sinif))
        return True

    user32.EnumWindows(topla, 0)
    tekil: dict[str, Pencere] = {}
    for p in liste:  # program başına bir tane
        tekil.setdefault(p.program, p)
    return list(tekil.values())


def kucult(pencere: Pencere) -> None:
    user32.ShowWindow(pencere.hwnd, SW_MINIMIZE)


def beyin_icin_ozet() -> str:
    """Gemini'ye verilecek kısa liste: 'chrome (YouTube - Google Chrome), spotify (Spotify)'"""
    from . import config
    if not config.PENCERE_BASLIKLARI:  # gizlilik: başlıklar (sekme, belge adları) gönderilmez
        return ", ".join(dict.fromkeys(p.program for p in pencereler()))
    return ", ".join(f"{p.program} ({p.baslik[:60]})" for p in pencereler())


# ---- Bulma: önce program adı ("chrome" -> bütün Chrome pencereleri), sonra başlık (o tek pencere) ----

def bul(hedef: str, ara, hepsi: list[Pencere] | None = None) -> list[Pencere]:
    """ara: eylemler._ara (bulanık eşleştirme). Eşleşen pencereleri döndürür."""
    hepsi = pencereler() if hepsi is None else hepsi
    programlar = {p.program: p.program for p in hepsi if p.program != "explorer"}
    if program := ara(hedef, programlar, esik=85):
        return [p for p in hepsi if p.program == program]
    basliklar = {p.baslik: p.hwnd for p in hepsi}
    if hwnd := ara(hedef, basliklar, esik=80):
        return [p for p in hepsi if p.hwnd == hwnd]
    return []


# ---- Pencere işleri ----

def kapat(pencere: Pencere) -> None:
    """Zorlamadan kapatır (X'e basmak gibi): kaydedilmemiş iş varsa program kendisi sorar."""
    user32.PostMessageW(pencere.hwnd, WM_CLOSE, 0, 0)


def one_getir(pencere: Pencere) -> None:
    hwnd = pencere.hwnd
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Windows, arka plandaki bir programın pencere öne getirmesine izin vermez;
    # öndeki pencerenin girişine geçici olarak bağlanınca izin verir.
    on = user32.GetForegroundWindow()
    on_is = user32.GetWindowThreadProcessId(on, None)
    bizim = kernel32.GetCurrentThreadId()
    bagli = on_is and on_is != bizim and user32.AttachThreadInput(bizim, on_is, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if bagli:
            user32.AttachThreadInput(bizim, on_is, False)


class _MonitorBilgisi(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def monitorler() -> list[tuple[int, wintypes.RECT]]:
    """[(hmonitor, çalışma alanı), ...]: 1. monitör ana monitör, diğerleri soldan sağa."""
    liste = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                        wintypes.LPARAM)
    def topla(hmon, _hdc, _rect, _):
        bilgi = _MonitorBilgisi(cbSize=ctypes.sizeof(_MonitorBilgisi))
        user32.GetMonitorInfoW(hmon, ctypes.byref(bilgi))
        liste.append((not bilgi.dwFlags & MONITORINFOF_PRIMARY, bilgi.rcWork.left, bilgi.rcWork.top,
                      hmon, bilgi.rcWork))
        return True

    user32.EnumDisplayMonitors(None, None, topla, 0)
    return [(m[3], m[4]) for m in sorted(liste, key=lambda m: m[:3])]


def monitore_tasi(pencere: Pencere, numara: int | None) -> int:
    """Pencereyi verilen monitöre taşır; numara yoksa bir sonrakine. Taşındığı monitörün numarasını döndürür.
    Odağı değiştirmez: oyun oynarken taşınan pencere öne gelmez."""
    hwnd = pencere.hwnd
    liste = monitorler()
    if len(liste) < 2:
        raise RuntimeError("Tek monitör görüyorum.")
    simdiki = user32.MonitorFromWindow(hwnd, 2)  # 2 = en yakın monitör
    sira = next((i for i, (h, _) in enumerate(liste) if h == simdiki), 0)
    if numara is None:
        hedef_sira = (sira + 1) % len(liste)
    elif 1 <= numara <= len(liste):
        hedef_sira = numara - 1
    else:
        raise RuntimeError(f"{numara}. monitör yok, {len(liste)} monitör var.")
    if hedef_sira == sira:
        return hedef_sira + 1

    eski, yeni = liste[sira][1], liste[hedef_sira][1]
    tam_ekran = bool(user32.IsZoomed(hwnd))
    if tam_ekran or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)  # küçültülmüş/büyütülmüş halden çıkar, öne getirme
    kutu = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(kutu))
    genislik, yukseklik = kutu.right - kutu.left, kutu.bottom - kutu.top
    # Monitördeki göreli yerini koru, yeni monitörden taşmasın
    x = yeni.left + max(0, min(kutu.left - eski.left, (yeni.right - yeni.left) - genislik))
    y = yeni.top + max(0, min(kutu.top - eski.top, (yeni.bottom - yeni.top) - yukseklik))
    user32.SetWindowPos(hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    if tam_ekran:
        onceki = user32.GetForegroundWindow()
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
        if onceki and onceki != hwnd:  # büyütme pencereyi öne alır; odağı (örn. oyunu) geri ver
            user32.SetForegroundWindow(onceki)
    return hedef_sira + 1


# ---- Uygulama sesleri (Windows ses karıştırıcısı) ----

def _ses_oturumlari():
    from pycaw.pycaw import AudioUtilities
    for oturum in AudioUtilities.GetAllSessions():
        if oturum.Process is not None:
            yield _program_adi(oturum.ProcessId), oturum


def ses_calan_programlar() -> list[str]:
    try:
        return sorted({ad for ad, _ in _ses_oturumlari() if ad})
    except Exception:
        return []


def uygulama_sesi(program: str) -> list:
    """Programın ses karıştırıcıdaki kayıtları (ISimpleAudioVolume listesi)."""
    return [oturum.SimpleAudioVolume for ad, oturum in _ses_oturumlari() if ad == program]


def genel_ses():
    """Hoparlörün ana ses denetimi (IAudioEndpointVolume)."""
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume
