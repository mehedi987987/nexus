@echo off
title Nexus AI Studio - One Time Login
if not exist .venv (
    echo [ERROR] Setup not done yet.
    echo         Double-click setup.bat first, finish it, then run this.
    pause
    exit /b 1
)
if exist "backend\main.py" if exist "..\backend\main.py" (rem ok)
call .venv\Scripts\activate.bat
echo ============================================================
echo   Your OWN normal browser will open now - NOT a bot.
echo   Inside that browser:
echo     1. Google tab FIRST - sign in with your Gmail
echo     2. Suno tab THEN    - 'Continue with Google', pick account
echo   After signing in: CLOSE the browser window completely,
echo   then come back HERE and press ENTER.
echo   This login is needed only ONCE, it is saved forever.
echo ============================================================
python backend\login_setup.py
pause
