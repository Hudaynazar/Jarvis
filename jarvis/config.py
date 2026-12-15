"""Ayarlar: .env dosyasından okunur."""
import os
from pathlib import Path

from dotenv import load_dotenv

KOK = Path(__file__).resolve().parent.parent
load_dotenv(KOK / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

TTS_SES = os.getenv("TTS_SES", "tr-TR-AhmetNeural").strip()
UYANMA_ESIGI = float(os.getenv("UYANMA_ESIGI", "0.8"))
MIKROFON = os.getenv("MIKROFON", "").strip() or None  # boşsa varsayılan cihaz

ORNEKLEME = 16000          # openWakeWord 16 kHz bekler
PARCA = 1280               # 80 ms'lik parçalar
ONBELLEK = KOK / "onbellek"
ONBELLEK.mkdir(exist_ok=True)
