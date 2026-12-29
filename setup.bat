@echo off
title Nexus AI Studio - First Time Setup
echo ============================================================
echo   NEXUS AI STUDIO - FIRST TIME SETUP  ^(run only ONCE^)
echo   Installs everything. Needs internet. About 400 MB.
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found on this PC.
    echo         1. Open https://www.python.org/downloads/
    echo         2. Install Python 3.10 or newer
    echo         3. IMPORTANT: tick "Add Python to PATH" in the installer
    echo         4. Then run setup.bat again
    pause
    exit /b 1
)

if not exist .venv (
    echo [1/4] Creating Python environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [2/4] Installing Python packages, please wait...
python -m pip install --upgrade pip >nul 2>nul
pip install -r backend\requirements.txt
if errorlevel 1 goto fail

echo [3/4] Downloading the automation browser, about 250 MB...
python -m playwright install chromium
if errorlevel 1 goto fail

echo [4/4] Finished!
echo.
echo ============================================================
echo   SETUP COMPLETE.
echo   Next steps:
echo     1. Double-click  login.bat  -- one-time login, ONCE only
echo     2. Every day:    double-click  run.bat
echo ============================================================
pause
exit /b 0

:fail
echo.
echo [ERROR] Setup failed. Take a screenshot of this window and
echo         send it to your developer.
pause
exit /b 1
