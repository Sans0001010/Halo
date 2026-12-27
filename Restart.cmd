@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 house.py restart
if errorlevel 1 pause
