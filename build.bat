@echo off
rem =========================================================================
rem  HH Auto Agent - build script
rem
rem  1) reuses (or creates) the .venv virtual environment
rem  2) installs dev dependencies
rem  3) builds the portable executable with PyInstaller  -> dist\HHAutoAgent.exe
rem  4) builds the Windows installer with Inno Setup      -> release\*-Setup.exe
rem
rem  Requires Python 3.11+ and, for the installer step, Inno Setup
rem  (https://jrsoftware.org/isdl.php). The installer step is skipped with a
rem  notice when Inno Setup is not installed.
rem =========================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

echo === HH Auto Agent: build ===

rem --- pick a suitable Python interpreter ----------------------------------
set "PY="
where py >nul 2>&1
if !errorlevel!==0 (
    py -3.12 --version >nul 2>&1
    if !errorlevel!==0 set "PY=py -3.12"
)
if not defined PY (
    where py >nul 2>&1
    if !errorlevel!==0 (
        py -3 --version >nul 2>&1
        if !errorlevel!==0 set "PY=py -3"
    )
)
if not defined PY (
    where python >nul 2>&1
    if !errorlevel!==0 set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3.11+ was not found on PATH.
    echo         Install it from https://www.python.org/downloads/ and retry.
    goto :error
)
echo Using interpreter: %PY%

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment...
    %PY% -m venv .venv || goto :error
) else (
    echo [1/4] Reusing existing virtual environment .venv
)

echo [2/4] Activating virtual environment...
call ".venv\Scripts\activate.bat" || goto :error

echo [3/4] Installing dependencies...
python -m pip install --upgrade pip || goto :error
pip install -r requirements-dev.txt || goto :error

set "ICON_ARG="
if exist "assets\app.ico" (
    set "ICON_ARG=--icon assets\app.ico"
) else (
    echo      assets\app.ico not found - generating it now
    python tools\make_icon.py || goto :error
    set "ICON_ARG=--icon assets\app.ico"
)

echo [4/4] Building executable with PyInstaller...
if exist "build" rmdir /s /q "build"
pyinstaller --noconfirm --clean --onefile --windowed ^
    --name HHAutoAgent ^
    %ICON_ARG% ^
    --add-data "assets;assets" ^
    --hidden-import keyring.backends.Windows ^
    --exclude-module playwright ^
    --exclude-module greenlet ^
    hh_auto_agent.py || goto :error

echo.
echo === Building Windows installer (Inno Setup) ===
rem NOTE: paths with parentheses are assigned to plain variables first so the
rem       "for" block below is not broken by the ")" inside %ProgramFiles(x86)%.
set "PF=%ProgramFiles%"
set "PF86=%ProgramFiles(x86)%"
set "LAD=%LocalAppData%"
set "ISCC="
for %%D in (
    "%PF%\Inno Setup 7\ISCC.exe"
    "%PF86%\Inno Setup 7\ISCC.exe"
    "%LAD%\Programs\Inno Setup 7\ISCC.exe"
    "%PF%\Inno Setup 6\ISCC.exe"
    "%PF86%\Inno Setup 6\ISCC.exe"
    "%LAD%\Programs\Inno Setup 6\ISCC.exe"
) do (
    if not defined ISCC if exist %%D set "ISCC=%%~D"
)
if not defined ISCC (
    where iscc >nul 2>&1
    if !errorlevel!==0 set "ISCC=iscc"
)

if defined ISCC (
    "%ISCC%" installer\HHAutoAgent.iss || goto :error
) else (
    echo [SKIP] Inno Setup not found.
    echo        Install it from https://jrsoftware.org/isdl.php and rerun build.bat
    echo        to get release\HHAutoAgent-*-Setup.exe
)

echo.
echo ===============================================
echo  Build OK
echo    Portable : dist\HHAutoAgent.exe
echo    Installer: release\HHAutoAgent-*-Setup.exe
echo ===============================================
exit /b 0

:error
echo.
echo Build failed. See the messages above.
exit /b 1
