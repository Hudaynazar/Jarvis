"""Teknik günlük (log): log/jarvis-YYYY-AA-GG.log, son 7 gün tutulur.

Kullanıcı kararı (2026-12-15): yalnızca teknik olaylar yazılır. ASLA yazılmayanlar: kullanıcının
söylediği, Jarvis'in cevabı, dosya/klasör/pencere/uygulama adları, not ve görev metinleri,
hata mesajlarının metni (yol ya da komut içerebilir). Hatalarda yalnızca türü ve kodda nerede
olduğu yazılır. Kapatmak için .env: LOG=0
"""
import os
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import config

KLASOR = config.KOK / "log"
SAKLAMA_GUN = 7
_kilit = threading.Lock()
_temizlendi = False


def _dosya() -> Path:
    return KLASOR / f"jarvis-{datetime.now():%Y-%m-%d}.log"


def _eskileri_sil() -> None:
    sinir = time.time() - SAKLAMA_GUN * 86400
    for f in KLASOR.glob("jarvis-*.log"):
        try:
            if f.stat().st_mtime < sinir:
                f.unlink()
        except OSError:
            pass


def kaydet(olay: str) -> None:
    """Tek satırlık teknik olay. Çağıran taraf içine kullanıcı verisi KOYMAZ."""
    global _temizlendi
    if not config.LOG:
        return
    try:
        with _kilit:
            KLASOR.mkdir(exist_ok=True)
            if not _temizlendi:
                _eskileri_sil()
                _temizlendi = True
            with _dosya().open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%H:%M:%S} {olay}\n")
    except OSError:
        pass  # günlük yazılamıyorsa Jarvis durmasın


def hata(yer: str, h: BaseException) -> None:
    """Hatanın türü ve oluştuğu kod satırı (proje dosyalarındaki son kare). Mesaj metni yazılmaz."""
    konum = ""
    for kare in reversed(traceback.extract_tb(h.__traceback__)):
        if str(config.KOK) in kare.filename and ".venv" not in kare.filename:
            konum = f" @ {os.path.relpath(kare.filename, config.KOK)}:{kare.lineno} {kare.name}"
            break
    kod = getattr(h, "code", None)
    kod = f" kod={kod}" if isinstance(kod, int) else ""
    kaydet(f"HATA {yer}: {type(h).__name__}{kod}{konum}")
