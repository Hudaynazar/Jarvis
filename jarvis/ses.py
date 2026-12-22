"""Konuşma (TTS): edge-tts ile Türkçe ses, akışla çalınır; olmazsa Windows'un kendi sesi.

Diske hiçbir şey yazılmaz. Sık kullanılan kısa cümleler ("Ne oldu?") yalnızca bellekte tutulur.
"""
import asyncio
import collections
import concurrent.futures
import contextlib
import subprocess
import threading
import time

import aiohttp
import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd
from edge_tts import communicate as ec
from edge_tts import constants as ek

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


class _Kirpici:
    """Sesin başındaki ve sonundaki sessizliği atar. edge-tts her cümlenin başına 0,2-0,45 sn,
    sonuna ~1,1 sn sessizlik koyuyor (2026-12-19 ölçümü): Jarvis geç başlıyor, bitince de bir
    saniye daha "konuşuyor" sayılıyordu. Cümle içindeki duraklar korunur."""
    ESIK = 200                    # bundan yüksek örnek (16 bit) ses sayılır
    ON = int(0.05 * ORNEKLEME)    # ilk sesten önce bırakılan pay
    SON = int(0.15 * ORNEKLEME)   # son sesten sonra bırakılan pay

    def __init__(self, ver):
        self.ver = ver
        self.bekleyen = np.empty(0, dtype=np.int16)
        self.basladi = False

    def ekle(self, yeni: np.ndarray) -> None:
        tum = np.concatenate([self.bekleyen, yeni])
        sesli = np.flatnonzero(np.abs(tum.astype(np.int32)) > self.ESIK)
        if not len(sesli):
            self.bekleyen = tum if self.basladi else tum[-self.ON:]
            return
        bas = 0 if self.basladi else max(0, sesli[0] - self.ON)
        self.basladi = True
        self.ver(tum[bas:sesli[-1] + 1])
        self.bekleyen = tum[sesli[-1] + 1:]  # durak mı, sondaki sessizlik mi: devamı gelince belli olur

    def bitir(self) -> None:
        if self.basladi:
            self.ver(self.bekleyen[:self.SON])


# ---- edge-tts bağlantısı: cevap hazır olmadan ÖNCE açılır ----
# Her cümlede yeniden bağlanmak ~0,75 sn sürüyor; bağlantı açıksa ilk ses ~0,25 sn'de geliyor
# (2026-12-19 ölçümü). baglan() komut düşünülürken çağrılır; o sırada hiçbir metin gönderilmez.
# Sunucu boşta duran bağlantıyı 20-45 sn arasında kapatıyor. Hazır bağlantı yoksa ya da bozuksa
# edge-tts kütüphanesinin kendi yolu kullanılır.
BAGLANTI_OMRU = 20.0
HAZIR_ILK_SES_SINIRI = 1.5  # hazır bağlantı bu sürede ses vermezse bırakılır, yenisi açılır

_dongu: asyncio.AbstractEventLoop | None = None
_dongu_kilidi = threading.Lock()
_hazir: asyncio.Future | None = None  # yalnızca _dongu içinde dokunulur; sonucu (oturum, ws, zaman)


def _arka_dongu() -> asyncio.AbstractEventLoop:
    global _dongu
    with _dongu_kilidi:
        if _dongu is None:
            _dongu = asyncio.new_event_loop()
            threading.Thread(target=_dongu.run_forever, daemon=True, name="edge-tts").start()
        return _dongu


async def _ac():
    oturum = aiohttp.ClientSession(trust_env=True)
    try:
        ws = await asyncio.wait_for(oturum.ws_connect(
            f"{ek.WSS_URL}&ConnectionId={ec.connect_id()}&Sec-MS-GEC={ec.DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={ek.SEC_MS_GEC_VERSION}", compress=15,
            headers=ec.DRM.headers_with_muid(ek.WSS_HEADERS), ssl=ec.SSL_CTX), 5)
    except BaseException:
        await oturum.close()
        raise
    return oturum, ws, time.monotonic()


async def _birak(gelecek: asyncio.Future | None) -> None:
    """Hazır bağlantıyı kapatır (açılıyorsa açılmasını bekleyip kapatır)."""
    try:
        if gelecek:
            await (await gelecek)[0].close()
    except Exception:
        pass


def _hazira_koy(gelecek: asyncio.Future) -> None:
    global _hazir
    _hazir = gelecek

    def eskidi():
        global _hazir
        if _hazir is gelecek:  # hiç kullanılmadı
            _hazir = None
            asyncio.ensure_future(_birak(gelecek))
    asyncio.get_running_loop().call_later(BAGLANTI_OMRU, eskidi)


async def _baglan() -> None:
    if _hazir is not None:
        if not _hazir.done():
            return
        if not _hazir.exception():
            _, ws, ani = _hazir.result()
            yas = time.monotonic() - ani
            if not ws.closed and yas < BAGLANTI_OMRU / 2:
                return
            if not ws.closed and yas < BAGLANTI_OMRU:
                # Yaşlanıyor ama hâlâ kullanılır: yenisi açılana kadar elde tut
                yeni = asyncio.ensure_future(_ac())
                await asyncio.wait([yeni])
                eski = _hazir
                _hazira_koy(yeni)
                await _birak(eski)
                return
    eski = _hazir
    _hazira_koy(asyncio.ensure_future(_ac()))
    await _birak(eski)


def baglan() -> None:
    """Konuşma birazdan gelecek: bağlantıyı arka planda şimdiden aç. Beklemez, hata vermez."""
    try:
        asyncio.run_coroutine_threadsafe(_baglan(), _arka_dongu())
    except Exception:
        pass


async def _ws_konus(ws, metin: str):
    """Açık bağlantıdan bir cümle ister, MP3 parçalarını verir (edge-tts'in protokolü)."""
    ayar = edge_tts.Communicate(metin, config.TTS_SES)
    metinler = list(ayar.texts)
    if len(metinler) != 1:
        raise ValueError("uzun metin: kütüphanenin yolu kullanılacak")
    await ws.send_str(
        f"X-Timestamp:{ec.date_to_string()}\r\nContent-Type:application/json; charset=utf-8\r\n"
        "Path:speech.config\r\n\r\n"
        '{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"false",'
        '"wordBoundaryEnabled":"false"},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')
    await ws.send_str(ec.ssml_headers_plus_data(
        ec.connect_id(), ec.date_to_string(), ec.mkssml(ayar.tts_config, metinler[0])))
    bitis = time.monotonic() + HAZIR_ILK_SES_SINIRI
    geldi = False
    while True:
        mesaj = await asyncio.wait_for(ws.receive(), 10 if geldi else max(0.01, bitis - time.monotonic()))
        if mesaj.type == aiohttp.WSMsgType.BINARY:
            baslik = int.from_bytes(mesaj.data[:2], "big")
            veri = mesaj.data[2 + baslik:]
            if veri:
                geldi = True
                yield veri
        elif mesaj.type == aiohttp.WSMsgType.TEXT:
            if "Path:turn.end" in mesaj.data:
                if not geldi:
                    raise RuntimeError("edge-tts ses döndürmedi")
                return
        else:
            raise ConnectionError("edge-tts bağlantısı kapandı")


async def _mp3_parcalari(metin: str):
    """Varsa hazır bağlantıdan, yoksa ya da ses gelmeden bozulursa kütüphaneyle yeni bağlantıdan."""
    global _hazir
    gelecek, _hazir = _hazir, None
    neden = "yok"  # hazır bağlantı neden kullanılamadı (teknik log için)
    if gelecek is not None:
        neden = "eski ya da kapali"
        verildi = saglam = False
        try:
            _, ws, ani = await gelecek
            if not ws.closed and time.monotonic() - ani < BAGLANTI_OMRU:
                async for veri in _ws_konus(ws, metin):
                    verildi = True
                    yield veri
                saglam = True
        except Exception as hata:
            if verildi:
                raise
            neden = type(hata).__name__
        finally:
            if saglam and _hazir is None:  # sonraki cümle için sakla
                yeni = asyncio.get_running_loop().create_future()
                yeni.set_result((*gelecek.result()[:2], time.monotonic()))
                _hazira_koy(yeni)
            else:
                asyncio.ensure_future(_birak(gelecek))
        if saglam:
            return
    from . import gunluk
    gunluk.kaydet(f"ses: hazir baglanti kullanilamadi ({neden})")
    async for parca in edge_tts.Communicate(metin, config.TTS_SES).stream():
        if parca["type"] == "audio":
            yield parca["data"]


async def _edge_akis(metin: str, ver) -> None:
    """MP3 parçaları geldikçe çözer ve yeni örnekleri (baş/son sessizliği atarak) ver()'e verir.
    Yarım MP3'ün çözümü tamamının önekiyle birebir aynı (2026-12-15'te ölçüldü), son kare hariç."""
    mp3, gonderilen = b"", 0
    kirpici = _Kirpici(ver)
    async with contextlib.aclosing(_mp3_parcalari(metin)) as parcalar:
        async for veri in parcalar:
            mp3 += veri
            ornekler = _coz(mp3)
            guvenli = max(gonderilen, len(ornekler) - MP3_KARE)  # son kare eksik olabilir, bekle
            kirpici.ekle(ornekler[gonderilen:guvenli])
            gonderilen = guvenli
    if not mp3:
        raise RuntimeError("edge-tts ses döndürmedi")
    kirpici.ekle(_coz(mp3)[gonderilen:])
    kirpici.bitir()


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
        hata: list[Exception] = []
        akis = None
        if metin not in _bellek:
            akis = asyncio.run_coroutine_threadsafe(_edge_akis(metin, oynatici.ekle), _arka_dongu())

        def uret(oynatici=oynatici, akis=akis, hata=hata):
            try:
                if akis:
                    akis.result()
                else:
                    oynatici.ekle(_bellek[metin])
            except concurrent.futures.CancelledError:
                pass  # söz kesildi ya da bağlantı takıldı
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
                    if akis:
                        akis.cancel()
                    kesildi = True
                    print("✋ Sözüm kesildi")
                    break
                if (oynatici.ilk_ses_zamani is None and akis and deneme < EDGE_DENEME
                        and time.perf_counter() - deneme_basi > ILK_SES_SINIRI):
                    akis.cancel()  # takılan bağlantıyı bırak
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
    for c in cumleler:
        parcalar: list[np.ndarray] = []
        try:
            asyncio.run_coroutine_threadsafe(_edge_akis(c, parcalar.append), _arka_dongu()).result(20)
            _bellek[c] = np.concatenate(parcalar)
        except Exception:
            pass
