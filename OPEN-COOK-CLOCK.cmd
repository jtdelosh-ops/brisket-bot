@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  call SETUP.cmd auto
  if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -B cook_clock.py
if errorlevel 1 pause
