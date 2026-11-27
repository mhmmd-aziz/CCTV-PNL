$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\frontend\dist\index.html")) {
    Write-Host "[INFO] Membangun frontend React..."
    Push-Location .\frontend
    npm run build
    Pop-Location
}

Write-Host "[INFO] Menyalakan AW300 Smart CCTV Dashboard..."
python .\app.py
