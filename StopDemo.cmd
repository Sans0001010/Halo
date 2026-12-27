@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 house.py stop --demo
if errorlevel 1 pause
