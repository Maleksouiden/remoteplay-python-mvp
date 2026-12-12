$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pyinstaller = Join-Path $PSScriptRoot ".venv\Scripts\pyinstaller.exe"

& $python -m pip install -r requirements.txt | Out-Host

if (Test-Path ".\build") { Remove-Item ".\build" -Recurse -Force }
if (Test-Path ".\dist\RemotePlay") { Remove-Item ".\dist\RemotePlay" -Recurse -Force }

& $pyinstaller --noconfirm --clean --windowed --name RemotePlay `
    --hidden-import PySide6.QtCore `
    --hidden-import PySide6.QtGui `
    --hidden-import PySide6.QtWidgets `
    --collect-all aiortc `
    --collect-all av `
    --collect-all aiohttp `
    --hidden-import signaling_server `
    --hidden-import remoteplay.session `
    --hidden-import ui.main_window `
    app.py

$ffmpeg = $null
foreach ($candidate in @(
    $env:REMOTEPLAY_FFMPEG,
    "C:\Users\CC\ffmpeg\bin\ffmpeg.exe",
    (Get-Command ffmpeg -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
)) {
    if ($candidate -and (Test-Path $candidate)) {
        $ffmpeg = $candidate
        break
    }
}
if ($ffmpeg) {
    Copy-Item $ffmpeg ".\dist\RemotePlay\ffmpeg.exe" -Force
    Write-Host "Bundled ffmpeg from $ffmpeg"
} else {
    Write-Host "ffmpeg.exe was not found; NVENC will require FFmpeg on PATH."
}

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $iscc) {
    winget install --id JRSoftware.InnoSetup --scope user --accept-package-agreements --accept-source-agreements
    $iscc = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}

if (-not $iscc) {
    throw "Inno Setup compiler was not found."
}

& $iscc ".\installer\RemotePlay.iss"
Write-Host "Installer: $PSScriptRoot\dist\RemotePlay-Setup.exe"
