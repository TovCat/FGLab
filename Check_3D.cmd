@echo off
setlocal
set "FGLAB_GL_DIAGNOSTICS=1"
"%~dp0FGLab.exe"
exit /b %ERRORLEVEL%
