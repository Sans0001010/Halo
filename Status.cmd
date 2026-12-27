@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 house.py status
python -B -X utf8 house.py status --demo
pause
