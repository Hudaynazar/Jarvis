"""Sistem tepsisi simgesi ve Windows açılışında otomatik başlama.

Simgenin rengi Jarvis'in durumunu gösterir. Sağ tık menüsü: Duraklat/Sürdür, Windows açılışında
başlat (aç/kapat), Çıkış. Konsol penceresi yine çıktıyı gösterir; simge sadece durum ve kontrol içindir.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image, ImageDraw

from . import config

RENKLER = {  # durum -> (renk, ipucu)
    "hazirlaniyor": ((120, 120, 120), "hazırlanıyor"),
    "dinliyor": ((52, 120, 246), "'Jarvis' demeni bekliyor"),
    "kayit": ((46, 184, 92), "seni dinliyor"),
    "dusunuyor": ((240, 180, 30), "düşünüyor"),
    "konusuyor": ((150, 90, 220), "konuşuyor"),
    "duraklatildi": ((90, 90, 90), "duraklatıldı (dinlemiyor)"),
}

# ---- Windows açılışında başlama: Başlangıç klasörüne simge durumunda açılan bir kısayol ----

KISAYOL = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Jarvis.lnk"


def otomatik_acik_mi() -> bool:
    return KISAYOL.exists()


def otomatik_baslat(acik: bool) -> str:
    if not acik:
        KISAYOL.unlink(missing_ok=True)
        return "Windows açılışında başlama kapatıldı."
    python = Path(sys.executable)
    ana = config.KOK / "main.py"
    # PowerShell'e değerler ortam değişkeniyle verilir: yol içindeki tırnak/boşluk sorun olmaz
    betik = ("$k=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
             "$k.TargetPath=$env:J_PY; $k.Arguments='\"'+$env:J_MAIN+'\"';"
             "$k.WorkingDirectory=$env:J_KOK; $k.WindowStyle=7; $k.Description='Jarvis sesli asistan'; $k.Save()")
    ortam = dict(os.environ, J_LNK=str(KISAYOL), J_PY=str(python), J_MAIN=str(ana), J_KOK=str(config.KOK))
    r = subprocess.run(["powershell", "-NoProfile", "-Command", betik], env=ortam, capture_output=True,
                       timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode != 0 or not KISAYOL.exists():
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300] or "kısayol oluşturulamadı")
    return f"Windows açılışında başlayacak (simge durumunda konsol): {KISAYOL}"


# ---- Tepsi simgesi ----

def _resim(renk) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=renk + (255,), outline=(255, 255, 255, 255), width=3)
    d.text((32, 32), "J", fill=(255, 255, 255, 255), font_size=34, anchor="mm")
    return img


class Tepsi:
    def __init__(self, kulak_al, cikis):
        """kulak_al: o anki Kulak nesnesini döndüren fonksiyon (mikrofon yeniden bağlanabilir).
        cikis: Çıkış'a basılınca çağrılır."""
        import pystray
        self._pystray = pystray
        self.kulak_al = kulak_al
        self.cikis = cikis
        self.son_durum = None
        self._resimler = {ad: _resim(r) for ad, (r, _) in RENKLER.items()}
        menu = pystray.Menu(
            pystray.MenuItem(lambda _: "Sürdür" if self._duraklatildi() else "Duraklat", self._duraklat_degistir,
                             default=True),
            pystray.MenuItem("Windows açılışında başlat", self._otomatik_degistir,
                             checked=lambda _: otomatik_acik_mi()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Çıkış", self._cik),
        )
        self.simge = pystray.Icon("jarvis", self._resimler["hazirlaniyor"], "Jarvis — hazırlanıyor", menu)
        self.simge.run_detached()

    def _duraklatildi(self) -> bool:
        kulak = self.kulak_al()
        return bool(kulak and kulak.duraklatildi)

    def durum(self, ad: str) -> None:
        if self._duraklatildi() and ad == "dinliyor":
            ad = "duraklatildi"
        if ad == self.son_durum:
            return
        self.son_durum = ad
        try:
            self.simge.icon = self._resimler[ad]
            self.simge.title = f"Jarvis — {RENKLER[ad][1]}"
        except Exception:
            pass  # tepsi kapanmış olabilir; Jarvis'i durdurmasın

    def _duraklat_degistir(self, *_):
        kulak = self.kulak_al()
        if not kulak:
            return
        kulak.duraklatildi = not kulak.duraklatildi
        print("⏸  Duraklatıldı: 'Jarvis' duyulmaz." if kulak.duraklatildi else "▶  Sürdürüldü.")
        self.son_durum = None
        self.durum("dinliyor")

    def _otomatik_degistir(self, *_):
        try:
            print(otomatik_baslat(not otomatik_acik_mi()))
        except Exception as hata:
            print(f"(otomatik başlatma ayarlanamadı: {hata})")

    def _cik(self, *_):
        print("\nGörüşürüz.")
        try:
            self.simge.stop()
        finally:
            threading.Thread(target=self.cikis, daemon=True).start()

    def kapat(self) -> None:
        try:
            self.simge.stop()
        except Exception:
            pass
