@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 house.py start --demo
if errorlevel 1 pause
