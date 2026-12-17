"""Developer Brain (Obsidian) notlarını okuma/yazma aracı — Claude Code ve Codex için.

Neden ayrı bir araç: Obsidian CLI'nin tuzakları var (2026-12-15'te yaşandı):
- Git Bash'teki `obsidian` komutu argümanları iletmiyor ve takılıyor; doğrusu `Obsidian.com`.
- Obsidian uygulaması kapalıysa CLI çalışmaz -> bu araç uygulamayı başlatıp bekler.
- `content=` içinde satır sonu `\\n` olarak yazılır; ~7 KB üstü içerik `create` ile sessizce
  yazılmıyor -> bu araç ilk bölümle oluşturup kalan bölümleri `append` ile ekler.
- Her yazmadan sonra not geri okunur ve başlıklar karşılaştırılır.

Kullanım (proje kökünde):
  .venv\\Scripts\\python araclar\\obsidian_not.py oku    "Projects/Jarvis.md"
  .venv\\Scripts\\python araclar\\obsidian_not.py yaz    "Decisions/Jarvis - X.md" not.md
  .venv\\Scripts\\python araclar\\obsidian_not.py bolum  "Projects/Jarvis.md" "## Durum" yeni_bolum.md
  .venv\\Scripts\\python araclar\\obsidian_not.py ekle   "Solutions/Jarvis - Y.md" ek.md
  .venv\\Scripts\\python araclar\\obsidian_not.py listele Jarvis
`bolum`: notun o başlıklı bölümünü (bir sonraki aynı/üst seviye başlığa kadar) dosyadaki
metinle değiştirir; başlık yoksa sona ekler. Dosya `-` ise metin stdin'den okunur.
Sır (API anahtarı, şifre) yazma: araç bilinen anahtar biçimlerini reddeder.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

OBSIDIAN_COM = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Obsidian" / "Obsidian.com"
OBSIDIAN_EXE = OBSIDIAN_COM.with_name("Obsidian.exe")
VAULT = "Developer Brain"
PARCA_SINIRI = 3000  # karakter; üstündeki içerik bölümlere ayrılarak yazılır
SIR_DESENI = re.compile(r"AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|"
                        r"GEMINI_API_KEY=[A-Za-z0-9]")


def _calistir(*args: str) -> str:
    for deneme in range(2):
        r = subprocess.run([str(OBSIDIAN_COM), f"vault={VAULT}", *args], capture_output=True, timeout=60)
        cikti = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        if "unable to find Obsidian" in cikti and deneme == 0:
            print("(Obsidian kapalı, başlatılıyor...)", file=sys.stderr)
            subprocess.Popen([str(OBSIDIAN_EXE)], creationflags=subprocess.DETACHED_PROCESS)
            time.sleep(8)
            continue
        if r.returncode != 0 or cikti.startswith("Error"):
            raise RuntimeError(f"Obsidian CLI hatası ({' '.join(args[:2])}): {cikti[:300]}")
        return cikti
    raise RuntimeError("Obsidian başlatılamadı")


def _kacis(metin: str) -> str:
    if "\\" in metin:
        raise ValueError("Ters bölü CLI'da kaçış karakteri sayılıyor; yollarda / kullan.")
    if SIR_DESENI.search(metin):
        raise ValueError("Metinde API anahtarı/şifre gibi bir şey var; vault'a sır yazılmaz.")
    return metin.replace("\t", "  ").replace("\n", "\\n")


def oku(yol: str) -> str:
    return _calistir("read", f"path={yol}").replace("\r\n", "\n")  # CRLF ikilenmesin


def var_mi(yol: str) -> bool:
    try:
        oku(yol)
        return True
    except RuntimeError:
        return False


def _basliklar(metin: str) -> list[str]:
    return re.findall(r"^#{1,6} .*", metin, re.M)


def _parcala(metin: str) -> list[str]:
    parcalar: list[str] = []
    for bolum in re.split(r"\n(?=## )", metin):
        # Tek bölüm sınırdan uzunsa satır sınırlarından da bölünür: ~4 KB üstü tek parça sessizce
        # yazılmıyordu (2026-12-17, 4,1 KB'lık "Durum" bölümü)
        for satirlar in _satirdan_bol(bolum):
            if parcalar and len(parcalar[-1]) + len(satirlar) < PARCA_SINIRI:
                parcalar[-1] += "\n" + satirlar
            else:
                parcalar.append(satirlar)
    return parcalar


def _satirdan_bol(bolum: str) -> list[str]:
    if len(bolum) < PARCA_SINIRI:
        return [bolum]
    out: list[str] = []
    for satir in bolum.split("\n"):
        if out and len(out[-1]) + len(satir) + 1 < PARCA_SINIRI:
            out[-1] += "\n" + satir
        else:
            out.append(satir)
    return out


def _ham_yaz(yol: str, metin: str) -> None:
    parcalar = _parcala(metin)
    _calistir("create", f"path={yol}", "content=" + _kacis(parcalar[0].rstrip("\n")) + "\\n", "overwrite")
    for p in parcalar[1:]:
        # append kendi satır sonunu ekliyor: başa \n koyunca iki boş satır oluyordu
        _calistir("append", f"path={yol}", "content=" + _kacis(p.rstrip("\n")) + "\\n")


def _dogrula(yol: str, metin: str) -> str:
    okunan = oku(yol)
    eksik = [b for b in _basliklar(metin) if b not in okunan]
    if eksik:
        raise RuntimeError(f"{yol}: yazıldıktan sonra eksik başlıklar var: {eksik}")
    return okunan


def yaz(yol: str, metin: str) -> None:
    """Notu baştan yazar (varsa üzerine). Uzun metni bölümlere ayırıp ekleyerek yazar ve doğrular.
    Yarıda hata olursa notun eski hali geri yazılır."""
    metin = metin.strip() + "\n"
    _kacis(metin)  # yazmaya başlamadan sır/ters bölü kontrolü
    eski = oku(yol) if var_mi(yol) else None
    try:
        _ham_yaz(yol, metin)
        okunan = _dogrula(yol, metin)
    except Exception:
        if eski is not None:
            print(f"(yazma başarısız, {yol} eski haline döndürülüyor)", file=sys.stderr)
            _ham_yaz(yol, eski)
        raise
    print(f"yazıldı ve doğrulandı: {yol} ({len(okunan.splitlines())} satır)")


def bolum_degistir(yol: str, baslik: str, yeni: str) -> None:
    """'## Başlık' bölümünü (sonraki aynı ya da üst seviye başlığa kadar) yenisiyle değiştirir."""
    metin = oku(yol)
    seviye = len(baslik) - len(baslik.lstrip("#"))
    yeni = yeni.strip()
    if not yeni.startswith("#"):
        yeni = baslik + "\n" + yeni
    desen = re.compile(rf"^{re.escape(baslik)}\s*$.*?(?=^#{{1,{seviye}}} |\Z)", re.M | re.S)
    if desen.search(metin):
        metin = desen.sub(lambda _: yeni + "\n\n", metin, count=1)
    else:
        metin = metin.rstrip() + "\n\n" + yeni + "\n"
    yaz(yol, metin)


def ekle(yol: str, ek: str) -> None:
    """Notun sonuna ekler; notun var olan kısmına hiç dokunmaz."""
    ek = ek.strip()
    _kacis(ek)
    for i, p in enumerate(_parcala(ek)):
        _calistir("append", f"path={yol}", "content=" + _kacis(p.rstrip("\n")) + "\\n")
    _dogrula(yol, ek)
    print(f"eklendi ve doğrulandı: {yol}")


def listele(sorgu: str = "") -> str:
    return "\n".join(s for s in _calistir("files").splitlines() if sorgu.lower() in s.lower())


def _metin(arg: str) -> str:
    metin = sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")
    return metin.replace("\r\n", "\n").replace("\r", "\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    komut, *arglar = sys.argv[1:] or ["yardim"]
    try:
        if komut == "oku":
            print(oku(arglar[0]))
        elif komut == "yaz":
            yaz(arglar[0], _metin(arglar[1]))
        elif komut == "bolum":
            bolum_degistir(arglar[0], arglar[1], _metin(arglar[2]))
        elif komut == "ekle":
            ekle(arglar[0], _metin(arglar[1]))
        elif komut == "listele":
            print(listele(arglar[0] if arglar else ""))
        else:
            print(__doc__)
    except (RuntimeError, ValueError, IndexError) as hata:
        print(f"HATA: {hata}", file=sys.stderr)
        sys.exit(1)
