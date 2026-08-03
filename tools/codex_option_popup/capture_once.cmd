@echo off
cd /d "%~dp0"
python "%~dp0capture_live.py" --format json %*
