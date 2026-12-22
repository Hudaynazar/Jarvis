# Jarvis — çalışma kuralları (Claude Code ve Codex)

Windows'ta çalışan, Türkçe konuşan, ücretsiz sesli asistan. Ayrıntılı mimari, kararlar ve durum
Obsidian'daki ikinci beyindedir: `Projects/Jarvis.md` (vault: "Developer Brain").
İletişim dili Türkçe. Kullanıcı İngilizce kelimeleri Türkçeyle karıştırır.

## Her işin sonunda: ikinci beyni güncelle (ZORUNLU)

Kullanıcı bunu açıkça istedi (2026-12-15): kod değiştiren, karar alınan ya da bir sorunun
nedeni bulunan her işin sonunda, kullanıcıya "bitti" demeden ÖNCE Obsidian güncellenir.
Sadece sona ekleme yetmez; eskiyen bölümler yerinde düzeltilir.

Araç: `araclar/obsidian_not.py` (Obsidian kapalıysa açar, uzun notu parçalayarak yazar,
geri okuyup doğrular, yarıda hata olursa eski hali geri yazar, sır ve ters bölü reddeder).

```powershell
.venv\Scripts\python araclar\obsidian_not.py oku    "Projects/Jarvis.md"
.venv\Scripts\python araclar\obsidian_not.py bolum  "Projects/Jarvis.md" "## Durum (2026-12-15)" yeni.md
.venv\Scripts\python araclar\obsidian_not.py ekle   "Solutions/Jarvis - Komut anlama sorunlari.md" ek.md
.venv\Scripts\python araclar\obsidian_not.py yaz    "Decisions/Jarvis - Yeni karar.md" not.md
.venv\Scripts\python araclar\obsidian_not.py listele Jarvis
```
Geçici `.md` dosyalarını proje dışına (oturumun scratchpad klasörüne) yaz. Git Bash'teki
`obsidian` komutunu kullanma: argümanları iletmiyor ve takılıyor.

Nereye ne yazılır (`System/Agent Rules.md` kuralları):

| Ne oldu | Hangi not | Nasıl |
| --- | --- | --- |
| Herhangi bir iş bitti | `Projects/Jarvis.md` | "Durum", "Açık sorunlar", "Yapılacaklar" bölümlerini `bolum` ile yerinde güncelle; `verified:` tarihini ve commit'i yaz |
| Bir tasarım/teknoloji kararı alındı ya da kullanıcı bir tercih bildirdi | `Decisions/Jarvis - <konu>.md` | Yeni not ya da ilgili karar notunun bölümü; neden, değerlendirilen alternatifler, doğrulama |
| Bir hatanın kök nedeni bulundu ve düzeltildi | `Solutions/Jarvis - Komut anlama sorunlari.md` (ya da konuya uygun yeni Solutions notu) | Belirti, kök neden, çözüm, doğrulama düzeyi (sentetik mi, gerçek mikrofon mu) |
| Başka projelerde de işe yarayacak bir bilgi | `Concepts/<konu>.md` | Projeden bağımsız yaz |
| Yeni not açıldı | `Home.md` "Aktif projeler" altındaki Jarvis satırı ve `Projects/Jarvis.md` | Wiki linki ekle |

Kurallar: tarih (YYYY-AA-GG) ve gerekçe yaz; `[[wiki linkleri]]` kullan; doğrulanmamış şeyi
doğrulanmış gibi yazma ("sentetik sesle denendi, gerçek mikrofonla denenmedi" gibi belirt);
API anahtarı/şifre yazma; kaynak kodu kopyalama, dosya yolu ve özet yaz.
Bitirirken kullanıcıya hangi notları güncellediğini söyle.

## Kullanıcı kararları (değiştirme, sor)

- Sıfır harcama: ücretli API yok. Beyin Gemini ücretsiz katmanı.
- Konuşmalar, ses kayıtları ve cevaplar diske YAZILMAZ; yalnızca ekranda görünür.
  Diskteki tek önbellek `onbellek/uygulamalar.json` (uygulama adları). İstisnalar (kullanıcı onayladı):
  `log/` yalnızca teknik olaylar (`jarvis/gunluk.py`: kullanıcı metni, ad, hata mesajı metni YASAK);
  "not al" dendiğinde notun metni Obsidian'a; Claude işlerinin çıktısı `Belgeler/Jarvis Claude`.
- Uyandırma düz "Jarvis" (Vosk). Kullanıcı kulaklık kullanır, oyun oynar (odak çalınmaz).
- git push yalnızca kullanıcı isteyince. `.env` asla commit edilmez.
- Depo HERKESE AÇIK: https://github.com/Hudaynazar/Jarvis (`origin`). Push'tan önce gönderilecek
  commit'lerde sır (API anahtarı, şifre, token) ve kişisel bilgi taraması yap. Commit e-postası
  GitHub'ın gizli adresi (bu depoda `git config user.email` ayarlı); kişisel e-posta commit'e girmez.

## Çalıştırma ve test

```powershell
powershell -ExecutionPolicy Bypass -File .\kurulum.ps1   # kurulum (tekrar çalıştırmak güvenli)
.venv\Scripts\python main.py --yazi                      # klavye modu
.venv\Scripts\python main.py                             # sesli mod
```

- Gerçek mikrofon olmadan test: `jarvis.dinleme.Kulak`'tan türeyen bir sınıfta `self.akis.stop()`
  yapıp `kuyruk`'a edge-tts ile üretilmiş 16 kHz sesi 1280 örneklik parçalarla (gerçek zamanlı
  için parça başına 0,08 sn bekleyerek) koy; `main.ses_modu`'nu bir iş parçacığında çalıştır.
  Komutların arasında da gerçek mikrofon gibi sürekli sessizlik akıt: akmazsa Vosk cümleyi bitirmez
  ve sonraki "Jarvis" kaçar (2026-12-15'te yanıltıcı test sonucu verdi). Sentetik "Jarvis, son ..."
  cümlesi hiç uyandırmıyor; bu sentetik sese özgü, başka cümle kullan.
- Test sırasında bilgisayarda gerçekten bir şey açılıp kapanmasın diye `eylemler.uygula`'yı
  sahte bir fonksiyonla değiştir. `main.isle`'yi çağıran HER testte bu zorunlu, plan ne beklenirse
  beklensin: 2026-12-22'de "zararsız" bir soru testinde Gemini `yaz` planladı ve kullanıcının açık
  dosyasına yazı düştü. `gunluk.kaydet`'i de değiştir ki testler gerçek `log/`'a karışmasın.
- Kullanıcının gerçek ekranını testte Gemini'ye gönderme: `ekran._goruntu`'yü örnek resimle değiştir.
- Her iş bitince kullanıcıya denemesi için başlatma komutunu ver (`.venv\Scripts\python main.py`).
- Değişiklik doğrulanınca commit at (mesaj Türkçe). Kullanıcı gerçek mikrofonla denemeden
  "çalışıyor" deme; "sentetik testte çalıştı" de.

## Kod haritası

`main.py` döngü (plan = adım listesi) · `jarvis/dinleme.py` Vosk + Silero VAD + söz kesme ·
`jarvis/beyin.py` Gemini (şema, yedek modeller, paralel yedek istek) · `jarvis/eylemler.py` ajan
(beyaz liste) · `jarvis/yetenekler.py` dosya, medya, not, zamanlayıcı, Claude Code ·
`jarvis/pencere.py` Windows API + pycaw · `jarvis/ses.py` edge-tts akışlı ses ·
`jarvis/yerel.py` sık komutları Vosk Türkçe ile internetsiz anlama ·
`jarvis/klavye.py` uygulamaların yazma kutusuna yazma (UI Automation + SendInput) ·
`jarvis/ekler.py` hava durumu, Spotify'da çal, Discord sustur, WhatsApp'ta kişinin sohbetini aç ·
`jarvis/ekran.py` ekrana bakma (yalnızca istenince, görüntü bellekte) ·
`jarvis/tepsi.py` tepsi simgesi, açılışta başlatma · `jarvis/gunluk.py` teknik log · `jarvis/config.py` `.env`
