"""Konuşma (TTS): edge-tts ile Türkçe ses, olmazsa Windows'un kendi sesi."""
import asyncio
import hashlib
import subprocess

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

from . import config


async def _edge_mp3(metin: str) -> bytes:
    veri = b""
    async for parca in edge_tts.Communicate(metin, config.TTS_SES).stream():
        if parca["type"] == "audio":
            veri += parca["data"]
    return veri


def _mp3_al(metin: str) -> bytes:
    """Aynı cümleyi bir kez üretip önbelleğe koyar ("Ne oldu?" anında çalsın diye)."""
    anahtar = hashlib.sha1(f"{config.TTS_SES}|{metin}".encode()).hexdigest()[:16]
    dosya = config.ONBELLEK / f"{anahtar}.mp3"
    if dosya.exists():
        return dosya.read_bytes()
    veri = asyncio.run(_edge_mp3(metin))
    if len(metin) < 60:  # yalnızca kısa, tekrar edecek cümleleri sakla
        dosya.write_bytes(veri)
    return veri


def _windows_sesi(metin: str) -> None:
    guvenli = metin.replace("'", "''")
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Add-Type -AssemblyName System.Speech; "
         f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{guvenli}')"],
        check=False,
    )


def konus(metin: str) -> None:
    if not metin:
        return
    print(f"🔊 Jarvis: {metin}")
    try:
        mp3 = _mp3_al(metin)
        ses = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1)
        dizi = np.frombuffer(ses.samples, dtype=np.int16)
        sd.play(dizi, ses.sample_rate)
        sd.wait()
    except Exception as hata:  # internet yoksa vb.
        print(f"(edge-tts çalışmadı: {hata}; Windows sesi kullanılıyor)")
        _windows_sesi(metin)


def hazirla(cumleler: list[str]) -> None:
    """Başlangıçta sık kullanılan cümleleri önbelleğe alır."""
    for c in cumleler:
        try:
            _mp3_al(c)
        except Exception:
            pass
