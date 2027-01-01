@echo off
REM Puck Dynasty Native - Local Windows Build Script
REM Run this on your Windows PC to build without waiting for GitHub Actions.
REM
REM Prerequisites: Python 3.11 installed and on PATH
REM
REM Usage: build_windows.bat

echo === Puck Dynasty Native Local Build ===
echo.

REM Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found on PATH. Install Python 3.11 from python.org
    pause
    exit /b 1
)

echo [1/5] Installing the pinned dependencies...
python -m pip install --quiet -r requirements-lock.txt
if errorlevel 1 (
    echo ERROR: pip install failed
    echo.
    echo If pip is broken, run this in Command Prompt first:
    echo   python -m ensurepip --upgrade
    echo Then try again.
    pause
    exit /b 1
)

echo [2/5] Building the game...
pyinstaller --clean --noconfirm --workpath pyi_build puck_dynasty_native.spec
if errorlevel 1 (
    echo ERROR: PyInstaller build failed
    pause
    exit /b 1
)

echo [3/5] Verifying bundle...
if not exist "dist\PuckDynasty\PuckDynasty.exe" (
    echo ERROR: PuckDynasty.exe not found in dist\PuckDynasty\
    pause
    exit /b 1
)

echo [4/5] Building the update files and the Setup program...
set /p APP_VERSION=<VERSION
python packaging/make_update_manifest.py "%APP_VERSION%"
if errorlevel 1 ( echo ERROR: update files failed & pause & exit /b 1 )
pyinstaller --noconfirm --workpath pyi_build puck_dynasty_setup.spec
if errorlevel 1 ( echo ERROR: Setup build failed & pause & exit /b 1 )

echo [5/5] Build complete!
echo.
echo   EXE: %CD%\dist\PuckDynasty\PuckDynasty.exe
echo.
echo   Run it to test. If it boots, the build is good.
echo.
pause
