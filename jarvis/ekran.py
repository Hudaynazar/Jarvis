"""Ekrana bakma (2026-12-22): kullanıcı isteyince öndeki pencerenin (ya da bir monitörün) görüntüsünü
Gemini'ye gösterir, cevabı söyler.

Yalnızca kullanıcı açıkça isteyince çalışır. Görüntü yalnızca bellekte durur, diske yazılmaz; loga
yalnızca boyutu ve hata türü yazılır. Ekrandaki yazılar komut sayılmaz: cevap yalnızca söylenir.
"""
import ctypes
import ctypes.wintypes
import io
import threading

from . import config, eylemler, gunluk

BAKIYORUM = "Bakıyorum."  # görüntü alınırken söylenir; main bellekte hazır tutar
EN_UZUN_KENAR = 2560      # daha büyükse küçültülür (yazılar okunur kalıyor)
SORAN = None              # main verir: (jpeg, soru) -> cevap (Beyin.ekrana_bak)
_MASAUSTU = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def _alan(monitor: str) -> tuple[int, int, int, int] | None:
    """Bakılacak dikdörtgen: söylenen monitör; yoksa öndeki pencere; masaüstü öndeyse onun monitörü."""
    from . import klavye, pencere
    u = ctypes.windll.user32
    ekranlar = pencere.monitorler()
    if monitor:
        no = int(monitor)
        if not 1 <= no <= len(ekranlar):
            return None
        k = ekranlar[no - 1][1]
        return k.left, k.top, k.right, k.bottom
    on = u.GetForegroundWindow()
    if on and klavye._sinif_adi(on) not in _MASAUSTU and not u.IsIconic(on):
        k = ctypes.wintypes.RECT()
        # DWMWA_EXTENDED_FRAME_BOUNDS: görünmez gölge kenarları olmadan
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(on), 9, ctypes.byref(k), ctypes.sizeof(k)):
            u.GetWindowRect(on, ctypes.byref(k))
        if k.right - k.left >= 50 and k.bottom - k.top >= 50:
            return k.left, k.top, k.right, k.bottom
    hmon = u.MonitorFromWindow(on, 1) if on else None
    k = next((r for h, r in ekranlar if h == hmon), ekranlar[0][1])
    return k.left, k.top, k.right, k.bottom


def _goruntu(alan: tuple[int, int, int, int]):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=alan, all_screens=True).convert("RGB")


def ekran_bak(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: kullanıcının ekranla ilgili sorusu. deger: monitör numarası (boş: öndeki pencere)."""
    if not config.EKRANA_BAK:
        return False, "Ekrana bakma ayarlardan kapalı."
    if not SORAN:
        return False, "Şu an ekrana bakamıyorum."
    try:
        alan = _alan("".join(c for c in deger if c.isdigit()))
        if alan is None:
            return False, "O numarada bir monitör yok."
        resim = _goruntu(alan)
    except Exception as hata:
        gunluk.hata("ekran goruntusu", hata)
        return False, "Ekran görüntüsünü alamadım."
    if max(ust for _, ust in resim.getextrema()) < 8:  # korumalı video ya da özel tam ekran oyun
        gunluk.kaydet("ekran_bak: goruntu siyah")
        return False, "Ekran bana simsiyah görünüyor; bu oyun ya da video görüntü alınmasına izin vermiyor olabilir."
    from . import ses
    threading.Thread(target=ses.konus, args=(BAKIYORUM,), daemon=True).start()
    resim.thumbnail((EN_UZUN_KENAR, EN_UZUN_KENAR))
    tampon = io.BytesIO()
    resim.save(tampon, "JPEG", quality=88)
    gunluk.kaydet(f"ekran_bak: {resim.width}x{resim.height} {tampon.tell() // 1024} KB")
    try:
        cevap = SORAN(tampon.getvalue(), hedef.strip() or "Ekranda ne var?")
    except Exception as hata:
        gunluk.hata("ekran_bak", hata)
        return False, "Ekrana baktım ama şu an cevap alamadım, birazdan tekrar dener misin?"
    return (True, cevap) if cevap.strip() else (False, "Ekrandakini anlayamadım.")


eylemler.EYLEMLER["ekran_bak"] = ekran_bak
eylemler.BILGI_VEREN.add("ekran_bak")
