@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === WAI Studio Installation ===

rem Python waehlen: bevorzugt 3.12 oder 3.11 (noetig fuer Bild -> Video), 3.10 geht auch. Jeder Kandidat wird
rem wirklich gestartet: "python" kann auch nur der Verweis auf den Microsoft Store sein, und andere Versionen
rem (z. B. 3.13) bzw. 32-Bit-Python haben nicht alle noetigen Pakete.
set "CHK=import sys,struct; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) and struct.calcsize('P')==8 else 1)"
set "PY="
for %%V in (3.12 3.11 3.10) do if not defined PY py -%%V -c "%CHK%" >nul 2>nul && set "PY=py -%%V"
if not defined PY python -c "%CHK%" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Kein passendes Python gefunden. Benoetigt wird Python 3.12 ^(64 Bit^), 3.11 oder 3.10.
  echo Download: https://www.python.org/downloads/release/python-31210/
  echo Beim Installieren "Add python.exe to PATH" anhaken, danach install.bat erneut starten.
  pause
  exit /b 1
)
for /f "delims=" %%i in ('%PY% -c "import sys; print('%%d.%%d' %% sys.version_info[:2])"') do set "PYV=%%i"
echo Verwende Python %PYV% (%PY%)
if "%PYV%"=="3.10" echo Hinweis: Mit Python 3.10 laufen alle Bild-Funktionen, Bild -^> Video braucht Python 3.11 oder 3.12.

rem Vorhandene Umgebung pruefen: defekt (z. B. das Python dahinter deinstalliert) -> neu erstellen
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -c "import sys" >nul 2>nul || (
    echo Die vorhandene Umgebung .venv funktioniert nicht mehr und wird neu erstellt ...
    rmdir /s /q .venv
  )
)
if exist .venv if not exist .venv\Scripts\python.exe rmdir /s /q .venv
if exist .venv if not exist .venv\Scripts\python.exe (
  echo Der Ordner .venv laesst sich nicht loeschen - laeuft WAI Studio noch? Bitte schliessen und erneut starten.
  pause
  exit /b 1
)
if not exist .venv (
  echo Erstelle virtuelle Umgebung ...
  %PY% -m venv .venv || (echo Fehler beim Erstellen der venv & pause & exit /b 1)
)
rem Direkt das Python der Umgebung benutzen (activate.bat kann nach einem Ordner-Umzug ins Leere zeigen)
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip

echo Installiere PyTorch mit CUDA ...
"%VPY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || (echo PyTorch-Installation fehlgeschlagen & pause & exit /b 1)

echo Installiere weitere Pakete ...
"%VPY%" -m pip install -r requirements.txt || (echo Paket-Installation fehlgeschlagen & pause & exit /b 1)

echo.
echo === Fertig! Starte das Programm mit start.bat ===
pause
