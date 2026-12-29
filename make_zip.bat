@echo off
title Nexus AI Studio - Make Client Zip
echo ============================================================
echo   Creates "Nexus-AI-Studio-client.zip" -- a clean package
echo   you can send to the client (WhatsApp / Drive / email).
echo   Your own logins and generated files are NOT included.
echo ============================================================
echo.

set PKGNAME=Nexus-AI-Studio-client.zip
set TMPDIR=%TEMP%\nexus-client-pkg

if exist "%TMPDIR%" rmdir /s /q "%TMPDIR%"
if exist "%PKGNAME%" del /q "%PKGNAME%"

robocopy . "%TMPDIR%" /E ^
  /XD .venv browser_session outputs __pycache__ .git ^
  /XF "%PKGNAME%" make_zip.bat setup.bat login.bat run.bat
if errorlevel 8 goto fail

powershell -NoProfile -Command "Compress-Archive -Path '%TMPDIR%\*' -DestinationPath '%PKGNAME%' -Force"
if errorlevel 1 goto fail

rmdir /s /q "%TMPDIR%"
echo.
echo DONE! Created: %PKGNAME%
echo Send this zip + the file CLIENT-GUIDE-BANGLA.md to your client.
echo.
pause
exit /b 0

:fail
echo.
echo [ERROR] Could not create the zip. Screenshot this window.
pause
exit /b 1
