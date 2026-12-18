$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$PyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    throw "PyInstaller not found in .venv. Run: .\.venv\Scripts\pip.exe install pyinstaller"
}

$DesktopDir = Join-Path $Root "desktop"
if (-not (Test-Path (Join-Path $DesktopDir "node_modules"))) {
    Write-Host "Installing desktop dependencies..." -ForegroundColor Cyan
    Push-Location $DesktopDir
    npm install
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "npm install failed" }
    Pop-Location
}

Write-Host "[1/4] Building React UI bundle..." -ForegroundColor Cyan
Push-Location $DesktopDir
npm run build:renderer
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Vite build failed" }
Pop-Location

Write-Host "[2/4] Building Python engine sidecar (bungee-engine.exe)..." -ForegroundColor Cyan
& $PyInstaller `
    --noconfirm `
    --clean `
    --console `
    --name bungee-engine `
    --icon "assets\bungee-logo.ico" `
    --collect-all faster_whisper `
    --collect-all ctranslate2 `
    --collect-all onnxruntime `
    --hidden-import pynput.keyboard._win32 `
    --hidden-import pynput.mouse._win32 `
    "scripts\bungee_bridge_entry.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

Write-Host "[3/4] Packaging standalone Electron app (dist\Bungee\Bungee.exe)..." -ForegroundColor Cyan
Push-Location $DesktopDir
node scripts\package.mjs
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Electron packaging failed" }
Pop-Location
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
    Write-Host "[4/4] Building Windows Installer (Bungee-Setup-0.3.0.exe) with Inno Setup..." -ForegroundColor Cyan
    & $Iscc "installer\bungee.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }
    Write-Host "Built installer: $Root\dist\Bungee-Setup-0.3.0.exe" -ForegroundColor Green
} else {
    Write-Host "Inno Setup (ISCC.exe) not installed — skipping Setup installer. Portable folder is ready at dist\Bungee\Bungee.exe." -ForegroundColor Yellow
}
