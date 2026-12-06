@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Bitte zuerst install.bat ausfuehren.
  pause
  exit /b 1
)
rem --window = eigenes App-Fenster; ohne = Browser
.venv\Scripts\python.exe run.py --window %*
