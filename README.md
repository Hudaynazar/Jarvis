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
| Ajan | `jarvis/eylemler.py`, ek yetenekler `jarvis/yetenekler.py` | Bilgisayarında |
| Tepsi simgesi | `jarvis/tepsi.py` (pystray): durum rengi, duraklat, açılışta başlat, çıkış | Bilgisayarında |
| Uzun işler | Claude Code (`claude -p`, Claude Pro kotan), ayrı klasörde, komut çalıştıramaz | Anthropic |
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
- Ne yapabilir (birden fazlasını tek cümlede söyleyebilirsin: "Spotify'ı aç ve sesini 30 yap"):
  - Uygulama/klasör aç, kapat, öne getir, monitöre taşı; genel ya da uygulama bazında ses.
  - Dosya: "masaüstündeki rapor pdf'ini aç", "son indirdiğim dosyayı aç", "goodbye dpi readme nerede".
  - Medya: "şarkıyı geç", "müziği durdur", "önceki şarkı".
  - Not: "not al, süt almayı unutma", "notlarımı oku", "süt notunu sil", "son notu sil", "bütün notları sil"
    (Obsidian kasasında `Inbox/Jarvis notlari.md`; silinenler kasadaki `.trash/Jarvis silinen notlar.md` dosyasına gider).
  - Zamanlayıcı: "10 dakika sonra çayı hatırlat", "saat 23:30'da uyumamı hatırlat", "ne kadar kaldı", "iptal et".
  - Claude'a iş: "Claude'a sor, asyncio'yu anlatan kısa bir özet dosyası yazsın". Claude `Belgeler\Jarvis Claude`
    klasöründe çalışır, bitince Jarvis haber verir. İlk kullanımdan önce terminalde bir kez `claude` yazıp giriş yap.
  - Yazma: "WhatsApp'a tamam yaz", "Claude'a şunu yaz: ...", "buraya merhaba yaz" (açık sohbetin/kutunun içine yazar,
    GÖNDERMEZ). Göndermek için "... yaz ve gönder" ya da ardından "gönder" de.
    WhatsApp, Claude, Discord gibi uygulamalarda pencereyi öne getirmeden, klavyeyi kullanmadan yazar (oyun oynarken
    de): uygulamada yazmak istediğin sohbet açık ve mesaj kutusu seçili olmalı. Arkadan olmazsa ve tam ekran bir
    şeyde değilsen uygulamayı öne getirip yazar; oyundaysan öne getirmez, söyler. WhatsApp'ı "arka plana al"
    ya da "küçült" dersen küçültür (kapatmaz); küçültülmüşken de yazabilir. Pencereyi kapatırsan (tepsiye inerse)
    WhatsApp açık sohbeti de kapatır, o zaman yazamaz.
  - Pencere: "WhatsApp'ı arka plana al / küçült" (kapatmaz), "öne getir" (tepsideyse geri açar).
  - Hızlı yerel komutlar (internetsiz, ~0,3-0,6 sn, yalnızca işlemci): "sesi kıs/aç/kapat", "sesi yüzde 50 yap",
    "müziği durdur/başlat", "sonraki/önceki şarkı", "saat kaç", "gönder", "WhatsApp'ı arka plana al",
    "WhatsApp'a ... yaz (ve gönder)". Vosk Türkçe modeli (`vosk-model-tr`, ~37 MB indirme, ~90 MB bellek) duyar;
    cümle kalıba tam uymazsa ya da emin değilse komut Gemini'ye gider. Kapatmak için `.env`: `YEREL_KOMUT=0`.
  - Ezber: yerelin anlamadığı bir komutu Gemini çözer ve iş başarılı olursa Jarvis o cümleyi (Vosk'un nasıl
    duyduğuyla birlikte) hatırlar; aynı şeyi tekrar söyleyince internete gitmez. Uygulama adını yanlış duyduysa
    ("Steam" -> "zihnini") o yanlış duyuşu da ad olarak öğrenir: sonra "zihnini kapat" da yerelde çalışır.
    Ezber YALNIZCA BELLEKTE: diske yazılmaz, Jarvis kapanınca silinir. Mesaj yazma gibi serbest metinli
    komutlar ezberlenmez.
  - Sık komutların farklı söylenişleri de internetsiz: "müziği durdurur musun", "sesi biraz kıs", "bir sonraki
    şarkıya geç", "mikrofonumu kapat", "Spotify'ı kapatır mısın". "Müziği kapatma" gibi benzeyen ama tersini
    söyleyen cümleler yerelde çalıştırılmaz, Gemini'ye sorulur.
  - Uygulama adları da internetsiz: "Spotify'ı aç", "Discord'u kapat", "Chrome'u öne getir",
    "Discord'un sesini kıs". Ad, "Jarvis" için açık olan İngilizce Vosk modeliyle yalnızca bilgisayardaki
    uygulama adları dinlenerek duyulur; fiil Türkçe modelden alınır.
  - Hava durumu: "hava nasıl", "yarın yağmur var mı", "İzmir'de bu hafta hava". Open-Meteo (ücretsiz,
    anahtarsız; yalnızca şehir adı gider). Varsayılan şehir `.env`: `SEHIR=İstanbul`.
  - WhatsApp'ta kişiye yazma: "Ali'ye yaz akşam geliyorum". Jarvis WhatsApp'ın arama kutusunda kişiyi bulur,
    sohbetini arkadan açar (pencere öne gelmez) ve yazar; o komutta "ve gönder" denmiş olsa bile GÖNDERMEZ,
    "Ali sohbetine yazdım, doğru kişiyse 'gönder' de" der. Ad bulunamazsa ya da iki kişi çok benzerse
    ("Ali Yılmaz", "Ali Kaya") hiçbir şey yazmaz, sorar.
  - Spotify: "Spotify'da Tarkan çal", "Duman'dan Bu Akşam'ı aç". Spotify'ın kendi arama adresiyle arar,
    en üstteki sonuca arkadan basar; Spotify bir an öne gelirse odak hemen önceki pencereye (oyuna) geri
    verilir. Spotify kapalıysa açar, tepsideyse çaldıktan sonra tepsiye geri koyar.
  - Discord: "mikrofonumu kapat/aç", "sağırlaştır". Discord'un kendi düğmelerine arkadan basılır
    (kısayol tanımlamak gerekmez; Discord tepsideyken de, oyun açıkken de öne gelmez).
  - Ekrana bakma: "ekranıma bak", "ekranda ne yazıyor", "bu hata ne demek", "şu yazıyı çevir", "ikinci monitöre
    bak". Öndeki pencerenin (ya da söylenen monitörün) görüntüsüne bakıp sesli cevap verir. Ekranda gördüğü
    bir şeyi, sen "yaz" ya da "gönder" demedikçe hiçbir yere yazmaz/göndermez. Kapatmak için `EKRANA_BAK=0`.
  - Google/YouTube araması, saat, sohbet.
- Tepsi simgesi (sağ altta): mavi dinliyor, yeşil seni kaydediyor, sarı düşünüyor, mor konuşuyor, gri duraklatıldı.
  Sağ tık: Duraklat/Sürdür, Windows açılışında başlat, Çıkış.
- Windows açılışında başlatma: tepsi menüsünden ya da `.venv\Scripts\python main.py --otomatik-baslat ac` (`kapat`).
- Her komuttan sonra ekranda süreler görünür: `⏱  beyin 1.82s · eylem 0.00s · ilk ses 0.05s · cevaba kadar 1.87s`.
- Hız: Gemini 3 sn içinde cevap vermezse aynı soru yedek modele de sorulur, ilk gelen kullanılır (en fazla 15 sn).
  Başarılı eylemlerde Jarvis anında "Tamam." der, ayrıntılı cevap ekrana yazılır (`HIZLI_ONAY=1`; tam cevap için `0`).

## Gizlilik

- Konuşmalar, ses kayıtları ve cevaplar **diske yazılmaz**; yalnızca Jarvis açıkken ekranda görünür.
- Diske yazılanlar:
  - `onbellek/uygulamalar.json`: yüklü uygulamaların ad listesi (açılış hızlı olsun diye).
  - `log/jarvis-YYYY-AA-GG.log` (7 gün): yalnızca teknik olaylar (eylem türü, başarılı mı, süreler, hata türü ve
    kod satırı). Söylediklerin, cevaplar, dosya/pencere/uygulama adları ve hata mesajlarının metni yazılmaz. `LOG=0` kapatır.
  - Yalnızca "not al" dediğinde, notun metni Obsidian kasana.
  - Claude'a verdiğin işlerin çıktı dosyaları `Belgeler\Jarvis Claude` klasörüne.
- Ekran görüntüsü yalnızca ekrana bakmasını istediğinde alınır, diske yazılmaz ve Gemini'ye gönderilir. Ücretsiz
  katmanda Google bunu da ürünlerini geliştirmek için kullanabilir: önünde şifre, banka ya da özel bir yazışma varken isteme.
- Dosya adları Gemini'ye gönderilmez (dosya eşleştirmesi bilgisayarında yapılır).
- Komut sesi, açık pencere başlıkları ve yüklü uygulama adları her komutta Gemini'ye gönderilir. Başlıkları göndermek
  istemezsen `PENCERE_BASLIKLARI=0` (yalnızca program adları gider). Gemini ücretsiz katmanında Google bu verileri
  ürünlerini geliştirmek için kullanabilir.

## Yeni yetenek eklemek

1. `jarvis/yetenekler.py` içine `(hedef, konum, deger) -> (başarılı, mesaj)` döndüren bir fonksiyon yaz, oradaki `EYLEMLER`'e ekle
   (sonucu her zaman söylenecekse `BILGI_VEREN`'e de).
2. `jarvis/beyin.py` içindeki `TALIMAT`'a eylemin adını ve ne yaptığını yaz.

## Notlar

- `vosk-model/` klasörü git'e girmez; `kurulum.ps1` indirir.
- Yanlışlıkla uyanıyorsa `.env` içinde `UYANMA_ESIGI`'ni yükselt, duymuyorsa düşür. Ekranda `(jarvis duyuldu, güven 0.xx)` görürsün.
- Beyin, `GEMINI_MODEL` yoğun/kota dolu olursa `jarvis/beyin.py` içindeki `YEDEK_MODELLER`'i sırayla dener.
