$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out  = Join-Path $root "Release_Ready"
$mods = Join-Path $out "mods"
New-Item -ItemType Directory -Force $mods | Out-Null

$model = Join-Path $root "face_landmarker.task"
if (!(Test-Path $model)) {
    Write-Host "Downloading MediaPipe face_landmarker.task..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task" -OutFile $model
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vsPath  = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$vcvars  = Join-Path $vsPath "VC\Auxiliary\Build\vcvars64.bat"
$cpp     = Join-Path $root "src\plugin\ezTrack_Plugin.cpp"
$asiOut  = Join-Path $mods "ezTrack_Plugin.asi"
cmd /c "`"$vcvars`" && cl /nologo /LD /O2 /MT /EHsc /std:c++20 `"$cpp`" /Fe:`"$asiOut`" user32.lib gdi32.lib advapi32.lib"
if ($LASTEXITCODE -ne 0) { throw "ASI compile failed" }
Copy-Item (Join-Path $root "src\plugin\ezTrack_Plugin.ini") (Join-Path $mods "ezTrack_Plugin.ini") -Force

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (!(Test-Path $venvPy)) {
    python -m venv (Join-Path $root ".venv")
    & $venvPy -m pip install --upgrade pip
    & $venvPy -m pip install opencv-python mediapipe customtkinter pillow numpy pyinstaller
}
$pyInst = Join-Path $root ".venv\Scripts\pyinstaller.exe"
Push-Location $root
try {
    & $pyInst --noconfirm --clean --onedir --windowed --name ezTrack `
        --collect-all mediapipe --collect-all customtkinter `
        --add-data "$model;." `
        (Join-Path $root "src\eztrack.py")
} finally { Pop-Location }

Copy-Item (Join-Path $root "dist\ezTrack\*") $out -Recurse -Force
Copy-Item (Join-Path $root "scripts\Install_Game_Plugin.bat") $out -Force
Write-Host "Build ready at $out" -ForegroundColor Green