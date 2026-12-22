@echo off
setlocal
cd /d "%~dp0"
py -3.11 -I setup_cortex.py
if errorlevel 1 echo Setup did not finish. See START-HERE.txt and the error above.
pause
