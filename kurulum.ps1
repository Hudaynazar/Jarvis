# Jarvis kurulumu: sanal ortam, paketler, Vosk modeli ve .env dosyası.
# Çalıştırmak için (proje klasöründe):  powershell -ExecutionPolicy Bypass -File .\kurulum.ps1
# Tekrar çalıştırmak güvenlidir: var olanı atlar, eksik olanı tamamlar.

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Yaz($metin) { Write-Host "==> $metin" -ForegroundColor Cyan }

# 1) Python 3.12
Yaz "Python kontrol ediliyor"
$python = @()
$surum = ""
try { $surum = (& py -3.12 --version) 2>$null; if ($LASTEXITCODE -eq 0) { $python = @("py", "-3.12") } } catch {}
if ($python.Count -eq 0) {
    try {
        $surum = (& python --version) 2>$null
        if ($surum -match "Python 3\.(1[2-9])") { $python = @("python") }
    } catch {}
}
if ($python.Count -eq 0) {
    Write-Host "Python 3.12 veya üstü bulunamadı. https://www.python.org/downloads/ adresinden kur ve tekrar çalıştır." -ForegroundColor Red
    exit 1
}
$pyEk = @($python | Select-Object -Skip 1)
Write-Host "    $surum"

# 2) Sanal ortam
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Yaz "Sanal ortam (.venv) oluşturuluyor"
    & $python[0] @pyEk -m venv .venv
}
$vpy = ".venv\Scripts\python.exe"

# 3) Paketler
Yaz "Paketler kuruluyor (requirements.txt)"
& $vpy -m pip install --quiet --upgrade pip
& $vpy -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Paket kurulumu başarısız." -ForegroundColor Red; exit 1 }

# 4) Vosk modeli ("Jarvis" uyandırma kelimesi için, ~40 MB)
if (-not (Test-Path "vosk-model\am")) {
    Yaz "Vosk modeli indiriliyor (alphacephei.com, ~40 MB)"
    $zip = Join-Path $env:TEMP "vosk-model-small-en-us-0.15.zip"
    Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip" -OutFile $zip -UseBasicParsing
    $gecici = Join-Path $env:TEMP "jarvis-vosk"
    if (Test-Path $gecici) { Remove-Item $gecici -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $gecici
    Move-Item (Join-Path $gecici "vosk-model-small-en-us-0.15") "vosk-model"
    Remove-Item $zip, $gecici -Recurse -Force
} else {
    Yaz "Vosk modeli zaten var"
}

# 4b) Vosk Türkçe modeli (sık komutları internetsiz anlamak için, ~37 MB)
if (-not (Test-Path "vosk-model-tr\final.mdl")) {
    Yaz "Vosk Türkçe modeli indiriliyor (alphacephei.com, ~37 MB)"
    $zip = Join-Path $env:TEMP "vosk-model-small-tr-0.3.zip"
    Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/vosk-model-small-tr-0.3.zip" -OutFile $zip -UseBasicParsing
    $gecici = Join-Path $env:TEMP "jarvis-vosk-tr"
    if (Test-Path $gecici) { Remove-Item $gecici -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $gecici
    Move-Item (Join-Path $gecici "vosk-model-small-tr-0.3") "vosk-model-tr"
    Remove-Item $zip, $gecici -Recurse -Force
} else {
    Yaz "Vosk Türkçe modeli zaten var"
}

# 5) .env
if (-not (Test-Path ".env")) {
    Yaz ".env oluşturuluyor (.env.example'dan)"
    Copy-Item ".env.example" ".env"
}
$anahtar = (Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=(.+)$" -ErrorAction SilentlyContinue)
if (-not $anahtar) {
    Write-Host ""
    Write-Host "Son adım: https://aistudio.google.com/apikey adresinden ücretsiz anahtar al," -ForegroundColor Yellow
    Write-Host ".env dosyasındaki GEMINI_API_KEY= satırına yapıştır." -ForegroundColor Yellow
}

# 6) Kısa kontrol
Yaz "Modüller kontrol ediliyor"
& $vpy -c "import vosk, onnxruntime, sounddevice, edge_tts, miniaudio, google.genai, pycaw, psutil; print('    tamam')"
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host ""
Write-Host "Kurulum bitti. Önce yazarak dene:  .venv\Scripts\python main.py --yazi" -ForegroundColor Green
Write-Host "Sesli mod:                         .venv\Scripts\python main.py" -ForegroundColor Green
