# Jarvis

Ücretsiz, Türkçe konuşan sesli asistan.

```
"Jarvis" → "Ne oldu?" → komutun   (veya tek nefeste: "Jarvis, Chrome'u aç") → Gemini anlar ve plan yazar → ajan uygular → sesli cevap
```

| Parça | Araç | Nerede çalışır |
|---|---|---|
| Uyandırma | Vosk küçük İngilizce modeli, yalnızca "jarvis" kelimesini dinler (`vosk-model/`) | Bilgisayarında |
| Kayıt | sounddevice + sessizlik algılama | Bilgisayarında |
| Anlama (beyin) | Gemini Flash, ücretsiz katman — sesi doğrudan anlar | Google |
| Ajan | `jarvis/eylemler.py` | Bilgisayarında |
| Pencere ve ses | `jarvis/pencere.py` (Windows API + pycaw): kapat, öne getir, monitöre taşı, uygulama sesleri | Bilgisayarında |
| Konuşma | edge-tts (`tr-TR-AhmetNeural`), yedek: Windows sesi | Microsoft / yerel |

## Kurulum

1. https://aistudio.google.com/apikey adresinden ücretsiz API anahtarı al.
2. `.env` dosyasında `GEMINI_API_KEY=` satırına yapıştır.
3. Çalıştır:

```powershell
.venv\Scripts\python main.py --yazi
```
(önce yazarak dene)

```powershell
.venv\Scripts\python main.py
```
(sesli mod — "Jarvis" de)

Model bulunamadı hatası alırsan `.venv\Scripts\python modeller.py` ile listeyi görüp `.env` içindeki `GEMINI_MODEL`'i değiştir.

## Yeni yetenek eklemek

1. `jarvis/eylemler.py` içine `(hedef, konum, deger) -> (başarılı, mesaj)` döndüren bir fonksiyon yaz, `EYLEMLER`'e ekle.
2. `jarvis/beyin.py` içindeki `TALIMAT`'a eylemin adını ve ne yaptığını yaz.

## Notlar

- `vosk-model/` klasörü git'e girmez. Yeniden kurmak için https://alphacephei.com/vosk/models adresinden
  `vosk-model-small-en-us-0.15.zip` indirip `vosk-model` adıyla proje köküne aç.
- Yanlışlıkla uyanıyorsa `.env` içinde `UYANMA_ESIGI`'ni yükselt, duymuyorsa düşür. Ekranda `(jarvis duyuldu, güven 0.xx)` görürsün.
- Beyin, `GEMINI_MODEL` yoğun/kota dolu olursa `jarvis/beyin.py` içindeki `YEDEK_MODELLER`'i sırayla dener.
