@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo === HH Auto Agent: build ===

where py >nul 2>&1
if %errorlevel%==0 (
    set "PY=py -3.11"
) else (
    set "PY=python"
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment...
    %PY% -m venv .venv
    if errorlevel 1 goto :error
)

echo [2/4] Activating virtual environment...
call ".venv\Scripts\activate.bat"
if errorlevel 1 goto :error

echo [3/4] Installing dependencies...
python -m pip install --upgrade pip
if errorlevel 1 goto :error
pip install -r requirements-dev.txt
if errorlevel 1 goto :error

set "ICON_ARG="
if exist "assets\app.ico" set "ICON_ARG=--icon assets\app.ico"

echo [4/4] Building executable...
if exist "build" rmdir /s /q "build"
pyinstaller --noconfirm --clean --onefile --windowed ^
    --name HHAutoAgent ^
    %ICON_ARG% ^
    --add-data "assets;assets" ^
    --hidden-import keyring.backends.Windows ^
    hh_auto_agent.py
if errorlevel 1 goto :error

echo.
echo ===============================================
echo  Build OK: dist\HHAutoAgent.exe
echo  Run:     dist\HHAutoAgent.exe
echo  Worker:  dist\HHAutoAgent.exe --worker
echo ===============================================
exit /b 0

:error
echo.
echo Build failed. See messages above.
exit /b 1
