@echo off
cd /d "%~dp0"
echo This mode allows devices on your network to view and submit questions.
python server.py --lan --open
if errorlevel 1 pause
