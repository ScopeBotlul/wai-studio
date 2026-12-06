@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Bitte zuerst install.bat ausfuehren.
  pause
  exit /b 1
)
rem Wie start.bat, aber mit sichtbarer Konsole (zur Fehlersuche)
.venv\Scripts\python.exe run.py --window %*
pause
