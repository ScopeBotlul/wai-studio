@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Bitte zuerst install.bat ausfuehren.
  pause
  exit /b 1
)
rem Startet WAI Studio ohne Konsolenfenster. Ausgaben/Fehler: logs\wai.log
rem Zur Fehlersuche mit sichtbarer Konsole: start_mit_konsole.bat
start "" ".venv\Scripts\pythonw.exe" run.py --window %*
