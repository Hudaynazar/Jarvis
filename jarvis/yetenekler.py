"""Ek yetenekler: dosya açma/arama, medya tuşları, not alma, zamanlayıcı, Claude Code'a iş devretme.

Her eylem eylemler.py'dekiler gibi (hedef, konum, deger) alır ve (başarılı_mı, mesaj) döndürür.
"""
import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from rapidfuzz import fuzz, process

from . import config, eylemler, gunluk
from .eylemler import ATLA, KONUMLAR, _sade, baslat

# Başka iş parçacıklarından (zamanlayıcı, Claude) kullanıcıya haber vermek için.
# main.py bunu "ekrana yaz + sesli söyle" ile değiştirir.
BILDIR = print


# ---- Dosyalar: kullanıcı klasörlerindeki dosyalar arka planda dizinlenir ----
# Dosya adları yalnızca RAM'de tutulur, Gemini'ye gönderilmez (eşleştirme burada yapılır).

DOSYA_KOKLERI = ("masaüstü", "belgeler", "indirilenler", "resimler", "müzik", "videolar")
DOSYA_DERINLIK = 5
EN_FAZLA_DOSYA = 300_000
# Kod projelerinin içindeki üretilmiş/test dosyaları kullanıcının aradığı dosya değildir
DOSYA_ATLA = ATLA | {"dist", "build", "site-packages", "vendor", "target", "fixtures", "tests", "test",
                     "bin", "obj", ".next", "coverage", "out"}
TURLER = {  # kullanıcının söylediği tür -> uzantılar
    "pdf": {".pdf"},
    "word": {".doc", ".docx", ".odt", ".rtf"},
    "excel": {".xls", ".xlsx", ".csv", ".ods"},
    "sunum": {".ppt", ".pptx", ".odp"}, "powerpoint": {".ppt", ".pptx"},
    "resim": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp"},
    "fotograf": {".jpg", ".jpeg", ".png", ".heic", ".webp"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "muzik": {".mp3", ".wav", ".flac", ".m4a", ".ogg"}, "sarki": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "metin": {".txt", ".md"}, "not": {".txt", ".md"},
    "zip": {".zip", ".rar", ".7z"}, "arsiv": {".zip", ".rar", ".7z"},
    "kurulum": {".exe", ".msi"},
}

_DOSYALAR: dict[str, list[Path]] = {}  # sade ad (uzantısız) -> yollar
_dosya_hazir = threading.Event()
_dosya_kilidi = threading.Lock()
_son_dosya_tarama = 0.0


def _dosya_tara(kok: Path, derinlik: int, tablo: dict, sayac: list[int]) -> None:
    if derinlik < 0 or sayac[0] > EN_FAZLA_DOSYA:
        return
    try:
        with os.scandir(kok) as it:
            for g in it:
                ad = g.name
                if ad.startswith((".", "$", "~$")) or ad.lower() in DOSYA_ATLA:
                    continue
                if g.is_dir(follow_symlinks=False):
                    _dosya_tara(Path(g.path), derinlik - 1, tablo, sayac)
                elif g.is_file(follow_symlinks=False) and not ad.lower().endswith((".lnk", ".ini", ".tmp")):
                    tablo.setdefault(_sade(Path(ad).stem), []).append(Path(g.path))
                    sayac[0] += 1
    except OSError:
        pass


def _dosyalari_indeksle() -> None:
    global _DOSYALAR, _son_dosya_tarama
    with _dosya_kilidi:
        tablo: dict[str, list[Path]] = {}
        sayac = [0]
        for k in DOSYA_KOKLERI:
            _dosya_tara(KONUMLAR[k], DOSYA_DERINLIK, tablo, sayac)
        for yollar in tablo.values():  # aynı dosya iki kökten gelmiş olabilir (OneDrive vb.)
            yollar[:] = list(dict.fromkeys(yollar))
        _DOSYALAR = tablo
        _son_dosya_tarama = time.monotonic()
    _dosya_hazir.set()


threading.Thread(target=_dosyalari_indeksle, daemon=True).start()


def _uzantilar(tur: str) -> set[str] | None:
    tur = _sade(tur).replace(" ", "")
    if not tur:
        return None
    if tur in TURLER:
        return TURLER[tur]
    return {"." + tur.lstrip(".")}  # "docx", ".mp3" gibi doğrudan uzantı


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def dosya_bul(ad: str, konum: str = "", tur: str = "") -> Path | None:
    """En iyi eşleşen dosya. Ad boşsa konumdaki (ya da her yerdeki) en yeni dosya."""
    _dosya_hazir.wait(timeout=20)
    kok = KONUMLAR.get(konum.strip().lower())
    uzanti = _uzantilar(tur)
    # ad "rapor.pdf" diye gelirse uzantıyı ayır
    if not uzanti and Path(ad).suffix and len(Path(ad).suffix) <= 6:
        uzanti, ad = {Path(ad).suffix.lower()}, Path(ad).stem

    def uygun(p: Path) -> bool:
        return (not kok or kok in p.parents) and (not uzanti or p.suffix.lower() in uzanti) and p.exists()

    if not _sade(ad):
        if not kok and not uzanti:
            return None
        hepsi = [p for yollar in list(_DOSYALAR.values()) for p in yollar if uygun(p)]
        return max(hepsi, key=_mtime, default=None)

    for deneme in range(2):
        tablo = _DOSYALAR
        eslesmeler = process.extract(_sade(ad), list(tablo), scorer=fuzz.WRatio, limit=30, score_cutoff=75)
        adaylar = [(puan, _mtime(p), p) for anahtar, puan, _ in eslesmeler for p in tablo[anahtar] if uygun(p)]
        if adaylar:
            # önce puan, eşitse en yeni değiştirilen
            return max(adaylar, key=lambda a: (round(a[0]), a[1]))[2]
        if deneme == 0 and time.monotonic() - _son_dosya_tarama >= 5:
            print("(dosya bulunamadı, liste yenileniyor)")
            _dosyalari_indeksle()
        else:
            break
    return None


def _konum_adi(p: Path) -> str:
    for ad, yol in KONUMLAR.items():
        if ad != "ev" and (p.parent == yol):
            return f"{ad} klasöründe"
    return f"{p.parent.name} klasöründe"


def dosya_ac(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    yol = dosya_bul(hedef, konum, deger)
    if not yol:
        return False, f"'{hedef or deger}' adında bir dosya bulamadım."
    print(f"📄 {yol}")
    baslat(str(yol))
    return True, f"{yol.name} dosyasını açıyorum."


def dosya_ara(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    """Dosyayı bulur, Gezgin'de seçili olarak gösterir ve nerede olduğunu söyler."""
    yol = dosya_bul(hedef, konum, deger)
    if not yol:
        return False, f"'{hedef or deger}' adında bir dosya bulamadım."
    print(f"📄 {yol}")
    subprocess.Popen(["explorer.exe", f"/select,{yol}"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return True, f"{yol.stem}, {_konum_adi(yol)}. Gösteriyorum."


# ---- Medya tuşları: çalan uygulamaya (Spotify, YouTube...) gider, odağı değiştirmez ----

_TUSLAR = {"oynat": 0xB3, "duraklat": 0xB3, "devam": 0xB3, "sonraki": 0xB0, "onceki": 0xB1, "durdur": 0xB3}
_MEDYA_CEVAP = {0xB3: "Oynat/duraklat.", 0xB0: "Sonraki.", 0xB1: "Önceki.", 0xB2: "Durdurdum."}


def medya(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    komut = _sade(deger or hedef)
    tus = next((v for k, v in _TUSLAR.items() if komut.startswith(k[:4])), None)
    if tus is None:
        return False, "Medyada ne yapacağımı anlayamadım."
    olay = ctypes.windll.user32.keybd_event
    olay(tus, 0, 1, 0)       # KEYEVENTF_EXTENDEDKEY, bas
    olay(tus, 0, 1 | 2, 0)   # bırak
    return True, _MEDYA_CEVAP[tus]


# ---- Not alma: Obsidian kasasındaki bir dosyaya, Obsidian'ı açmadan (odak çalmaz) ----
# Konuşmalar diske yazılmaz; bu, kullanıcının açıkça "not al" dediği tek istisnadır.

def _kasa() -> Path | None:
    if config.OBSIDIAN_KASA:
        return Path(config.OBSIDIAN_KASA)
    try:
        ayar = json.loads((Path(os.environ["APPDATA"]) / "obsidian" / "obsidian.json").read_text(encoding="utf-8"))
        yollar = [Path(v["path"]) for v in ayar.get("vaults", {}).values()]
    except (OSError, ValueError, KeyError):
        return None
    return next((y for y in yollar if y.name == "Developer Brain"), yollar[0] if yollar else None)


def _not_dosyasi() -> Path | None:
    kasa = _kasa()
    return kasa / config.NOT_DOSYASI if kasa and kasa.exists() else None


def not_al(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    metin = " ".join(hedef.split())
    if not metin:
        return False, "Neyi not alayım?"
    dosya = _not_dosyasi()
    if not dosya:
        return False, "Obsidian kasasını bulamadım."
    dosya.parent.mkdir(parents=True, exist_ok=True)
    if not dosya.exists():
        dosya.write_text("# Jarvis notları\n\nSesle alınan notlar (en yeni en altta).\n\n", encoding="utf-8")
    with dosya.open("a", encoding="utf-8") as f:
        f.write(f"- {datetime.now():%Y-%m-%d %H:%M} — {metin}\n")
    return True, "Not aldım."


def not_oku(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    dosya = _not_dosyasi()
    notlar = [s for s in dosya.read_text(encoding="utf-8").splitlines() if s.startswith("- ")] \
        if dosya and dosya.exists() else []
    if not notlar:
        return True, "Hiç notun yok."
    sayi = min(len(notlar), int("".join(c for c in deger if c.isdigit()) or 3), 10)
    son = [n.split(" — ", 1)[-1].rstrip(" .!?") for n in notlar[-sayi:]]
    return True, f"Son {sayi} not: " + ". ".join(son) + "."


def not_sil(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """hedef: silinecek notun içinden kelimeler; deger: "son" (son not) | "hepsi".
    Silinen notlar yok edilmez: kasadaki Obsidian çöp klasörüne (.trash) eklenir, geri alınabilir."""
    dosya = _not_dosyasi()
    if not dosya or not dosya.exists():
        return False, "Silinecek not yok."
    satirlar = dosya.read_text(encoding="utf-8").splitlines()
    notlar = [i for i, s in enumerate(satirlar) if s.startswith("- ")]
    if not notlar:
        return False, "Silinecek not yok."
    secim = _sade(deger)
    if secim.startswith(("hep", "tum", "butun")):
        silinecek = notlar
    elif _sade(hedef) and not secim.startswith("son"):
        puanlar = [(fuzz.partial_ratio(_sade(hedef), _sade(satirlar[i].split(" — ", 1)[-1])), i) for i in notlar]
        en_iyi = max(p for p, _ in puanlar)
        if en_iyi < 75:
            return False, f"'{hedef}' ile ilgili bir not bulamadım."
        silinecek = [max(i for p, i in puanlar if p == en_iyi)]  # aynı puanda en yeni not
    else:
        silinecek = [notlar[-1]]  # "son notu sil" ya da belirtilmemiş: en son not
    cop = (_kasa() or dosya.parent) / ".trash"
    cop.mkdir(exist_ok=True)
    with (cop / "Jarvis silinen notlar.md").open("a", encoding="utf-8") as f:
        f.write(f"\n<!-- {datetime.now():%Y-%m-%d %H:%M} silindi -->\n")
        f.writelines(satirlar[i] + "\n" for i in silinecek)
    kalan = [s for i, s in enumerate(satirlar) if i not in set(silinecek)]
    dosya.write_text("\n".join(kalan) + "\n", encoding="utf-8")
    if len(silinecek) == 1:
        metin = satirlar[silinecek[0]].split(" — ", 1)[-1].rstrip(" .!?")
        return True, f"'{metin}' notunu sildim."
    return True, f"{len(silinecek)} notun hepsini sildim. Gerekirse Obsidian çöp klasöründen geri alabilirsin."


# ---- Zamanlayıcı: sadece bellekte; Jarvis kapanınca silinir ----

_zamanlayicilar: list[dict] = []  # {"etiket", "bitis", "timer"}
_zaman_kilidi = threading.Lock()


def _sure_metni(saniye: float) -> str:
    saniye = int(round(saniye))
    s, kalan = divmod(saniye, 3600)
    d, sn = divmod(kalan, 60)
    parca = [f"{s} saat" if s else "", f"{d} dakika" if d else "", f"{sn} saniye" if sn and not s else ""]
    return " ".join(p for p in parca if p) or "0 saniye"


def zamanlayici(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    """deger: saniye. hedef: neyi hatırlatacağı (boş olabilir)."""
    rakamlar = "".join(c for c in deger if c.isdigit())
    if not rakamlar or not 0 < int(rakamlar) <= 24 * 3600:
        return False, "Kaç dakika sonra haber vereyim?"
    saniye = int(rakamlar)
    etiket = hedef.strip()
    kayit = {"etiket": etiket, "bitis": time.time() + saniye}

    def bitti():
        with _zaman_kilidi:
            if kayit in _zamanlayicilar:
                _zamanlayicilar.remove(kayit)
        gunluk.kaydet("zamanlayici doldu")
        BILDIR(f"Süre doldu: {etiket}." if etiket else "Süre doldu.")

    kayit["timer"] = threading.Timer(saniye, bitti)
    kayit["timer"].daemon = True
    with _zaman_kilidi:
        _zamanlayicilar.append(kayit)
    kayit["timer"].start()
    saat = datetime.now() + timedelta(seconds=saniye)
    return True, f"Tamam, {_sure_metni(saniye)} sonra, saat {saat:%H:%M}'de haber vereceğim."


def zamanlayici_iptal(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    with _zaman_kilidi:
        hedefler = [z for z in _zamanlayicilar
                    if not hedef.strip() or fuzz.WRatio(_sade(hedef), _sade(z["etiket"])) >= 70]
        if not hedefler and len(_zamanlayicilar) == 1:
            hedefler = list(_zamanlayicilar)
        for z in hedefler:
            z["timer"].cancel()
            _zamanlayicilar.remove(z)
    if not hedefler:
        return False, "İptal edilecek bir zamanlayıcı yok."
    return True, f"{len(hedefler)} zamanlayıcıyı iptal ettim." if len(hedefler) > 1 else "Zamanlayıcıyı iptal ettim."


def zamanlayici_durum(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    with _zaman_kilidi:
        liste = sorted(_zamanlayicilar, key=lambda z: z["bitis"])
    if not liste:
        return True, "Kurulu bir zamanlayıcı yok."
    parcalar = [f"{z['etiket'] + ' için ' if z['etiket'] else ''}{_sure_metni(z['bitis'] - time.time())} kaldı"
                for z in liste[:3]]
    metin = ". ".join(parcalar)
    return True, metin[0].upper() + metin[1:] + "."


# ---- Uygulamaların yazma kutusuna yazma (WhatsApp, Claude...). Ayrıntı ve güvenlik: klavye.py ----

_KONSOLLAR = {"windowsterminal", "conhost", "cmd", "powershell", "pwsh", "python", "openconsole"}


def _yazilacak_pencere(hedef: str):
    from . import pencere
    if hedef.strip():
        bulunan = eylemler._pencere_bul(hedef, tepsi=True)  # tepsiye inmiş WhatsApp'a da yazılabilsin
        return bulunan[0] if bulunan else None
    # hedef yoksa: şu an öndeki pencere (Jarvis'in kendi konsolu değilse)
    on = ctypes.windll.user32.GetForegroundWindow()
    return next((p for p in pencere.pencereler() if p.hwnd == on and p.program not in _KONSOLLAR), None)


def _kutu_adi(ad: str) -> str:
    """'Ali sohbetine bir mesaj yazın' -> 'Ali sohbetine' (kullanıcı nereye yazıldığını bilsin)."""
    import re
    m = re.match(r"(.+?) (sohbetine|kişisine|kanalına)", ad or "")
    return f"{m.group(1)} {m.group(2)}" if m else ""


def _one_getirmeden_olmaz(p, neden: str, ne: str) -> tuple[bool, str] | None:
    """Arkadan olmadıysa: tam ekran bir şeydeyken (oyun) pencereyi öne getirme."""
    from . import klavye
    if klavye.tam_ekran_mi() and not klavye.onde_mi(p.hwnd):
        return False, f"{p.program} içine arkadan {ne}: {neden}. Oyundayken pencereyi öne getirmiyorum."
    return None


GOREMEDIM = "Yazdım ama kutunun içini göremiyorum, bir bakar mısın?"


def yaz(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    """deger: yazılacak metin. hedef: uygulama (boşsa öndeki pencere). Göndermez.
    Önce pencere öne gelmeden yazmayı dener (oyun oynarken de çalışsın diye)."""
    from . import klavye, pencere
    metin = deger.strip()
    if not metin:
        return False, "Ne yazayım?"
    p = _yazilacak_pencere(hedef)
    if not p:
        return False, (f"'{hedef}' adında açık bir pencere bulamadım." if hedef.strip()
                       else "Hangi uygulamaya yazayım?")
    tepsideydi = not pencere.user32.IsWindowVisible(p.hwnd)
    try:
        kutu = klavye.arkadan_yaz(p.hwnd, metin)
        nereye = _kutu_adi(kutu)
        gunluk.kaydet("yaz: arkadan")
        # "göndermedim" denmez: kullanıcı isteği (2026-12-16); gönderilince gonder zaten söylüyor
        return True, (f"{nereye} yazdım." if nereye else "Yazdım.")
    except klavye.Gorulmedi:  # düşmüş olabilir: tekrar yazma, dürüstçe söyle
        gunluk.kaydet("yaz: arkadan, dogrulanamadi")
        return True, GOREMEDIM
    except klavye.ArkadanOlmaz as hata:
        if tepsideydi and "seçili bir yazma kutusu yok" in str(hata):
            # WhatsApp penceresi kapatılınca (tepsiye inince) açık sohbet de kapanıyor (2026-12-15)
            return False, (f"{p.program} kapalı olduğu için açık bir sohbet yok. Pencereyi kapatmak yerine "
                           "küçültürsen, ya da 'arka plana al' dersen, açık sohbete yazabilirim.")
        olmaz = _one_getirmeden_olmaz(p, str(hata), "yazamadım")
        if olmaz:
            return olmaz
    if not pencere.user32.IsWindowVisible(p.hwnd):  # tepsideydi: önce pencereyi geri aç
        pencere.user32.ShowWindow(p.hwnd, pencere.SW_SHOW)
    pencere.one_getir(p)
    if not klavye.one_gelmesini_bekle(p.hwnd):
        return False, f"{p.program} penceresini öne getiremedim, yazmadım."
    try:
        dusti = klavye.kutuya_yaz(p.hwnd, metin)
    except RuntimeError as hata:
        return False, f"{p.program} içine yazamadım: {hata}."
    if dusti is False:
        gunluk.kaydet("yaz: one getirerek, kutuda gorunmedi")
        return False, f"{p.program} içine yazmaya çalıştım ama yazı kutuda görünmüyor."
    gunluk.kaydet("yaz: one getirerek" + (", dogrulanamadi" if dusti is None else ""))
    return True, GOREMEDIM if dusti is None else "Yazdım."


def gonder(hedef: str = "", konum: str = "", deger: str = "") -> tuple[bool, str]:
    """Yazma kutusundaki metni gönderir (Enter). Yalnızca kullanıcı açıkça "gönder" derse."""
    from . import klavye, pencere
    p = _yazilacak_pencere(hedef)
    if not p:
        return False, "Hangi uygulamada göndereyim?"
    tepsideydi = not pencere.user32.IsWindowVisible(p.hwnd)
    try:
        klavye.arkadan_enter(p.hwnd)
        return True, "Gönderdim."
    except klavye.ArkadanOlmaz as hata:
        if tepsideydi:  # kapalı pencerede açık sohbet yok; açıp öne getirmenin anlamı yok
            return False, f"Göndermedim: {p.program} kapalı, açık bir sohbet yok."
        olmaz = _one_getirmeden_olmaz(p, str(hata), "gönderemedim")
        if olmaz:
            return olmaz
    except RuntimeError as hata:
        return False, f"Göndermedim: {hata}."
    if not klavye.onde_mi(p.hwnd):
        if not pencere.user32.IsWindowVisible(p.hwnd):
            pencere.user32.ShowWindow(p.hwnd, pencere.SW_SHOW)
        pencere.one_getir(p)
        klavye.one_gelmesini_bekle(p.hwnd)
    try:
        klavye.enter_bas(p.hwnd)
    except RuntimeError as hata:
        return False, f"Göndermedim: {hata}."
    return True, "Gönderdim."


# ---- Claude Code'a iş devretme (kullanıcının Claude Pro kotası, ekstra ücret yok) ----
# Güvenlik: Claude yalnızca ayrı bir çalışma klasöründe dosya yazabilir; komut çalıştıramaz.
# DİKKAT (2026-12-15'te denendi): --allowedTools tek başına diğer araçları KAPATMAZ; kullanıcının
# genel ayarları Bash'e izin verdiği için Claude komut çalıştırabildi. Bu yüzden:
#   --restricted          komut/kod çalıştıran araçlar yok, kullanıcı ayarları ve hook'lar yok sayılır,
#                         dosya araçları çalışma klasörüyle sınırlı
#   --tools               yalnızca listedeki yerleşik araçlar var
#   --strict-mcp-config   MCP sunucuları (bilgisayar kontrolü, tarayıcı...) hiç yüklenmez
#   --disallowedTools     ek güvence

CLAUDE_ARACLARI = "Read,Glob,Grep,Write,Edit,WebSearch,WebFetch"
CLAUDE_SURESI = 15 * 60
CLAUDE_TALIMATI = (
    "Bu görev Jarvis adlı sesli asistandan geliyor; kullanıcı sesle verdi ve bilgisayar başında olmayabilir. "
    "Soru sorma, en makul varsayımla işi bitir. Dosya oluşturman gerekirse çalışma klasörüne yaz. "
    "Komut çalıştıramazsın. Yanıtının EN SON satırı 'ÖZET: ' ile başlasın: sesli okunacak, "
    "1-2 cümlelik, emoji ve markdown içermeyen Türkçe bir özet (oluşturduğun dosyanın adı dahil).")
_claude_isleri: list[threading.Thread] = []


def claude_yolu() -> str | None:
    if config.CLAUDE_YOLU:
        return config.CLAUDE_YOLU
    return shutil.which("claude") or next(
        (str(p) for p in [Path.home() / ".local" / "bin" / "claude.exe"] if p.exists()), None)


def _ozet(cikti: str) -> str:
    satirlar = [s.strip() for s in cikti.strip().splitlines() if s.strip()]
    for s in reversed(satirlar):
        if s.upper().startswith("ÖZET:") or s.upper().startswith("OZET:"):
            return s.split(":", 1)[1].strip()
    son = satirlar[-1] if satirlar else ""
    return son[:250]


def _claude_calistir(gorev: str, klasor: Path) -> None:
    baslangic = time.monotonic()
    try:
        r = subprocess.run(
            [claude_yolu(), "-p", gorev, "--restricted", "--strict-mcp-config",
             "--tools", CLAUDE_ARACLARI, "--allowedTools", CLAUDE_ARACLARI,
             "--disallowedTools", "Bash,PowerShell", "--permission-mode", "acceptEdits",
             "--append-system-prompt", CLAUDE_TALIMATI],
            cwd=klasor, capture_output=True, timeout=CLAUDE_SURESI, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        cikti = r.stdout.decode("utf-8", "replace").strip()
        if r.returncode != 0 or not cikti:
            hata = (r.stderr.decode("utf-8", "replace") or cikti).strip()[:300]
            print(f"\n🤖 Claude hata verdi (kod {r.returncode}): {hata}")
            gunluk.kaydet(f"claude basarisiz kod={r.returncode}" + (" (giris yok)" if "/login" in hata else ""))
            if "not logged in" in hata.lower() or "/login" in hata:
                BILDIR("Claude Code'a giriş yapılmamış. Terminalde bir kez claude yazıp giriş yapman gerekiyor.")
            else:
                BILDIR("Claude görevi yapamadı, ayrıntısı ekranda.")
            return
    except subprocess.TimeoutExpired:
        gunluk.kaydet("claude zaman asimi")
        BILDIR(f"Claude görevi {CLAUDE_SURESI // 60} dakikada bitiremedi, durdurdum.")
        return
    except Exception as hata:
        print(f"\n🤖 Claude çalıştırılamadı: {hata}")
        gunluk.hata("claude", hata)
        BILDIR("Claude'u çalıştıramadım.")
        return
    sure = time.monotonic() - baslangic
    gunluk.kaydet(f"claude bitti {sure / 60:.1f} dk")
    print(f"\n🤖 Claude ({sure / 60:.1f} dk) — klasör: {klasor}\n{cikti}\n")
    BILDIR(f"Claude bitirdi. {_ozet(cikti)}")


def claude_gorev(hedef: str, konum: str = "", deger: str = "") -> tuple[bool, str]:
    gorev = hedef.strip()
    if not gorev:
        return False, "Claude'a ne yaptırayım?"
    if not claude_yolu():
        return False, "Claude Code bu bilgisayarda bulunamadı."
    klasor = Path(config.CLAUDE_KLASORU) if config.CLAUDE_KLASORU else KONUMLAR["belgeler"] / "Jarvis Claude"
    klasor.mkdir(parents=True, exist_ok=True)
    _claude_isleri[:] = [t for t in _claude_isleri if t.is_alive()]
    if len(_claude_isleri) >= 2:
        return False, "Claude'da zaten iki iş çalışıyor, biri bitince tekrar söyle."
    print(f"🤖 Claude'a verildi: {gorev}")
    is_ = threading.Thread(target=_claude_calistir, args=(gorev, klasor), daemon=True)
    is_.start()
    _claude_isleri.append(is_)
    return True, "Claude'a verdim, bitince haber vereceğim."


EYLEMLER = {
    "dosya_ac": dosya_ac,
    "dosya_ara": dosya_ara,
    "medya": medya,
    "not_al": not_al,
    "not_oku": not_oku,
    "not_sil": not_sil,
    "zamanlayici": zamanlayici,
    "zamanlayici_iptal": zamanlayici_iptal,
    "zamanlayici_durum": zamanlayici_durum,
    "claude_gorev": claude_gorev,
    "yaz": yaz,
    "gonder": gonder,
}
# Sonucu (beynin tahmini cevabı değil) ajanın gerçek mesajıyla söylenecek eylemler
BILGI_VEREN = {"dosya_ara", "not_oku", "not_sil", "zamanlayici", "zamanlayici_iptal", "zamanlayici_durum", "claude_gorev",
               "yaz", "gonder"}

eylemler.EYLEMLER.update(EYLEMLER)
eylemler.BILGI_VEREN |= BILGI_VEREN
