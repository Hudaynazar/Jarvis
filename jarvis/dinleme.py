"""Mikrofon: "Jarvis"i bekler (Vosk), komutu susana kadar kaydeder (Silero VAD).

Hiçbir ses diske yazılmaz; kayıtlar yalnızca bellekte tutulur ve Gemini'ye gönderilir.
"""
import collections
import io
import json
import queue
import wave

import numpy as np
import onnxruntime as ort
import sounddevice as sd
import vosk

from . import config

SN = config.PARCA / config.ORNEKLEME  # bir parçanın süresi (0.08 sn)


class SesAlgilayici:
    """Silero VAD v4 (jarvis/veri/silero_vad.onnx, MIT). 16 kHz'de 512 örneklik pencerelerle çalışır."""

    PENCERE = 512

    def __init__(self):
        secenek = ort.SessionOptions()
        secenek.inter_op_num_threads = secenek.intra_op_num_threads = 1
        self.oturum = ort.InferenceSession(str(config.VAD_MODELI), secenek,
                                           providers=["CPUExecutionProvider"])
        self.sifirla()

    def sifirla(self) -> None:
        self.h = np.zeros((2, 1, 64), np.float32)
        self.c = np.zeros((2, 1, 64), np.float32)
        self.artik = np.zeros(0, np.float32)

    def olasilik(self, parca: np.ndarray) -> float:
        """Parçadaki konuşma olasılığı (içindeki pencerelerin en yükseği)."""
        x = np.concatenate([self.artik, parca.astype(np.float32) / 32768.0])
        en_yuksek = 0.0
        while len(x) >= self.PENCERE:
            cikti, self.h, self.c = self.oturum.run(None, {
                "input": x[None, :self.PENCERE], "sr": np.array(config.ORNEKLEME, np.int64),
                "h": self.h, "c": self.c})
            en_yuksek = max(en_yuksek, float(cikti[0, 0]))
            x = x[self.PENCERE:]
        self.artik = x
        return en_yuksek


class Kulak:
    def __init__(self):
        self.kuyruk: queue.Queue[np.ndarray] = queue.Queue()
        # Vosk'a yalnızca "jarvis" kelimesini dinlemesini söylüyoruz; başka her şey [unk] olur.
        vosk.SetLogLevel(-1)
        self.vosk = vosk.Model(str(config.KOK / "vosk-model"))
        self.vad = SesAlgilayici()
        self.bekleyen: tuple[bool, np.ndarray | None] | None = None  # söz kesmede yakalanan uyanma
        self.duraklatildi = False  # tepsiden "Duraklat": "Jarvis" aranmaz
        self.temizle()
        self.akis = sd.InputStream(
            samplerate=config.ORNEKLEME, channels=1, dtype="int16",
            blocksize=config.PARCA, device=config.MIKROFON,
            callback=lambda veri, *_: self.kuyruk.put(veri[:, 0].copy()),
        )
        self.akis.start()

    def calisiyor_mu(self) -> bool:
        return self.akis.active

    def kapat(self) -> None:
        try:
            self.akis.close()
        except Exception:
            pass

    def _parca(self) -> np.ndarray:
        while True:
            try:
                return self.kuyruk.get(timeout=2)
            except queue.Empty:
                if not self.calisiyor_mu():
                    raise RuntimeError("Mikrofon akışı durdu")

    def temizle(self) -> None:
        """Biriken sesi atar ve tanıyıcıyı sıfırlar."""
        while not self.kuyruk.empty():
            self.kuyruk.get_nowait()
        self.tanima = self._yeni_tanima()
        self.verilen = 0                     # tanıyıcıya verilen toplam örnek
        self.cumle: list[np.ndarray] = []    # şu anki cümlenin sesi
        self.cumle_basi = 0                  # cümlenin başladığı örnek
        self.bekleyen = None

    def _yeni_tanima(self) -> vosk.KaldiRecognizer:
        t = vosk.KaldiRecognizer(self.vosk, config.ORNEKLEME, json.dumps(["jarvis", "[unk]"]))
        t.SetWords(True)
        return t

    def _besle(self, parca: np.ndarray) -> tuple[bool, np.ndarray | None] | None:
        """Bir parçayı Vosk'a verir. "Jarvis" duyulduysa (True, sonrasındaki ses ya da None) döner."""
        self.cumle.append(parca)
        self.verilen += len(parca)
        if not self.tanima.AcceptWaveform(parca.tobytes()):
            return None  # cümle henüz bitmedi
        kelimeler = json.loads(self.tanima.Result()).get("result", [])
        cumle, bas = np.concatenate(self.cumle), self.cumle_basi
        self.cumle, self.cumle_basi = [], self.verilen
        for i, k in enumerate(kelimeler):
            if k["word"] != "jarvis":
                continue
            print(f"(jarvis duyuldu, güven {k['conf']:.2f})")
            if k["conf"] < config.UYANMA_ESIGI:
                continue
            if any(w["word"] == "[unk]" for w in kelimeler[i + 1:]):
                kes = max(0, int(k["end"] * config.ORNEKLEME) - bas)
                return True, cumle[kes:]  # "Jarvis, klasörü aç": komut başladı
            return True, None
        return None

    def uyanmayi_bekle(self) -> bytes | None:
        """'Jarvis' duyulunca döner. Aynı nefeste komut da söylendiyse onun WAV'ını döndürür."""
        sonuc, self.bekleyen = self.bekleyen, None
        duraklatilmisti = False
        while sonuc is None:
            parca = self._parca()
            if self.duraklatildi:  # tepsiden duraklatıldı: ses okunur ama "Jarvis" aranmaz
                duraklatilmisti = True
                continue
            if duraklatilmisti:  # sürdürüldü: duraklatma sırasındaki sesle başlama
                duraklatilmisti = False
                self.temizle()
                continue
            sonuc = self._besle(parca)
        _, devam = sonuc
        if devam is not None and len(devam):
            # sen susana kadar kaydetmeye devam et
            return self.komutu_kaydet(on_ek=devam, sessizlik=0.7)
        return None

    def soz_kesildi_mi(self) -> bool:
        """Jarvis konuşurken çağrılır, beklemez: biriken mikrofon sesinde "Jarvis" var mı?"""
        while not self.kuyruk.empty():
            sonuc = self._besle(self.kuyruk.get_nowait())
            if sonuc:
                self.bekleyen = sonuc  # uyanmayi_bekle() buradan devam eder
                return True
        return False

    def komutu_kaydet(self, en_uzun=12.0, bekleme=5.0, sessizlik=0.8,
                      on_ek: np.ndarray | None = None) -> bytes | None:
        """Konuşma başlayınca kaydeder, ~0.8 sn sessizlikte durur. WAV döndürür (bellekte).
        on_ek verilirse konuşma zaten başlamış sayılır (tek nefes komut)."""
        self.vad.sifirla()
        on_kayit = collections.deque(maxlen=6)  # konuşmadan önceki 480 ms: ilk hece kesilmesin
        kayit, basladi, sessiz, gecen = [], False, 0.0, 0.0
        if on_ek is not None and len(on_ek):
            kayit, basladi = [on_ek], True
            self.vad.olasilik(on_ek[-config.ORNEKLEME:])  # VAD'ı son bir saniyeyle ısıt
        while gecen < en_uzun:
            parca = self._parca()
            gecen += SN
            p = self.vad.olasilik(parca)
            if p >= config.VAD_BASLA:
                if not basladi:
                    kayit.extend(on_kayit)
                basladi, sessiz = True, 0.0
            elif basladi and p < config.VAD_BIT:
                sessiz += SN
            if basladi:
                kayit.append(parca)
                if sessiz >= sessizlik:
                    break
            else:
                on_kayit.append(parca)
                if gecen >= bekleme:
                    return None  # hiç konuşulmadı
        if not kayit:
            return None
        return _wav(np.concatenate(kayit))


def _wav(ses: np.ndarray) -> bytes:
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(config.ORNEKLEME)
        w.writeframes(ses.tobytes())
    return tampon.getvalue()
