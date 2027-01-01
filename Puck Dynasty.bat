@echo off
title Puck Dynasty
cd /d "%~dp0"
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH.
    echo Install Python 3.11+ from https://python.org ^(tick "Add to PATH"^).
    pause
    exit /b 1
)
python -c "import PySide6, PIL" >nul 2>&1
if errorlevel 1 (
    echo Installing what the game needs ^(first run only^)...
    python -m pip install -r requirements-lock.txt
    if errorlevel 1 ( echo Dependency install failed. & pause & exit /b 1 )
)
python puck_dynasty_native.py
if errorlevel 1 (
    echo.
    echo Puck Dynasty exited with an error. See logs\ for a crash report.
    pause
)
