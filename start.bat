@echo off
rem WAI_START_V2 - Startet WAI Studio. Beim ersten Start (oder wenn etwas fehlt) wird alles selbst eingerichtet.
rem   start.bat           normal starten (ohne Konsolenfenster, Meldungen in logs\wai.log)
rem   start.bat konsole   mit sichtbarer Konsole (zur Fehlersuche)
rem   start.bat install   Python-Pakete neu einrichten / reparieren
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "KONSOLE="
set "NEU="
set "ARGS="
:args
if "%~1"=="" goto args_ok
if /i "%~1"=="konsole" (set "KONSOLE=1") else if /i "%~1"=="install" (set "NEU=1") else set ARGS=%ARGS% %1
shift
goto args
:args_ok

if defined NEU goto install
if not exist ".venv\Scripts\python.exe" goto install
if exist ".venv\.wai-installiert" goto quick
rem Installation von vor 1.5.55 (ohne Merker): einmal pruefen, ob alles Wichtige da ist
".venv\Scripts\python.exe" -c "import torch, fastapi, webview, diffusers" >nul 2>nul || goto install
echo ok> ".venv\.wai-installiert"
goto run
:quick
".venv\Scripts\python.exe" -c "import sys" >nul 2>nul && goto run
echo Die Python-Umgebung funktioniert nicht mehr und wird neu eingerichtet ...
goto install

:run
if not defined KONSOLE (
  start "" ".venv\Scripts\pythonw.exe" run.py --window%ARGS%
  exit /b 0
)
".venv\Scripts\python.exe" run.py --window%ARGS%
pause
exit /b 0

rem ---------------------------------------------------------------- Einrichtung
:install
echo === WAI Studio wird eingerichtet ===
echo Das dauert beim ersten Mal 10-20 Minuten (ca. 6 GB Download). Dieses Fenster bitte offen lassen.
echo.
rem Python waehlen: bevorzugt 3.12 oder 3.11 (noetig fuer Bild -> Video), 3.10 geht auch. Jeder Kandidat wird
rem wirklich gestartet: "python" kann auch nur der Verweis auf den Microsoft Store sein, und andere Versionen
rem (z. B. 3.13) bzw. 32-Bit-Python haben nicht alle noetigen Pakete.
set "CHK=import sys,struct; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) and struct.calcsize('P')==8 else 1)"
set "PY="
call :findpy
if not defined PY call :getpy
if not defined PY goto fail
%PY% -c "import sys; print('%%d.%%d' %% sys.version_info[:2])" > "%TEMP%\wai_pyv.txt"
set /p PYV=<"%TEMP%\wai_pyv.txt"
echo Verwende Python %PYV%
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
  goto fail
)
if not exist .venv (
  echo Erstelle virtuelle Umgebung ...
  %PY% -m venv .venv || (echo Fehler beim Erstellen der Umgebung & goto fail)
)
del ".venv\.wai-installiert" >nul 2>nul
rem Direkt das Python der Umgebung benutzen (activate.bat kann nach einem Ordner-Umzug ins Leere zeigen)
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip

echo Installiere PyTorch mit CUDA ...
"%VPY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || (echo PyTorch-Installation fehlgeschlagen & goto fail)

echo Installiere weitere Pakete ...
"%VPY%" -m pip install -r requirements.txt || (echo Paket-Installation fehlgeschlagen & goto fail)
echo ok> ".venv\.wai-installiert"

echo.
echo === Fertig! WAI Studio startet jetzt. ===
echo Ab jetzt startet es direkt mit "WAI Studio.exe" oder start.bat.
timeout /t 4 >nul
goto run

:fail
echo.
echo Die Einrichtung ist nicht fertig geworden. Bitte die Meldungen oben lesen und start.bat danach erneut starten.
pause
exit /b 1

rem ---------------------------------------------------------------- Python suchen / installieren
:findpy
for %%V in (3.12 3.11 3.10) do if not defined PY py -%%V -c "%CHK%" >nul 2>nul && set "PY=py -%%V"
for %%V in (312 311 310) do if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" -c "%CHK%" >nul 2>nul && set PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
if not defined PY python -c "%CHK%" >nul 2>nul && set "PY=python"
exit /b 0

:getpy
echo Kein passendes Python gefunden. Benoetigt wird Python 3.12 (64 Bit), 3.11 oder 3.10.
where winget >nul 2>nul || goto nopy
choice /c JN /m "Python 3.12 jetzt automatisch installieren (nur fuer diesen Benutzer, ohne Admin)"
if errorlevel 2 goto nopy
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :findpy
if defined PY exit /b 0
:nopy
echo.
echo Bitte Python 3.12 installieren: https://www.python.org/downloads/release/python-31210/
echo Beim Installieren "Add python.exe to PATH" anhaken, danach start.bat erneut starten.
start "" "https://www.python.org/downloads/release/python-31210/"
exit /b 0
