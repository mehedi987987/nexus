@echo off
title Nexus AI Studio - One Time Login
echo.
echo Working folder: %CD%
echo.

if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Setup not done yet, or you are inside the wrong folder.
    echo         1. Make sure this file is inside the extracted project folder
    echo            ^(the folder that directly contains: backend, frontend, setup.bat^)
    echo         2. Double-click setup.bat first, finish it, then run this again.
    echo.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"

echo Your OWN normal browser will open now - NOT a bot.
echo   1. Google tab FIRST - sign in with your Gmail
echo   2. Suno tab THEN    - 'Continue with Google', pick account
echo After signing in: CLOSE the browser window completely,
echo then come back HERE and press ENTER.
echo.
echo ------------------------------------------------------------
echo.

python backend\login_setup.py

echo.
echo ------------------------------------------------------------
echo Login script finished. If any red error appeared above,
echo take a screenshot and send it to your developer.
echo.
pause
