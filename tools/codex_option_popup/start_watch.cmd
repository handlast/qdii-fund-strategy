@echo off
title Codex Option Watcher
cd /d "%~dp0"
echo Watching for Codex "Action Required" windows...
echo Close this window to stop.
python "%~dp0capture_live.py" --watch --format json
pause
