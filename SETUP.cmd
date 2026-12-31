@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip check
if errorlevel 1 goto failed
echo Ready. Start RUN-MONITOR.cmd first.
if "%~1"=="" pause
exit /b 0
:failed
echo Setup failed. Check that Python 3.13 and the py launcher are installed and PyPI is reachable.
pause
exit /b 1
