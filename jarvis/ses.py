"""Konuşma (TTS): edge-tts ile Türkçe ses, akışla çalınır; olmazsa Windows'un kendi sesi.

Diske hiçbir şey yazılmaz. Sık kullanılan kısa cümleler ("Ne oldu?") yalnızca bellekte tutulur.
"""
import asyncio
import collections
import subprocess
import threading
import time

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

from . import config

ORNEKLEME = 24000   # edge-tts 24 kHz mono MP3 verir
MP3_KARE = 1152     # bir MP3 karesindeki örnek sayısı

_bellek: dict[str, np.ndarray] = {}  # yalnızca hazirla() ile verilen cümleler, sadece RAM'de

# Son konuşmanın ölçümü: ilk sesin duyulana kadar geçen süre (sn) ve o anın zamanı (perf_counter)
son_ilk_ses: float | None = None
son_ilk_ses_ani: float | None = None


def _coz(mp3: bytes) -> np.ndarray:
    ses = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16,
                           nchannels=1, sample_rate=ORNEKLEME)
    return np.frombuffer(ses.samples, dtype=np.int16)


class _Oynatici:
    """Örnekler geldikçe çalar. Üretici ekle()/bitir() çağırır, ses kartı geri çağrısı tüketir."""

    def __init__(self):
        self.tampon: collections.deque[np.ndarray] = collections.deque()
        self.uretim_bitti = False
        self.bitti = threading.Event()
        self.ilk_ses_zamani: float | None = None
        self.akis = sd.OutputStream(samplerate=ORNEKLEME, channels=1, dtype="int16",
                                    callback=self._doldur, finished_callback=self.bitti.set)
        self.akis.start()

    def ekle(self, ornekler: np.ndarray) -> None:
        if len(ornekler):
            self.tampon.append(ornekler)

    def bitir(self) -> None:
        self.uretim_bitti = True

    def _doldur(self, cikti, kare_sayisi, _zaman, _durum):
        dolu = 0
        while dolu < kare_sayisi and self.tampon:
            parca = self.tampon[0]
            al = min(len(parca), kare_sayisi - dolu)
            cikti[dolu:dolu + al, 0] = parca[:al]
            if al == len(parca):
                self.tampon.popleft()
            else:
                self.tampon[0] = parca[al:]
            dolu += al
        if dolu and self.ilk_ses_zamani is None:
            self.ilk_ses_zamani = time.perf_counter()
        cikti[dolu:] = 0
        if not self.tampon and self.uretim_bitti:
            raise sd.CallbackStop

    def durdur(self) -> None:
        self.tampon.clear()
        self.uretim_bitti = True
        self.akis.abort()
        self.bitti.set()

    def kapat(self) -> None:
        self.akis.close()


async def _edge_akis(metin: str, oynatici: _Oynatici, iptal: threading.Event) -> None:
    """MP3 parçaları geldikçe çözer ve yeni örnekleri oynatıcıya verir.
    Yarım MP3'ün çözümü tamamının önekiyle birebir aynı (2026-12-15'te ölçüldü), son kare hariç."""
    mp3, gonderilen = b"", 0
    async for parca in edge_tts.Communicate(metin, config.TTS_SES).stream():
        if iptal.is_set():
            return
        if parca["type"] != "audio":
            continue
        mp3 += parca["data"]
        ornekler = _coz(mp3)
        guvenli = max(gonderilen, len(ornekler) - MP3_KARE)  # son kare eksik olabilir, bekle
        oynatici.ekle(ornekler[gonderilen:guvenli])
        gonderilen = guvenli
    if mp3:
        oynatici.ekle(_coz(mp3)[gonderilen:])
    if not mp3:
        raise RuntimeError("edge-tts ses döndürmedi")


def _windows_sesi(metin: str) -> None:
    guvenli = metin.replace("'", "''")
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Add-Type -AssemblyName System.Speech; "
         f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{guvenli}')"],
        check=False,
    )


_konusma_kilidi = threading.Lock()  # zamanlayıcı/Claude bildirimi ile cevap üst üste binmesin


def konus(metin: str, kesici=None) -> bool:
    """Metni söyler. kesici: konuşma sırasında sık sık çağrılır, True dönerse konuşma kesilir.
    Kesildiyse True döndürür. Aynı anda tek konuşma: diğeri bitmesini bekler."""
    with _konusma_kilidi:
        return _konus(metin, kesici)


# edge-tts bazen ilk sesi 10+ sn geciktiriyor (2026-12-15'te 12,7 sn görüldü): bağlantı takılıyor.
# Bu kadar beklenip ses gelmezse takılan bağlantı bırakılıp yeni bağlantıyla bir kez daha denenir.
# (Windows'a geçmek son çare: bu bilgisayarda Türkçe Windows sesi yok, metni İngilizce aksanla okur.)
ILK_SES_SINIRI = 3.5
EDGE_DENEME = 2


def _konus(metin: str, kesici=None) -> bool:
    global son_ilk_ses, son_ilk_ses_ani
    son_ilk_ses = son_ilk_ses_ani = None
    if not metin:
        return False
    print(f"🔊 Jarvis: {metin}")
    baslangic = time.perf_counter()
    kesildi = False
    for deneme in range(1, EDGE_DENEME + 1):
        oynatici = _Oynatici()
        iptal = threading.Event()
        hata: list[Exception] = []

        def uret(oynatici=oynatici, iptal=iptal, hata=hata):
            try:
                if metin in _bellek:
                    oynatici.ekle(_bellek[metin])
                else:
                    asyncio.run(_edge_akis(metin, oynatici, iptal))
            except Exception as h:  # internet yoksa vb.
                hata.append(h)
            finally:
                oynatici.bitir()

        threading.Thread(target=uret, daemon=True).start()
        deneme_basi = time.perf_counter()
        gec_kaldi = False
        try:
            while not oynatici.bitti.wait(0.05):
                if kesici and kesici():
                    oynatici.durdur()
                    iptal.set()
                    kesildi = True
                    print("✋ Sözüm kesildi")
                    break
                if (oynatici.ilk_ses_zamani is None and metin not in _bellek and deneme < EDGE_DENEME
                        and time.perf_counter() - deneme_basi > ILK_SES_SINIRI):
                    iptal.set()  # takılan bağlantıyı bırak (arka planda kendiliğinden biter)
                    oynatici.durdur()
                    gec_kaldi = True
                    break
        finally:
            oynatici.kapat()
        if not gec_kaldi:
            break
        print(f"(ses servisi {ILK_SES_SINIRI:.1f} sn'de cevap vermedi, yeniden bağlanıyorum)")
        from . import gunluk
        gunluk.kaydet("edge-tts gec kaldi, yeniden baglanildi")
    if oynatici.ilk_ses_zamani:
        son_ilk_ses_ani = oynatici.ilk_ses_zamani
        son_ilk_ses = son_ilk_ses_ani - baslangic
    if hata and oynatici.ilk_ses_zamani is None and not kesildi:
        print(f"(edge-tts çalışmadı: {hata[0]}; Windows sesi kullanılıyor)")
        from . import gunluk
        gunluk.hata("edge-tts", hata[0])
        _windows_sesi(metin)
    return kesildi


def hazirla(cumleler: list[str]) -> None:
    """Sık kullanılan kısa cümleleri bir kez üretip yalnızca bellekte tutar (anında çalsın diye)."""
    async def topla(metin: str) -> bytes:
        veri = b""
        async for parca in edge_tts.Communicate(metin, config.TTS_SES).stream():
            if parca["type"] == "audio":
                veri += parca["data"]
        return veri

    for c in cumleler:
        try:
            _bellek[c] = _coz(asyncio.run(topla(c)))
        except Exception:
            pass
