"""Bir uygulamanın yazma kutusuna metin yazma (WhatsApp, Claude, Discord, Not Defteri...).

İki yol var:
1. ARKADAN (önce bu denenir; oyun oynarken pencere öne gelmez, klavye kullanılmaz):
   Chromium/Electron/WebView2 uygulamalarında (WhatsApp, Claude, Discord...) sayfa içinde seçili
   yazma kutusu UI Automation ile bulunur; uygulamanın Chromium penceresine "etkinsin" mesajı
   (WM_ACTIVATE) ve harfler (WM_CHAR) gönderilir. Chromium bunları gerçek tuş gibi işler; Windows'un
   öndeki penceresi ve kullanıcının klavyesi hiç değişmez. Pencere küçültülmüşse öne çıkarmadan
   z sırasının en altına büyütülür, yazılır, yeniden küçültülür. 2026-12-15'te Lexical editörlü bir
   sayfada (WhatsApp'ın mesaj kutusu da Lexical) denendi; UIA SetValue bu editörde işe yaramadı.
2. ÖNE GETİREREK (arkadan olmazsa ve kullanıcı tam ekran bir şeyde değilse): pencere öne getirilir,
   kutu odaklanır, SendInput ile yazılır.

Güvenlik:
- Arkadan yazma yalnızca sayfa içinde seçili kutu bir yazma kutusuysa (arama kutusu değilse) yapılır
  ve yazının kutuya düştüğü UI Automation ile geri okunarak doğrulanır.
- Harfler bir kez gönderildiyse, düşmediği KESİN değilse ikinci yoldan tekrar yazılmaz (Gorulmedi).
- Öne getirme yolunda her parçadan önce pencerenin hâlâ önde olduğu kontrol edilir.
- Satır sonları boşluğa çevrilir: birçok uygulamada Enter mesajı gönderir.
- Enter yalnızca ayrı bir "gönder" isteğiyle basılır.
"""
import contextlib
import ctypes
import re
import threading
import time
from ctypes import wintypes

import psutil
import uiautomation as auto

user32 = ctypes.windll.user32
_uia_yerel = threading.local()


@contextlib.contextmanager
def _uia():
    """UI Automation'ı bu iş parçacığında bir kez başlatır ve AÇIK bırakır. Her işten sonra kapatınca
    (UIAutomationInitializerInThread) hata nesnesinin tuttuğu COM nesneleri sonradan serbest
    bırakılırken Python çöküyordu (0x80010108, 2026-12-15'te tepsideki WhatsApp testinde)."""
    if not getattr(_uia_yerel, "hazir", False):
        auto.InitializeUIAutomationInCurrentThread()
        _uia_yerel.hazir = True
    yield
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):  # birlik doğru boyutta olsun diye (SendInput boyutu denetler)
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _BIRLIK(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _BIRLIK)]


def _tus(vk: int = 0, scan: int = 0, bayrak: int = 0) -> _INPUT:
    olay = _INPUT(type=INPUT_KEYBOARD)
    olay.u.ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=bayrak, time=0, dwExtraInfo=0)
    return olay


def _gonder(olaylar: list[_INPUT]) -> None:
    dizi = (_INPUT * len(olaylar))(*olaylar)
    if user32.SendInput(len(olaylar), dizi, ctypes.sizeof(_INPUT)) != len(olaylar):
        raise OSError("Windows tuşları kabul etmedi (yönetici olarak çalışan bir pencere olabilir)")


def _pid(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def on_pencere_pid() -> int:
    return _pid(user32.GetForegroundWindow())


GA_ROOT = 2


def surecler(pid: int) -> set[int]:
    """Programın kendisi ve alt süreçleri. WhatsApp'ın sohbet kısmı ayrı bir msedgewebview2
    sürecinde ve kendi penceresinde: kutuya odaklanınca öndeki pencere o olur (2026-12-15)."""
    try:
        return {pid} | {c.pid for c in psutil.Process(pid).children(recursive=True)}
    except psutil.Error:
        return {pid}


def onde_mi(hwnd: int) -> bool:
    """Bu pencere (ya da programının alt süreçlerinden biri) gerçekten önde ve görünür mü?
    Küçültülmüş pencere Windows'ta hâlâ "önde" sayılabiliyor; bu yüzden IsIconic de bakılır."""
    on = user32.GetForegroundWindow()
    if not on or user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        return False
    return (user32.GetAncestor(on, GA_ROOT) == user32.GetAncestor(hwnd, GA_ROOT)
            or _pid(on) in surecler(_pid(hwnd)))


def tam_ekran_mi() -> bool:
    """Kullanıcı tam ekran bir şeyde mi (oyun, film, sunum)? Öyleyse pencere öne getirilmez."""
    durum = ctypes.c_int()
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(durum)) != 0:
        return False
    return durum.value in (2, 3, 4)  # QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE


def one_gelmesini_bekle(hwnd: int, sure: float = 2.0) -> bool:
    bitis = time.monotonic() + sure
    while time.monotonic() < bitis:
        if onde_mi(hwnd):
            return True
        time.sleep(0.05)
    return False


# ---- Yazma kutusunu bulma ----

# Arama/terminal gibi kutulara yazılmaz; mesaj kutusu adındaki ipuçları öncelikli
_ATLA = re.compile(r"\b(ara|arat|search|find|bul|filtre|filter|terminal|komut)", re.I)
_ONCELIK = re.compile(r"(mesaj|message|prompt|yaz|reply|yanıt|type|chat|sohbet|write)", re.I)


# İçeriğini UI Automation'a hep boş gösteren kutular: VS Code editörü (Monaco) ve terminali (xterm)
_OPAK = re.compile(r"native-edit-context|monaco|inputarea|xterm", re.I)


def _opak(kutu) -> bool:
    try:
        return bool(_OPAK.search(kutu.ClassName or ""))
    except Exception:
        return False


def _kac_kez(metin: str, kutu) -> int:
    return " ".join(_deger(kutu).split()).count(metin)


def _gorunur(c) -> tuple[bool, int]:
    try:
        r = c.BoundingRectangle
        return r.width() > 0 and r.height() > 0, r.bottom
    except Exception:
        return False, 0


def _kutu_bul(hwnd: int, pid: int):
    """Odaktaki uygun kutu, yoksa penceredeki en olası mesaj kutusu. Bulunamazsa None."""
    odak = auto.GetFocusedControl()
    if (odak and odak.ProcessId == pid and odak.ControlTypeName == "EditControl"
            and not _ATLA.search(odak.Name or "")):
        return odak
    for deneme in range(4):  # Chromium erişilebilirlik ağacını ilk sorguda açar; biraz bekle
        adaylar = []
        for c, _ in auto.WalkControl(auto.ControlFromHandle(hwnd), maxDepth=60):
            if c.ControlTypeName != "EditControl" or _ATLA.search(c.Name or ""):
                continue
            gorunur, alt = _gorunur(c)
            if gorunur and c.IsEnabled:
                adaylar.append((bool(_ONCELIK.search(c.Name or "")), alt, c))
        if adaylar:
            return max(adaylar, key=lambda a: (a[0], a[1]))[2]  # önce adı uyan, sonra en alttaki
        time.sleep(0.6)
    return None


def kutuya_yaz(hwnd: int, metin: str) -> bool | None:
    """Pencere önde olmalı. Yazma kutusunu bulur, odaklar ve metni yazar. Sorun olursa RuntimeError.
    Yazı kutuda görünüyorsa True, görünmüyorsa False; kutu içeriğini göstermiyorsa None."""
    pid = _pid(hwnd)
    metin = " ".join(metin.split())  # satır sonu yok: Enter mesajı gönderebilir
    with _uia():
        kutu = _kutu_bul(hwnd, pid)
        if kutu is None:
            raise RuntimeError("yazma kutusu bulamadım (bir sohbet ya da sayfa açık mı?)")
        if not onde_mi(hwnd):
            raise RuntimeError("pencere önde değil, yazmadım")
        kutu.SetFocus()
        time.sleep(0.15)
        if not onde_mi(hwnd):
            raise RuntimeError("pencere öne gelmedi, yazmadım")
        odak = auto.GetFocusedControl()
        if not odak or odak.ProcessId not in surecler(pid):
            raise RuntimeError("yazma kutusuna odaklanamadım, yazmadım")
        onceki = _kac_kez(metin, kutu)  # aynı yazı zaten varsa yenisiyle karışmasın
    # Her parçadan önce hâlâ doğru pencerede miyiz? (kullanıcı araya girip pencere değiştirebilir)
    for i in range(0, len(metin), 40):
        if not onde_mi(hwnd):
            raise RuntimeError("yazarken pencere değişti, durdum")
        olaylar = []
        for kod in _utf16(metin[i:i + 40]):
            olaylar += [_tus(scan=kod, bayrak=KEYEVENTF_UNICODE),
                        _tus(scan=kod, bayrak=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
        _gonder(olaylar)
        time.sleep(0.01)
    # Yazı gerçekten kutuya düştü mü? (2026-12-17: WhatsApp'ta tuşlar gitti ama kutu boş kaldı, "Yazdım" denmişti)
    with _uia():
        if _opak(kutu):
            return None
        try:
            kutu.GetPattern(auto.PatternId.ValuePattern).Value
        except Exception:
            return None  # kutu içeriğini göstermiyor: doğrulanamaz
        return _bekle(lambda: _kac_kez(metin, kutu) > onceki, 1.5)


def _utf16(metin: str) -> list[int]:
    """Emoji gibi BMP dışı karakterler iki UTF-16 birimiyle gönderilir."""
    ham = metin.encode("utf-16-le")
    return [int.from_bytes(ham[i:i + 2], "little") for i in range(0, len(ham), 2)]


def enter_bas(hwnd: int) -> None:
    """Yalnızca imleç bu uygulamanın bir yazma kutusundaysa Enter'a basar."""
    pid = _pid(hwnd)
    if not onde_mi(hwnd):
        raise RuntimeError("uygulama önde değil")
    with _uia():
        odak = auto.GetFocusedControl()
        if not odak or odak.ProcessId not in surecler(pid) or odak.ControlTypeName != "EditControl":
            raise RuntimeError("imleç bir yazma kutusunda değil")
        if _opak(odak):
            raise RuntimeError("burası bir mesaj kutusu değil, Enter'a basmadım")
    _gonder([_tus(vk=VK_RETURN), _tus(vk=VK_RETURN, bayrak=KEYEVENTF_KEYUP)])


# ---- Arkadan yazma (pencere öne gelmeden) ----

class ArkadanOlmaz(Exception):
    """Bu pencerede arkadan yazılamıyor; öne getirerek denenebilir."""


class Gorulmedi(Exception):
    """Harfler gönderildi ama kutuda doğrulanamadı; düşmüş olabilir. Tekrar yazmak yazıyı ikiler
    (2026-12-22: VS Code'da açık dosyaya aynı yazı iki kez düştü)."""


WM_ACTIVATE, WM_SETFOCUS, WM_KILLFOCUS = 0x0006, 0x0007, 0x0008
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
SWP_ALTA = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
HWND_BOTTOM = 1


def _sinif_adi(hwnd: int) -> str:
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, b, 256)
    return b.value


def _deger(kutu) -> str:
    try:
        return (kutu.GetPattern(auto.PatternId.ValuePattern).Value or "").strip()
    except Exception:
        return ""


def _cizen_pencere(kutu) -> int | None:
    """Kutuyu çizen Chromium penceresi (UIA ebeveyn zincirindeki ilk Chrome_WidgetWin_1)."""
    ust = kutu
    for _ in range(60):
        ust = ust.GetParentControl()
        if ust is None:
            return None
        h = ust.NativeWindowHandle
        if h and _sinif_adi(h) == "Chrome_WidgetWin_1":
            return h
    return None


def _secili_kutu(hwnd: int, arka=None):
    """Sayfa içinde seçili (imlecin durduğu) yazma kutusu ve onu çizen Chromium penceresi.
    Pencere gizlenince (tepsiye inince) sayfa içi odak kaybolur: arka verilirse Chromium'a
    'etkinsin' denir, odağı son kutuya kendisi geri verir; o kutu yine bir mesaj kutusu olmalı."""
    kutular = []
    for deneme in range(4):  # Chromium erişilebilirlik ağacını ilk sorguda açar
        kutular = [c for c, _ in auto.WalkControl(auto.ControlFromHandle(hwnd), maxDepth=60)
                   if c.ControlTypeName == "EditControl"]
        if kutular:
            break
        time.sleep(0.6)

    def secili():
        return next((c for c in kutular if c.HasKeyboardFocus and _gorunur(c)[0]), None)

    kutu = secili()
    if kutu is None and arka is not None:
        aday = next((c for c in kutular if _ONCELIK.search(c.Name or "") and not _ATLA.search(c.Name or "")
                     and _gorunur(c)[0]), None)
        cizen = aday and _cizen_pencere(aday)
        if cizen:
            arka.etkinlestir(cizen)
            _bekle(lambda: secili() is not None, 1.0)
            kutu = secili()
    if kutu is None:
        raise ArkadanOlmaz("seçili bir yazma kutusu yok (bir sohbet açık mı?)")
    if _ATLA.search(kutu.Name or ""):
        raise ArkadanOlmaz("seçili kutu bir arama kutusu")
    cizen = _cizen_pencere(kutu)
    if not cizen:
        raise ArkadanOlmaz("bu uygulamaya arkadan yazamıyorum")
    return kutu, cizen


class _Arkadan:
    """Pencere küçültülmüş ya da tepsiye inmiş (gizli) ise görünmeden, z sırasının en altında aç;
    etkinlestir() ile Chromium'a 'etkinsin' de; çıkarken her şeyi eski haline getir.
    Küçültülmüş Chromium penceresi büyütülürken bazen yine de öne geçiyor (2026-12-15, Edge'de
    6 denemenin 3'ünde); öyle olursa kullanıcının penceresi hemen geri verilir (her zaman tutmadı,
    bu yüzden tam ekrandayken o pencereler hiç açılmaz)."""

    def __init__(self, ana: int):
        self.ana, self.cizen = ana, None

    def _koru(self) -> None:
        on = user32.GetForegroundWindow()
        if self.onceki and on != self.onceki and user32.IsWindow(self.onceki):
            from . import gunluk, pencere
            gunluk.kaydet("arkadan yaz: on pencere kaydi, geri verildi")
            pencere.one_getir(pencere.Pencere(self.onceki, _pid(self.onceki), "", "", ""))

    def __enter__(self):
        self.gizliydi = not user32.IsWindowVisible(self.ana)
        self.kucuktu = bool(user32.IsIconic(self.ana))
        if ((self.kucuktu or self.gizliydi) and _sinif_adi(self.ana) == "Chrome_WidgetWin_1"
                and tam_ekran_mi()):
            # Doğrudan Chromium penceresi (Claude, Discord) açılırken bazen öne geçiyor;
            # WhatsApp'ın WinUI penceresi 4 denemede hiç geçmedi. Oyunu riske atma.
            raise ArkadanOlmaz("pencere küçültülmüş ya da kapalı; arkada açık bırakırsan yazabilirim")
        self.zaten_onde = onde_mi(self.ana)
        self.onceki = None if self.zaten_onde else user32.GetForegroundWindow()
        if self.kucuktu or self.gizliydi:
            user32.SetWindowPos(self.ana, HWND_BOTTOM, 0, 0, 0, 0, SWP_ALTA)
            user32.ShowWindow(self.ana, 4)  # SW_SHOWNOACTIVATE
            user32.SetWindowPos(self.ana, HWND_BOTTOM, 0, 0, 0, 0, SWP_ALTA)
            time.sleep(0.05)
            self._koru()
            time.sleep(0.25 if self.kucuktu and not self.gizliydi else 0.6)  # gizliyken içerik geç çizilir
            self._koru()
        return self

    def etkinlestir(self, cizen: int) -> None:
        if self.cizen == cizen:
            return
        self.cizen = cizen
        if not self.zaten_onde:
            user32.PostMessageW(cizen, WM_ACTIVATE, 1, 0)
            user32.PostMessageW(cizen, WM_SETFOCUS, 0, 0)

    def __exit__(self, *_):
        if self.cizen and not self.zaten_onde:
            user32.PostMessageW(self.cizen, WM_ACTIVATE, 0, 0)
            user32.PostMessageW(self.cizen, WM_KILLFOCUS, 0, 0)
        if self.gizliydi or self.kucuktu:
            time.sleep(0.2)
            user32.ShowWindow(self.ana, 0 if self.gizliydi else 7)  # SW_HIDE (tepsiye geri) / SW_SHOWMINNOACTIVE
            time.sleep(0.05)
        if self.onceki:
            self._koru()


def _bekle(kosul, sure: float) -> bool:
    bitis = time.monotonic() + sure
    while time.monotonic() < bitis:
        if kosul():
            return True
        time.sleep(0.1)
    return kosul()


def arkadan_yaz(hwnd: int, metin: str) -> str:
    """Pencere öne gelmeden seçili kutuya yazar, yazıldığını doğrular. Kutunun adını döndürür."""
    metin = " ".join(metin.split())
    with _uia():
        with _Arkadan(hwnd) as arka:  # önce görünür yap: gizli pencerede kutu bulunamaz
            kutu, cizen = _secili_kutu(hwnd, arka)
            arka.etkinlestir(cizen)
            opak, eski, onceki = _opak(kutu), _deger(kutu), _kac_kez(metin, kutu)
            for kod in _utf16(metin):
                user32.PostMessageW(cizen, WM_CHAR, kod, 1)
            if opak:
                time.sleep(0.3)  # harfler işlensin, sonra pencere eski haline dönsün
                raise Gorulmedi("bu kutunun içi okunamıyor")
            yazildi = _bekle(lambda: _kac_kez(metin, kutu) > onceki, 2.0)
            # Düşmediği ancak kutu okunabiliyorsa (içinde yazı vardı ya da bir mesaj kutusu) ve hiç
            # değişmediyse kesin; o zaman öne getirerek yeniden denemek güvenli.
            dusmedi = _deger(kutu) == eski and bool(eski or _ONCELIK.search(kutu.Name or ""))
        if not yazildi:
            if dusmedi:
                raise ArkadanOlmaz("yazı kutuya düşmedi")
            raise Gorulmedi("yazı kutuda görünmedi")
        return kutu.Name or ""


def arkadan_enter(hwnd: int) -> None:
    """Pencere öne gelmeden seçili kutudaki yazıyı gönderir; kutu boşalmazsa hata verir."""
    with _uia():
        tara = user32.MapVirtualKeyW(VK_RETURN, 0) << 16
        with _Arkadan(hwnd) as arka:
            kutu, cizen = _secili_kutu(hwnd, arka)
            if _opak(kutu):  # düzenleyici/terminal: Enter mesaj göndermez, satır böler ya da komut çalıştırır
                raise RuntimeError("burası bir mesaj kutusu değil, Enter'a basmadım")
            if not _deger(kutu):
                raise RuntimeError("kutu boş, gönderecek bir şey yok")
            arka.etkinlestir(cizen)
            # Yalnızca tuşa basma/bırakma. Ayrıca WM_CHAR '\r' gönderilirse uygulama mesajı gönderdikten
            # sonra boş kutuya bir de yeni satır ekliyordu: kutuda iki boş satır kalıyordu (2026-12-16)
            user32.PostMessageW(cizen, WM_KEYDOWN, VK_RETURN, 1 | tara)
            user32.PostMessageW(cizen, WM_KEYUP, VK_RETURN, 1 | tara | 0xC0000000)
            gitti = _bekle(lambda: not _deger(kutu), 2.0)
        if not gitti:
            raise RuntimeError("Enter'a bastım ama kutu boşalmadı, gönderildiğinden emin değilim")
