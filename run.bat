@echo off
title Nexus AI Studio - Server
if not exist .venv (
    echo [ERROR] Setup not done yet.
    echo         Double-click setup.bat first, finish it, then run this.
    pause
    exit /b 1
)
if not exist "backend\browser_session\*.*" (
    echo [NOTE] No saved login found yet. The app will still start, but
    echo        run login.bat once first for everything to work.
    echo.
)
call .venv\Scripts\activate.bat
echo Starting Nexus AI Studio...
echo Your browser will open http://localhost:8000 automatically.
echo.
echo KEEP THIS WINDOW OPEN while using the app.
echo To stop the app: close this window, or press Ctrl+C here.
start "" cmd /c "timeout /t 8 >nul & start http://localhost:8000"
python backend\main.py
pause
