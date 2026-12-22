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
# Jarvis konuşurken "Jarvis" deyince susar. Hoparlör kullanıyorsan Jarvis kendi sesini
# duyup susabilir; o durumda 0 yap. Kulaklıkta sorun yok.
SOZ_KESME = os.getenv("SOZ_KESME", "1").strip() not in ("0", "hayir", "false", "")
# Kulaklıkta mikrofon Jarvis'in sesini duymaz: "Ne oldu?" çalarken kayıt başlar, araya
# girerek konuşabilirsin. Hoparlör kullanıyorsan 0 yap: soru bitince kayıt başlar.
KULAKLIK = os.getenv("KULAKLIK", "1").strip() not in ("0", "hayir", "false", "")
# Başarılı eylemlerde bellekteki kısa bir onayı ("Tamam.") anında söyler; ayrıntılı cevap ekrana
# yazılır. edge-tts'in ilk sesi 1-2,4 sn sürdüğü için bu cevabı o kadar hızlandırır. 0: her şeyi söyle.
# Sık komutları (ses, müzik, saat, gönder, WhatsApp) Vosk Türkçe modeliyle internetsiz anla
YEREL_KOMUT = os.getenv("YEREL_KOMUT", "1").strip() not in ("0", "hayir", "false", "")
HIZLI_ONAY = os.getenv("HIZLI_ONAY", "1").strip() not in ("0", "hayir", "false", "")

# 0: Gemini'ye açık pencerelerin BAŞLIKLARI gönderilmez, yalnızca program adları (chrome, discord).
PENCERE_BASLIKLARI = os.getenv("PENCERE_BASLIKLARI", "1").strip() not in ("0", "hayir", "false", "")
# Sistem tepsisinde simge (durum rengi, duraklat, Windows açılışında başlat, çıkış).
TEPSI = os.getenv("TEPSI", "1").strip() not in ("0", "hayir", "false", "")

# "Jarvis, not al": Obsidian kasası (boşsa Obsidian ayarlarından "Developer Brain" bulunur) ve dosya
# Hava durumu için varsayılan şehir (söylenmezse). Yalnızca şehir adı Open-Meteo'ya gider.
SEHIR = os.getenv("SEHIR", "").strip()
# "Ekranıma bak": yalnızca istenince öndeki pencerenin görüntüsü Gemini'ye gider (0: kapalı)
EKRANA_BAK = os.getenv("EKRANA_BAK", "1").strip() not in ("0", "hayir", "false", "")
OBSIDIAN_KASA = os.getenv("OBSIDIAN_KASA", "").strip()
NOT_DOSYASI = os.getenv("NOT_DOSYASI", "Inbox/Jarvis notlari.md").strip()
# Claude Code'a devredilen işler: claude.exe yolu (boşsa bulunur) ve çalışma klasörü
# (boşsa Belgeler/Jarvis Claude). Claude yalnızca bu klasöre yazabilir, komut çalıştıramaz.
CLAUDE_YOLU = os.getenv("CLAUDE_YOLU", "").strip()
CLAUDE_KLASORU = os.getenv("CLAUDE_KLASORU", "").strip()

# Teknik günlük (log/ klasörü, 7 gün): yalnızca hatalar, süreler, eylem türleri. Söylenenler,
# cevaplar, dosya/pencere adları YAZILMAZ. 0: hiç günlük tutma.
LOG = os.getenv("LOG", "1").strip() not in ("0", "hayir", "false", "")

ORNEKLEME = 16000          # Vosk ve Silero VAD 16 kHz bekler
PARCA = 1280               # 80 ms'lik parçalar

VAD_MODELI = KOK / "jarvis" / "veri" / "silero_vad.onnx"
VAD_BASLA = float(os.getenv("VAD_BASLA", "0.5"))   # bu olasılığın üstü: konuşma başladı
VAD_BIT = float(os.getenv("VAD_BIT", "0.35"))      # bunun altı: sessizlik

# Yalnızca yüklü uygulamaların ad listesi önbelleğe yazılır (açılış hızlı olsun diye).
# Konuşmalar, ses kayıtları ve Jarvis'in cevapları hiçbir yere yazılmaz.
ONBELLEK = KOK / "onbellek"
ONBELLEK.mkdir(exist_ok=True)
