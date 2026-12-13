@echo off
setlocal
title ezTrack v1.1 Beta - Build ^& Reflex 2 Installer

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "MODS_SRC=%SCRIPT_DIR%\mods"
set "R2_SRC=%SCRIPT_DIR%\reflex2"

cls
echo ============================================================
echo    ezTrack v1.1 Beta - Mod ^& Reflex 2 Installer
echo ============================================================
echo.
echo Installs:
echo   - All ASI plugins + INI configs from .\mods\
echo   - Reflex 2-style FrameWarp (XPAR) ^& NVIDIA Latewarp (nvngx_latewarp.dll)
echo   - ReShade 6.8 + FrameWarp 2.5 + HUD + ReShade.ini (OFF by default)
echo   - Tuned settings.ini (Reflex ON, VSync off, 30 FPS cap unlocked)
echo.
powershell -NoProfile -Command "Write-Host 'Choose installation mode:' -ForegroundColor Green; Write-Host '  [1] Automatically search for Vodka / Larp and install' -ForegroundColor Green; Write-Host '  [2] Manually select Vodka / Larp build folder location' -ForegroundColor Green; Write-Host ''; Write-Host 'Enter 1 or 2: ' -ForegroundColor Green -NoNewline"
set "MODE="
set /p "MODE="

if "%MODE%"=="1" goto AUTO_SEARCH
if "%MODE%"=="2" goto MANUAL_PICK
echo Invalid option.
pause
exit /b 1

:AUTO_SEARCH
echo.
echo Searching local drives for Vodka / Larp build folder...
set "FOUND_LIST=%TEMP%\eztrack_found_dirs.txt"
if exist "%FOUND_LIST%" del /q "%FOUND_LIST%" >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command "$exes=@('vodka.exe','vodka-launcher.exe','larp.exe','larp-launcher.exe'); $found=[System.Collections.Generic.List[string]]::new(); $drives=[System.IO.DriveInfo]::GetDrives()|Where-Object{$_.DriveType -eq 'Fixed' -and $_.IsReady}; $common=@('vodka-win64','vodka','larp-win64','larp','Games\vodka-win64','Games\vodka','Games\larp-win64','Games\larp'); foreach($d in $drives){foreach($c in $common){$p=Join-Path $d.RootDirectory.FullName $c; if(Test-Path $p){foreach($e in $exes){if((Test-Path (Join-Path $p $e)) -and -not $found.Contains($p)){$found.Add($p)}}}}}; if($found.Count -eq 0){$extra=@(($env:USERPROFILE+'\Desktop'),($env:USERPROFILE+'\Downloads'),$env:LOCALAPPDATA)+($drives|ForEach-Object{$_.RootDirectory.FullName}); foreach($r in $extra){if(Test-Path $r){Get-ChildItem -Path $r -Include $exes -Recurse -Depth 3 -File -ErrorAction SilentlyContinue|Where-Object{$_.DirectoryName -notmatch 'backup|Recycle|Windows'}|ForEach-Object{if(-not $found.Contains($_.DirectoryName)){$found.Add($_.DirectoryName)}}}}}; $found|Set-Content -Path $env:TEMP\eztrack_found_dirs.txt -Encoding ASCII"

set "COUNT=0"
if not exist "%FOUND_LIST%" goto NO_FOUND
for /f "usebackq delims=" %%A in ("%FOUND_LIST%") do (
    set /a COUNT+=1
    call set "CAND_%%COUNT%%=%%A"
)

:NO_FOUND
if %COUNT% EQU 0 (
    echo No Vodka or Larp build folder was found automatically.
    echo Switching to manual folder selection...
    timeout /t 2 >nul
    goto MANUAL_PICK
)

if %COUNT% EQU 1 (
    set "BUILD_DIR=%CAND_1%"
    goto CONFIRM_SINGLE
)

echo Multiple build folders found:
for /l %%I in (1,1,%COUNT%) do call echo   [%%I] %%CAND_%%I%%
echo   [0] Manually browse instead
set "PICK_IDX="
set /p "PICK_IDX=Select number: "
if "%PICK_IDX%"=="0" goto MANUAL_PICK
call set "BUILD_DIR=%%CAND_%PICK_IDX%%%"
if "%BUILD_DIR%"=="" goto MANUAL_PICK
goto DO_INSTALL

:CONFIRM_SINGLE
echo Found build folder: "%BUILD_DIR%"
set "CONFIRM=Y"
set /p "CONFIRM=Install to this build folder? [Y/N] (default Y): "
if /i "%CONFIRM%"=="N" goto MANUAL_PICK
goto DO_INSTALL

:MANUAL_PICK
echo.
echo Opening build folder picker...
set "PICK_FILE=%TEMP%\eztrack_picked_dir.txt"
if exist "%PICK_FILE%" del /q "%PICK_FILE%" >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName System.Windows.Forms; $owner=New-Object System.Windows.Forms.Form -Property @{TopMost=$true}; $dlg=New-Object System.Windows.Forms.FolderBrowserDialog; $dlg.RootFolder='MyComputer'; $dlg.Description='Select your Vodka / Larp build folder (containing vodka.exe or larp.exe)'; $dlg.ShowNewFolderButton=$false; if($dlg.ShowDialog($owner) -eq 'OK'){$dlg.SelectedPath|Set-Content -Path $env:TEMP\eztrack_picked_dir.txt -Encoding ASCII}; $owner.Dispose()"

set "BUILD_DIR="
if not exist "%PICK_FILE%" goto MANUAL_TYPE
set /p BUILD_DIR=<"%PICK_FILE%"
del /q "%PICK_FILE%" >nul 2>&1

:MANUAL_TYPE
if not "%BUILD_DIR%"=="" goto DO_INSTALL
set /p "BUILD_DIR=Paste your Vodka / Larp build folder path (or press Enter to cancel): "
if "%BUILD_DIR%"=="" (
    echo Cancelled.
    pause
    exit /b 1
)

:DO_INSTALL
if "%BUILD_DIR:~-1%"=="\" set "BUILD_DIR=%BUILD_DIR:~0,-1%"
if not exist "%BUILD_DIR%" (
    echo ERROR: Build folder does not exist: "%BUILD_DIR%"
    pause
    exit /b 1
)

set "IS_BUILD=0"
if exist "%BUILD_DIR%\vodka.exe" set "IS_BUILD=1"
if exist "%BUILD_DIR%\vodka-launcher.exe" set "IS_BUILD=1"
if exist "%BUILD_DIR%\larp.exe" set "IS_BUILD=1"
if exist "%BUILD_DIR%\larp-launcher.exe" set "IS_BUILD=1"
if "%IS_BUILD%"=="1" goto CHECK_PROCS

echo WARNING: vodka.exe / larp.exe was not found in "%BUILD_DIR%".
echo Make sure you picked the BUILD folder, not the raw GTA VI assets folder.
set "FORCE_OK=N"
set /p "FORCE_OK=Install here anyway? [Y/N]: "
if /i not "%FORCE_OK%"=="Y" exit /b 1

:CHECK_PROCS
tasklist /FI "IMAGENAME eq vodka.exe" /NH | find /I "vodka.exe" >nul && goto ERR_VODKA
tasklist /FI "IMAGENAME eq larp.exe" /NH | find /I "larp.exe" >nul && goto ERR_LARP
tasklist /FI "IMAGENAME eq FrameWarpPresenter.exe" /NH | find /I "FrameWarpPresenter.exe" >nul && goto ERR_FW
goto START_COPY

:ERR_VODKA
echo ERROR: vodka.exe is running. Close it first!
pause
exit /b 1

:ERR_LARP
echo ERROR: larp.exe is running. Close it first!
pause
exit /b 1

:ERR_FW
echo ERROR: FrameWarpPresenter.exe is running. Close it first!
pause
exit /b 1

:START_COPY
echo.
echo Installing into build folder: "%BUILD_DIR%"

for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "TSTAMP=%%T"
set "BAK_DIR=%BUILD_DIR%\_ezTrack_backup_%TSTAMP%"
set "HAS_OLD=0"
for %%F in (dxgi.dll ReShade.ini FrameWarp.addon64 FrameWarp.addon64.disabled nvngx_latewarp.dll) do (
    if exist "%BUILD_DIR%\%%F" set "HAS_OLD=1"
)
if "%HAS_OLD%"=="1" (
    mkdir "%BAK_DIR%" >nul 2>&1
    for %%F in (dxgi.dll ReShade.ini FrameWarp.addon64 FrameWarp.addon64.disabled nvngx_latewarp.dll) do (
        if exist "%BUILD_DIR%\%%F" copy /y "%BUILD_DIR%\%%F" "%BAK_DIR%\" >nul
    )
)

:: 1. Install all ASI + INI plugins
if not exist "%BUILD_DIR%\mods" mkdir "%BUILD_DIR%\mods"

if not exist "%MODS_SRC%\*.asi" goto NO_ASI
copy /y "%MODS_SRC%\*.asi" "%BUILD_DIR%\mods\" >nul
echo   [OK] Installed ASI plugins to "%BUILD_DIR%\mods\"
goto AFTER_ASI
:NO_ASI
echo   [WARN] No .asi files found in "%MODS_SRC%"
:AFTER_ASI

if not exist "%MODS_SRC%\*.ini" goto AFTER_INI
copy /y "%MODS_SRC%\*.ini" "%BUILD_DIR%\mods\" >nul
echo   [OK] Installed INI configs to "%BUILD_DIR%\mods\"
:AFTER_INI

:: 2. Install FrameWarp / Reflex 2 (ReShade + FrameWarp + Presenter HUD + nvngx_latewarp.dll + ReShade.ini)
if not exist "%R2_SRC%\dxgi.dll" goto AFTER_DXGI
copy /y "%R2_SRC%\dxgi.dll" "%BUILD_DIR%\dxgi.dll" >nul
echo   [OK] Installed ReShade dxgi.dll
:AFTER_DXGI

if not exist "%R2_SRC%\FrameWarp.addon64" goto AFTER_ADDON
if exist "%BUILD_DIR%\FrameWarp.addon64" del /q "%BUILD_DIR%\FrameWarp.addon64" >nul 2>&1
copy /y "%R2_SRC%\FrameWarp.addon64" "%BUILD_DIR%\FrameWarp.addon64.disabled" >nul
echo   [OK] Installed FrameWarp OFF by default - enable inside ezTrack.exe
:AFTER_ADDON

if not exist "%R2_SRC%\FrameWarp" goto AFTER_FWDIR
xcopy /E /I /Y /Q "%R2_SRC%\FrameWarp" "%BUILD_DIR%\FrameWarp" >nul
echo   [OK] Installed FrameWarp presenter ^& HUD overlay
:AFTER_FWDIR

if not exist "%R2_SRC%\nvngx_latewarp.dll" goto AFTER_LATEWARP
copy /y "%R2_SRC%\nvngx_latewarp.dll" "%BUILD_DIR%\nvngx_latewarp.dll" >nul
if exist "%BUILD_DIR%\FrameWarp" copy /y "%R2_SRC%\nvngx_latewarp.dll" "%BUILD_DIR%\FrameWarp\nvngx_latewarp.dll" >nul
echo   [OK] Installed NVIDIA nvngx_latewarp.dll
:AFTER_LATEWARP

if not exist "%R2_SRC%\ReShade.ini" goto AFTER_RESHADE_INI
copy /y "%R2_SRC%\ReShade.ini" "%BUILD_DIR%\ReShade.ini" >nul
powershell -NoProfile -Command "$p=$env:BUILD_DIR+'\ReShade.ini'; $c=(Get-Content $p -Raw) -replace '(?m)^IntermediateCachePath=.*$', ('IntermediateCachePath='+$env:TEMP+'\ReShade'); [IO.File]::WriteAllText($p,$c,[Text.UTF8Encoding]::new($false))"
echo   [OK] Installed ReShade.ini
:AFTER_RESHADE_INI

if not exist "%R2_SRC%\ReShadePreset.ini" goto AFTER_PRESET
if not exist "%BUILD_DIR%\ReShadePreset.ini" copy /y "%R2_SRC%\ReShadePreset.ini" "%BUILD_DIR%\ReShadePreset.ini" >nul
:AFTER_PRESET

:: 3. Install settings.ini into Vodka / Larp AppData folder
if not exist "%R2_SRC%\settings.ini" goto AFTER_SETTINGS
set "INSTALLED_CFG=0"
set "NEED_LARP=0"
set "NEED_VODKA=0"
if exist "%BUILD_DIR%\larp.exe" set "NEED_LARP=1"
if exist "%BUILD_DIR%\larp-launcher.exe" set "NEED_LARP=1"
if exist "%APPDATA%\app.skuza.larp" set "NEED_LARP=1"
if exist "%BUILD_DIR%\vodka.exe" set "NEED_VODKA=1"
if exist "%BUILD_DIR%\vodka-launcher.exe" set "NEED_VODKA=1"
if exist "%APPDATA%\app.skuza.vodka" set "NEED_VODKA=1"

if "%NEED_LARP%"=="1" (
    call :INSTALL_SETTINGS "%APPDATA%\app.skuza.larp\data\7952987A"
    set "INSTALLED_CFG=1"
)
if "%NEED_VODKA%"=="1" (
    call :INSTALL_SETTINGS "%APPDATA%\app.skuza.vodka\data\7952987A"
    set "INSTALLED_CFG=1"
)
if "%INSTALLED_CFG%"=="0" (
    call :INSTALL_SETTINGS "%APPDATA%\app.skuza.vodka\data\7952987A"
)
:AFTER_SETTINGS

:: 4. Link ezTrack.exe toggles directly to chosen build folder
powershell -NoProfile -Command "[IO.File]::WriteAllText(($env:SCRIPT_DIR+'\reflex2_config.json'), (@{game_dir=$env:BUILD_DIR}|ConvertTo-Json), [Text.UTF8Encoding]::new($false))"
echo   [OK] Linked ezTrack.exe to "%BUILD_DIR%"

if exist "%FOUND_LIST%" del /q "%FOUND_LIST%" >nul 2>&1

echo.
echo ============================================================
echo    INSTALLATION COMPLETE!
echo ============================================================
if "%HAS_OLD%"=="1" echo Backups saved in: "%BAK_DIR%"
echo You can now launch ezTrack.exe and your Vodka / Larp launcher.
echo.
pause
exit /b 0

:INSTALL_SETTINGS
set "CFG_DIR=%~1"
if not exist "%CFG_DIR%" mkdir "%CFG_DIR%"
if exist "%CFG_DIR%\settings.ini" copy /y "%CFG_DIR%\settings.ini" "%CFG_DIR%\settings.ini.bak_%TSTAMP%" >nul
copy /y "%R2_SRC%\settings.ini" "%CFG_DIR%\settings.ini" >nul
echo   [OK] Installed settings.ini -^> "%CFG_DIR%\settings.ini"
goto :eof