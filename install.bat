@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === WAI Studio Installation ===

rem Python waehlen: bevorzugt 3.12 oder 3.11 (noetig fuer Bild -> Video), sonst das Standard-Python
set "PY="
for %%V in (3.12 3.11) do if not defined PY py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (echo Python 3.11 wird benoetigt: https://www.python.org/downloads/ & pause & exit /b 1)
for /f "delims=" %%i in ('%PY% -c "import sys; print('%%d.%%d' %% sys.version_info[:2])"') do set "PYV=%%i"
echo Verwende Python %PYV% (%PY%)
if "%PYV%"=="3.10" echo Hinweis: Mit Python 3.10 laufen alle Bild-Funktionen, Bild -^> Video braucht Python 3.11 oder 3.12.

if not exist .venv (
  echo Erstelle virtuelle Umgebung ...
  %PY% -m venv .venv || (echo Fehler beim Erstellen der venv & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip

echo Installiere PyTorch mit CUDA ...
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || (echo PyTorch-Installation fehlgeschlagen & pause & exit /b 1)

echo Installiere weitere Pakete ...
python -m pip install -r requirements.txt || (echo Paket-Installation fehlgeschlagen & pause & exit /b 1)

echo.
echo === Fertig! Starte das Programm mit start.bat ===
pause