@echo off
echo ========================================
echo   金融因子分析系统
echo ========================================
echo.
echo   主页: http://localhost:8905
echo   内存监控: http://localhost:8905/api/system/memory
echo   缓存状态: http://localhost:8905/api/cache/status
echo.
echo ========================================
powershell -ExecutionPolicy Bypass -Command "Start-Process uvicorn -ArgumentList 'api.server:app','--reload','--port','8905' -WindowStyle Normal; Start-Sleep -Seconds 3; Start-Process 'http://localhost:8905'; Start-Process 'http://localhost:8905/api/system/memory'"
