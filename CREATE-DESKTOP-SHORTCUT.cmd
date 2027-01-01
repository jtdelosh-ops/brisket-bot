@echo off
setlocal
cd /d "%~dp0"
call SETUP.cmd auto
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -B desktop.py --install
if errorlevel 1 pause
