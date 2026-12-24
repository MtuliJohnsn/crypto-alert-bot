@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.10 or later from python.org and enable the Python launcher.
    pause
    exit /b 1
)
set /p NTFY_TOPIC=Enter your private random ntfy topic (or press Enter for console only): 
py -3 bot.py
pause
