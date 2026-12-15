"""Mikrofon: uyandırma kelimesini bekler, sonra komutu susana kadar kaydeder."""
import io
import json
import queue
import wave

import numpy as np
import sounddevice as sd
import vosk

from . import config


class Kulak:
    def __init__(self):
        self.kuyruk: queue.Queue[np.ndarray] = queue.Queue()
        # Vosk'a yalnızca "jarvis" kelimesini dinlemesini söylüyoruz; başka her şey [unk] olur.
        vosk.SetLogLevel(-1)
        self.vosk = vosk.Model(str(config.KOK / "vosk-model"))
        self.temizle()
        self.gurultu = 200.0  # ortam gürültüsü tahmini (RMS)
        self.akis = sd.InputStream(
            samplerate=config.ORNEKLEME, channels=1, dtype="int16",
            blocksize=config.PARCA, device=config.MIKROFON,
            callback=lambda veri, *_: self.kuyruk.put(veri[:, 0].copy()),
        )
        self.akis.start()

    def _parca(self) -> np.ndarray:
        return self.kuyruk.get()

    def temizle(self) -> None:
        """Jarvis konuşurken biriken sesi atar (kendi sesine uyanmasın)."""
        while not self.kuyruk.empty():
            self.kuyruk.get_nowait()
        self.tanima = self._yeni_tanima()
        self.verilen = 0                     # tanıyıcıya verilen toplam örnek
        self.cumle: list[np.ndarray] = []    # şu anki cümlenin sesi
        self.cumle_basi = 0                  # cümlenin başladığı örnek

    def _yeni_tanima(self) -> vosk.KaldiRecognizer:
        t = vosk.KaldiRecognizer(self.vosk, config.ORNEKLEME, json.dumps(["jarvis", "[unk]"]))
        t.SetWords(True)
        return t

    def uyanmayi_bekle(self) -> bytes | None:
        """'Jarvis' duyulunca döner. Aynı nefeste komut da söylendiyse onun WAV'ını döndürür."""
        while True:
            parca = self._parca()
            rms = float(np.sqrt(np.mean(parca.astype(np.float32) ** 2)))
            self.gurultu = 0.98 * self.gurultu + 0.02 * rms
            self.cumle.append(parca)
            self.verilen += len(parca)
            if not self.tanima.AcceptWaveform(parca.tobytes()):
                continue  # cümle henüz bitmedi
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
                    # "Jarvis, klasörü aç": komut başladı; sen susana kadar kaydetmeye devam et
                    return self.komutu_kaydet(on_ek=cumle[kes:], sessizlik=0.7)
                return None

    def komutu_kaydet(self, en_uzun=12.0, bekleme=5.0, sessizlik=0.9,
                      on_ek: np.ndarray | None = None) -> bytes | None:
        """Konuşma başlayınca kaydeder, ~0.9 sn sessizlikte durur. WAV döndürür.
        on_ek verilirse konuşma zaten başlamış sayılır (tek nefes komut)."""
        sn = config.PARCA / config.ORNEKLEME
        esik = max(self.gurultu * 3.0, 350.0)
        kayit, basladi, sessiz, gecen = [], False, 0.0, 0.0
        if on_ek is not None and len(on_ek):
            kayit, basladi = [on_ek], True
        while gecen < en_uzun:
            parca = self._parca()
            gecen += sn
            rms = float(np.sqrt(np.mean(parca.astype(np.float32) ** 2)))
            if rms > esik:
                basladi, sessiz = True, 0.0
            elif basladi:
                sessiz += sn
            if basladi:
                kayit.append(parca)
                if sessiz >= sessizlik:
                    break
            elif gecen >= bekleme:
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
