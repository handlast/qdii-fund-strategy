@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"
echo 启动金融操作台...
echo 访问: http://localhost:8899
echo.
python tools/dashboard.py
pause
