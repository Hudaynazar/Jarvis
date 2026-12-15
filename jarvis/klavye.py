"""Bir uygulamanın yazma kutusuna metin yazma (WhatsApp, Claude, Discord, Not Defteri...).

Yazma kutusu Windows UI Automation ile bulunur (Chromium/Electron uygulamaları da gösterir),
metin SendInput ile Unicode tuş olayı olarak yazılır (Türkçe harfler ve emoji dahil).

Güvenlik:
- Her tuştan önce öndeki pencerenin hedef uygulama olduğu kontrol edilir; değilse hiçbir şey
  yazılmaz (metin yanlışlıkla oyuna ya da başka bir sohbete gitmesin).
- Satır sonları boşluğa çevrilir: birçok uygulamada Enter mesajı gönderir.
- Enter yalnızca ayrı bir "gönder" isteğiyle ve imleç hâlâ o uygulamanın yazma kutusundayken basılır.
"""
import ctypes
import re
import time
from ctypes import wintypes

import uiautomation as auto

user32 = ctypes.windll.user32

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


def onde_mi(hwnd: int) -> bool:
    """Bu pencere gerçekten önde ve görünür mü? (Küçültülmüş pencere Windows'ta hâlâ "önde"
    sayılabiliyor; 2026-12-15 testinde bu yüzden yazı küçültülmüş pencereye gitti.)"""
    on = user32.GetForegroundWindow()
    return (bool(on) and user32.GetAncestor(on, GA_ROOT) == user32.GetAncestor(hwnd, GA_ROOT)
            and not user32.IsIconic(hwnd) and user32.IsWindowVisible(hwnd))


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


def kutuya_yaz(hwnd: int, metin: str) -> None:
    """Pencere önde olmalı. Yazma kutusunu bulur, odaklar ve metni yazar. Sorun olursa RuntimeError."""
    pid = _pid(hwnd)
    metin = " ".join(metin.split())  # satır sonu yok: Enter mesajı gönderebilir
    with auto.UIAutomationInitializerInThread(debug=False):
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
        if not odak or odak.ProcessId != pid:
            raise RuntimeError("yazma kutusuna odaklanamadım, yazmadım")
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


def _utf16(metin: str) -> list[int]:
    """Emoji gibi BMP dışı karakterler iki UTF-16 birimiyle gönderilir."""
    ham = metin.encode("utf-16-le")
    return [int.from_bytes(ham[i:i + 2], "little") for i in range(0, len(ham), 2)]


def enter_bas(hwnd: int) -> None:
    """Yalnızca imleç bu uygulamanın bir yazma kutusundaysa Enter'a basar."""
    pid = _pid(hwnd)
    if not onde_mi(hwnd):
        raise RuntimeError("uygulama önde değil, göndermedim")
    with auto.UIAutomationInitializerInThread(debug=False):
        odak = auto.GetFocusedControl()
        if not odak or odak.ProcessId != pid or odak.ControlTypeName != "EditControl":
            raise RuntimeError("imleç bir yazma kutusunda değil, göndermedim")
    _gonder([_tus(vk=VK_RETURN), _tus(vk=VK_RETURN, bayrak=KEYEVENTF_KEYUP)])
