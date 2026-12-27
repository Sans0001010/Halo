@echo off
setlocal
cd /d "%~dp0"
set MORNING_TEST_TRAY=1
python -B -X utf8 -m unittest discover -s tests -v --durations 0
pause
