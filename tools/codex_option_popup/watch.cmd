@echo off
setlocal
set SCRIPT_DIR=%~dp0
python "%SCRIPT_DIR%capture_live.py" --watch %*
exit /b %ERRORLEVEL%
