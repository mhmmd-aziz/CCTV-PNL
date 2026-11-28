$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\go2rtc.yaml") -and (Test-Path ".\go2rtc.yaml.example")) {
    Write-Host "[INFO] Membuat go2rtc.yaml awal dari go2rtc.yaml.example..."
    Copy-Item ".\go2rtc.yaml.example" ".\go2rtc.yaml"
}

if (-not (Test-Path ".\data\config.json") -and (Test-Path ".\data\config.example.json")) {
    New-Item -ItemType Directory -Force -Path ".\data" | Out-Null
    Write-Host "[INFO] Membuat data\config.json awal dari data\config.example.json..."
    Copy-Item ".\data\config.example.json" ".\data\config.json"
}

if (-not (Test-Path ".\go2rtc.exe")) {
    Write-Host "[INFO] go2rtc.exe belum ada, menjalankan download_go2rtc.ps1..."
    & .\download_go2rtc.ps1
}

if (-not (Test-Path ".\frontend\node_modules")) {
    Write-Host "[INFO] Menginstall dependency frontend React..."
    Push-Location .\frontend
    npm install
    Pop-Location
}

if (-not (Test-Path ".\frontend\dist\index.html")) {
    Write-Host "[INFO] Membangun frontend React..."
    Push-Location .\frontend
    npm run build
    Pop-Location
}

Write-Host "[INFO] Menyalakan AW300 Smart CCTV Dashboard di http://127.0.0.1:8000 ..."
python .\app.py
