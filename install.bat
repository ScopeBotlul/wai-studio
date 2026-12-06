@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === WAI Studio Installation ===
where python >nul 2>nul || (echo Python 3.10-3.12 wird benoetigt: https://www.python.org/downloads/ & pause & exit /b 1)

if not exist .venv (
  echo Erstelle virtuelle Umgebung ...
  python -m venv .venv || (echo Fehler beim Erstellen der venv & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip

echo Installiere PyTorch mit CUDA ...
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || (echo PyTorch-Installation fehlgeschlagen & pause & exit /b 1)

echo Installiere weitere Pakete ...
pip install -r requirements.txt || (echo Paket-Installation fehlgeschlagen & pause & exit /b 1)

echo.
echo === Fertig! Starte das Programm mit start.bat ===
pause
