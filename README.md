# Jarvis

Ücretsiz, Türkçe konuşan sesli asistan.

```
"Jarvis" → "Ne oldu?" → komutun   (veya tek nefeste: "Jarvis, Chrome'u aç") → Gemini anlar ve plan yazar → ajan uygular → sesli cevap
```

| Parça | Araç | Nerede çalışır |
|---|---|---|
| Uyandırma | Vosk küçük İngilizce modeli, yalnızca "jarvis" kelimesini dinler (`vosk-model/`) | Bilgisayarında |
| Kayıt | sounddevice + Silero VAD (`jarvis/veri/silero_vad.onnx`) konuşmanın bittiğini anlar | Bilgisayarında |
| Anlama (beyin) | Gemini Flash, ücretsiz katman — sesi doğrudan anlar | Google |
| Ajan | `jarvis/eylemler.py` | Bilgisayarında |
| Pencere ve ses | `jarvis/pencere.py` (Windows API + pycaw): kapat, öne getir, monitöre taşı, uygulama sesleri | Bilgisayarında |
| Konuşma | edge-tts (`tr-TR-AhmetNeural`), akışla çalınır; yedek: Windows sesi | Microsoft / yerel |

## Kurulum

```powershell
powershell -ExecutionPolicy Bypass -File .\kurulum.ps1
```

Betik sanal ortamı kurar, paketleri yükler, Vosk modelini indirir ve `.env` dosyasını oluşturur. Tekrar çalıştırmak güvenlidir.
Sonra https://aistudio.google.com/apikey adresinden ücretsiz API anahtarı alıp `.env` içindeki `GEMINI_API_KEY=` satırına yapıştır.

```powershell
.venv\Scripts\python main.py --yazi
```
(önce yazarak dene)

```powershell
.venv\Scripts\python main.py
```
(sesli mod — "Jarvis" de)

Model bulunamadı hatası alırsan `.venv\Scripts\python modeller.py` ile listeyi görüp `.env` içindeki `GEMINI_MODEL`'i değiştir.

## Kullanım

- "Jarvis" → "Ne oldu?" → komut. Ya da tek nefeste: "Jarvis, Chrome'u aç".
- Jarvis konuşurken "Jarvis" dersen susar ve seni dinler (`SOZ_KESME=1`). Hoparlör kullanıyorsan `0` yap.
- "Ne oldu?" bitmesini beklemeden konuşabilirsin: kulaklıkta kayıt soruyla aynı anda başlar (`KULAKLIK=1`).
  Hoparlör kullanıyorsan `KULAKLIK=0` ve `SOZ_KESME=0` yap; o zaman soru bitince konuş.
- Her komuttan sonra ekranda süreler görünür: `⏱  beyin 1.82s · eylem 0.00s · ilk ses 0.05s · cevaba kadar 1.87s`.
- Hız: Gemini 3 sn içinde cevap vermezse aynı soru yedek modele de sorulur, ilk gelen kullanılır (en fazla 15 sn).
  Başarılı eylemlerde Jarvis anında "Tamam." der, ayrıntılı cevap ekrana yazılır (`HIZLI_ONAY=1`; tam cevap için `0`).

## Gizlilik

- Konuşmalar, ses kayıtları ve cevaplar **diske yazılmaz**; yalnızca Jarvis açıkken ekranda görünür.
- Diske yazılan tek şey `onbellek/uygulamalar.json`: yüklü uygulamaların ad listesi (açılış hızlı olsun diye).
- Komut sesi, açık pencere başlıkları ve yüklü uygulama adları her komutta Gemini'ye gönderilir. Gemini ücretsiz katmanında Google bu verileri ürünlerini geliştirmek için kullanabilir.

## Yeni yetenek eklemek

1. `jarvis/eylemler.py` içine `(hedef, konum, deger) -> (başarılı, mesaj)` döndüren bir fonksiyon yaz, `EYLEMLER`'e ekle.
2. `jarvis/beyin.py` içindeki `TALIMAT`'a eylemin adını ve ne yaptığını yaz.

## Notlar

- `vosk-model/` klasörü git'e girmez; `kurulum.ps1` indirir.
- Yanlışlıkla uyanıyorsa `.env` içinde `UYANMA_ESIGI`'ni yükselt, duymuyorsa düşür. Ekranda `(jarvis duyuldu, güven 0.xx)` görürsün.
- Beyin, `GEMINI_MODEL` yoğun/kota dolu olursa `jarvis/beyin.py` içindeki `YEDEK_MODELLER`'i sırayla dener.
