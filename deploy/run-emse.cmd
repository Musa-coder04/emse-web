@echo off
rem Starts the EMSE prototype with waitress and appends its output to logs\emse.log.
rem The "EMSE prototype" scheduled task runs this at boot; you can also run it by hand.
cd /d "%~dp0.."
if not exist logs mkdir logs
echo [%date% %time%] starting >> logs\emse.log
".venv\Scripts\python.exe" serve.py >> logs\emse.log 2>&1
exit /b %errorlevel%
