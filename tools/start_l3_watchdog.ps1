# 一键启动 L3 跑批看门狗（电脑重启后使用）
# 看门狗会自动检测跑批是否中断，并从断点续跑（--all 幂等）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = "D:\Python\Python312\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
Start-Process -FilePath $python -ArgumentList "tools\watchdog_industry_l3.py" -WorkingDirectory $root -WindowStyle Hidden
Write-Host "看门狗已启动，跑批中断后会自动拉起（断点续跑，不重复耗 token）"
Write-Host "监控日志: logs\l3_watchdog.log"
