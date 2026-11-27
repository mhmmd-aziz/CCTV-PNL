$ErrorActionPreference = "Stop"

$destDir = $PSScriptRoot
$zipPath = Join-Path $destDir "go2rtc_win64.zip"
$releaseUrl = "https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_win64.zip"

Write-Host "Mengunduh go2rtc terbaru dari $releaseUrl ..."
Invoke-WebRequest -Uri $releaseUrl -OutFile $zipPath

Write-Host "Mengekstrak ke $destDir ..."
Expand-Archive -Path $zipPath -DestinationPath $destDir -Force
Remove-Item $zipPath -Force

Write-Host "Selesai! Jalankan .\go2rtc.exe lalu buka http://127.0.0.1:1984"
