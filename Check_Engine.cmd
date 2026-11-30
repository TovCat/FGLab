@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0FGLab.exe" --doctor
echo.
echo Exit code: %ERRORLEVEL%
pause
