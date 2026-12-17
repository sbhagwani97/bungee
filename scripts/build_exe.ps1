$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$PyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    throw "PyInstaller not found in .venv. Run: .\.venv\Scripts\pip.exe install pyinstaller"
}

Write-Host "Building Bungee.exe (onedir bundle for instant startup)..." -ForegroundColor Cyan
& $PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name Bungee `
    --icon "assets\bungee-logo.ico" `
    --add-data "assets\bungee-logo.png;assets" `
    --add-data "assets\bungee-logo.ico;assets" `
    --add-data "src\bungee\ui_assets;bungee\ui_assets" `
    --collect-all faster_whisper `
    --collect-all ctranslate2 `
    --collect-all onnxruntime `
    --collect-all webview `
    --collect-all pythonnet `
    --collect-all clr_loader `
    --hidden-import pynput.keyboard._win32 `
    --hidden-import pynput.mouse._win32 `
    "scripts\bungee_entry.py"

Write-Host "Built: $Root\dist\Bungee\Bungee.exe" -ForegroundColor Green

$Iscc = (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $Iscc) {
    $Iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if ($Iscc) {
    Write-Host "Building Bungee-Setup.exe with Inno Setup..." -ForegroundColor Cyan
    & $Iscc "installer\bungee.iss"
    Write-Host "Built installer: $Root\dist\Bungee-Setup-0.1.3.exe" -ForegroundColor Green
} else {
    Write-Host "Inno Setup (ISCC.exe) not installed — skipping Setup installer. Portable folder is ready at dist\Bungee\Bungee.exe." -ForegroundColor Yellow
}
