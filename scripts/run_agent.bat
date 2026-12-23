@echo off
rem Runs the morning agent. Task Scheduler calls this file at 8:00 AM.
cd /d "%~dp0.."
if not exist logs mkdir logs
call .venv\Scripts\activate.bat
echo ===== %date% %time% ===== >> logs\agent_daily.log
python main.py >> logs\agent_daily.log 2>&1
