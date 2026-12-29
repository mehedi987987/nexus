@echo off
title Nexus AI Studio - One Time Login
if not exist .venv (
    echo [ERROR] Setup not done yet.
    echo         Double-click setup.bat first, finish it, then run this.
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat
echo ============================================================
echo   A browser window will open in a few seconds.
echo   Inside that browser:
echo     1. Google tab   - sign in with your Gmail
echo     2. Suno tab     - sign in to suno.com
echo   After signing in on both, come back HERE and press ENTER.
echo   This login is needed only ONCE, it is saved forever.
echo ============================================================
python backend\login_setup.py
pause
