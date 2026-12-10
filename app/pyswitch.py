"""Python-Wechsel aus dem Programm heraus (z. B. 3.10 → 3.12, nötig für Bild → Video).

Ablauf (läuft im Hintergrund, der laufende Server bleibt nutzbar):
1. Python 3.12/3.11 suchen; fehlt es → per winget (Benutzer-Installation, ohne Admin) oder mit dem
   offiziellen Installer von python.org installieren.
2. Daneben eine neue Umgebung .venv-new aufbauen: PyTorch (CUDA) + requirements.txt.
3. „Umstellen“: ein kleines Skript wartet, bis WAI Studio beendet ist, tauscht .venv ↔ .venv-new
   und startet das Programm neu. Modelle, Bilder und Einstellungen liegen außerhalb von .venv.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import requests

from .config import ROOT

NEW = ROOT / ".venv-new"
TARGET = "3.12"
PY_ORG = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"  # letzte 3.12 mit Installer
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_state: dict = {"running": False, "log": "", "ready": False, "error": None, "step": None}


def state() -> dict:
    return dict(_state)


def _log(msg: str):
    _state["log"] += msg.rstrip("\n") + "\n"
    print("[Python-Wechsel]", msg.rstrip())


def _probe(cmd: list[str]) -> tuple[str, tuple] | None:
    """Pfad und Version eines Python-Aufrufs – nur 64-Bit 3.11/3.12 zählt."""
    try:
        out = subprocess.run(cmd + ["-c", "import sys,struct;print(sys.executable);"
                                          "print(*sys.version_info[:3]);print(struct.calcsize('P')*8)"],
                             capture_output=True, text=True, timeout=20, creationflags=NOWIN)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.stdout.split("\n")
    if out.returncode or len(lines) < 3:
        return None
    try:
        ver = tuple(int(x) for x in lines[1].split())
    except ValueError:
        return None
    if (3, 11) <= ver[:2] <= (3, 12) and lines[2].strip() == "64":
        exe = lines[0].strip()
        if Path(exe).resolve().is_relative_to(ROOT):  # nie das Python einer WAI-Umgebung selbst
            return None
        return exe, ver
    return None


def find_python() -> tuple[str, tuple] | None:
    cands = [["py", "-3.12"], ["py", "-3.11"]]
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        for v in ("312", "311"):
            for sub in (Path(base) / "Programs" / "Python" / f"Python{v}", Path(base) / f"Python{v}"):
                if (sub / "python.exe").exists():
                    cands.append([str(sub / "python.exe")])
    cands.append(["python"])
    for c in cands:
        r = _probe(c)
        if r:
            return r
    return None


_proc: subprocess.Popen | None = None


def _run(cmd: list[str], **kw) -> int:
    """Befehl ausführen und Ausgabe ins Protokoll streamen."""
    global _proc
    _log("> " + " ".join(cmd))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                            cwd=ROOT, creationflags=NOWIN, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}, **kw)
    _proc = proc
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if line and not line.startswith(("   ━", "     ━")):  # Fortschrittsbalken von pip weglassen
                _log(line)
        return proc.wait()
    finally:
        _proc = None


def _kill_leftovers():
    """Prozesse beenden, die noch aus .venv-new laufen – z. B. ein pip aus einem früheren Lauf, der beim Neustart
    von WAI Studio verwaist weiterlief und jetzt Dateien sperrt (WinError 32)."""
    if os.name != "nt" or not NEW.exists():
        return
    pat = str(NEW).replace("'", "''") + "\\*"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -like '{pat}' }} "
                              "| ForEach-Object { $_.ProcessId }"],
                             capture_output=True, text=True, timeout=60, creationflags=NOWIN)
    except (OSError, subprocess.TimeoutExpired):
        return
    pids = [p.strip() for p in out.stdout.split() if p.strip().isdigit() and int(p) != os.getpid()]
    if not pids:
        return
    _log(f"Beende {len(pids)} hängengebliebene(n) Installationsprozess(e) aus einem früheren Lauf …")
    for pid in pids:
        subprocess.run(["taskkill", "/T", "/F", "/PID", pid], capture_output=True, creationflags=NOWIN)
    import time
    time.sleep(2)  # Windows gibt die Dateisperren erst kurz danach frei


def stop():
    """Laufende Installation abbrechen (vor einem Neustart von WAI Studio)."""
    p = _proc
    if p and p.poll() is None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=NOWIN)


def _install_python() -> tuple[str, tuple]:
    _state["step"] = "python"
    if shutil.which("winget"):
        _log(f"Installiere Python {TARGET} über winget (nur für diesen Benutzer, ohne Admin) …")
        _run(["winget", "install", "-e", "--id", f"Python.Python.{TARGET}", "--scope", "user", "--silent",
              "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"])
        r = find_python()
        if r:
            return r
        _log("winget hat nicht geklappt – versuche den Installer von python.org.")
    _log(f"Lade Python {TARGET} von python.org …")
    tmp = ROOT / "models" / ".import"
    tmp.mkdir(parents=True, exist_ok=True)
    exe = tmp / Path(PY_ORG).name
    with requests.get(PY_ORG, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with open(exe, "wb") as f:
            for chunk in resp.iter_content(1 << 20):
                f.write(chunk)
    _log("Installiere (still, nur für diesen Benutzer) …")
    rc = _run([str(exe), "/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=1",
               "InstallLauncherAllUsers=0", "Include_test=0", "Shortcuts=0"])
    exe.unlink(missing_ok=True)
    r = find_python()
    if not r:
        raise RuntimeError(f"Python {TARGET} ließ sich nicht installieren (Code {rc}). Bitte von python.org "
                           "selbst installieren und hier erneut starten.")
    return r


def _work():
    try:
        free = shutil.disk_usage(ROOT).free / 1e9
        if free < 10:
            raise RuntimeError(f"Zu wenig Speicherplatz: {free:.1f} GB frei, nötig sind ca. 10 GB (PyTorch).")
        found = find_python()
        if found:
            _log(f"Gefunden: Python {'.'.join(map(str, found[1]))} ({found[0]})")
        else:
            found = _install_python()
            _log(f"Installiert: Python {'.'.join(map(str, found[1]))} ({found[0]})")
        base = found[0]
        _state["step"] = "venv"
        _kill_leftovers()
        py = NEW / "Scripts" / "python.exe"
        if py.exists() and _run([str(py), "-c", "import sys"]) != 0:  # abgebrochener Rest → neu anlegen
            shutil.rmtree(NEW, ignore_errors=True)
        if not py.exists():
            _log("Erstelle neue Umgebung .venv-new …")
            if NEW.exists():
                shutil.rmtree(NEW, ignore_errors=True)
            if _run([base, "-m", "venv", str(NEW)]) or not py.exists():
                raise RuntimeError("Die neue Umgebung ließ sich nicht erstellen.")
        else:
            _log("Setze vorhandene .venv-new fort …")
        _state["step"] = "pakete"
        _run([str(py), "-m", "pip", "install", "--progress-bar", "off", "--upgrade", "pip"])
        _log("Installiere PyTorch mit CUDA (ca. 3 GB, dauert je nach Internet ein paar Minuten) …")
        if _run([str(py), "-m", "pip", "install", "--progress-bar", "off", "torch", "torchvision", "--index-url", TORCH_INDEX]):
            raise RuntimeError("PyTorch-Installation fehlgeschlagen (siehe Protokoll).")
        _log("Installiere weitere Pakete …")
        if _run([str(py), "-m", "pip", "install", "--progress-bar", "off", "-r", str(ROOT / "requirements.txt")]):
            raise RuntimeError("Paket-Installation fehlgeschlagen (siehe Protokoll).")
        _state["step"] = "test"
        if _run([str(py), "-c", "import torch, diffusers, fastapi, uvicorn, webview; "
                                "print('Test ok – torch', torch.__version__, '· CUDA', torch.cuda.is_available())"]):
            raise RuntimeError("Die neue Umgebung startet nicht richtig (siehe Protokoll).")
        _write_switch(base)
        _log("✔ Fertig vorbereitet. Mit „Umstellen & neu starten“ wird gewechselt.")
        _state["ready"] = True
    except Exception as e:  # noqa: BLE001
        _state["error"] = str(e)
        _log("✘ " + str(e))
    finally:
        _state["running"] = False
        _state["step"] = None


SWITCH = ROOT / "_python_wechsel.bat"


def _restart_cmd() -> str:
    """Neustart wie bisher: mit Fenster (Server läuft unter dem App-Fenster) oder im Browser, gleicher Port."""
    port = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv[:-1] else None
    p = f" --port {port}" if port and port != "7860" else ""
    if os.environ.get("WAI_HOST") == "1":
        return f'start "" ".venv\\Scripts\\pythonw.exe" run.py --window{p}'
    return f'start "WAI Studio" ".venv\\Scripts\\python.exe" run.py{p}'


def _write_switch(base: str):
    """Tausch-Skript: wartet, bis keine Datei in .venv mehr benutzt wird (= WAI Studio beendet), tauscht die Ordner,
    schreibt die Aktivierungs-Skripte für den neuen Ort neu und startet WAI Studio. .venv-old bleibt liegen, bis
    WAI Studio mit der neuen Umgebung einmal richtig gestartet ist (dann löscht run.py sie)."""
    # „venv“ ohne --upgrade auf den vorhandenen Ordner: behält die installierten Pakete, schreibt aber
    # activate.bat & Co. neu (--upgrade lässt die Skripte unverändert, sie zeigten sonst noch auf .venv-new).
    # pip.exe enthält den alten Pfad fest – daher pip neu einrichten (klappt auch ohne Internet aus dem Cache).
    SWITCH.write_text(f"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
title WAI Studio - Python-Wechsel
echo Warte, bis WAI Studio beendet ist ...
if exist .venv-old rmdir /s /q .venv-old
set /a N=0
:wait
set /a N+=1
timeout /t 2 /nobreak >nul
move .venv .venv-old >nul 2>nul && goto moved
if %N% lss 90 goto wait
echo WAI Studio scheint noch zu laufen. Bitte schliessen und dieses Fenster mit einer Taste fortsetzen.
pause
goto wait
:moved
move .venv-new .venv >nul || (echo Fehler beim Umbenennen - alter Stand wird wiederhergestellt. & move .venv-old .venv >nul & pause & exit /b 1)
echo Passe die Umgebung an den neuen Ort an ...
"{base}" -m venv --without-pip .venv >nul 2>nul
".venv\\Scripts\\python.exe" -m pip install --force-reinstall --no-deps --disable-pip-version-check -q pip >nul 2>nul
echo Python gewechselt. Starte WAI Studio ...
{_restart_cmd()}
(goto) 2>nul & del "%~f0"
""", encoding="utf-8")


def start() -> dict:
    if _state["running"]:
        return state()
    _state.update(running=True, log="", ready=False, error=None, step="suche")
    threading.Thread(target=_work, daemon=True).start()
    return state()


def switch():
    """Tausch-Skript losgelöst starten (eigener Prozessbaum, überlebt das Beenden von WAI Studio), dann beenden."""
    if not (_state["ready"] and SWITCH.exists() and (NEW / "Scripts" / "python.exe").exists()):
        raise RuntimeError("Die neue Umgebung ist noch nicht fertig vorbereitet.")
    # cmd /c start … → der Zwischenprozess endet sofort, das Skript hängt danach an keinem WAI-Prozess mehr
    # BREAKAWAY: das Fenster hält den Server samt Unterprozessen in einem Job, der beim Beenden alles mitnimmt –
    # das Skript muss daraus heraus. Erlaubt das ein fremder Job nicht, ohne versuchen.
    cmd = ["cmd", "/c", "start", "WAI Python-Wechsel", "cmd", "/c", str(SWITCH)]
    try:
        subprocess.Popen(cmd, cwd=ROOT, creationflags=NOWIN | 0x01000000)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(cmd, cwd=ROOT, creationflags=NOWIN)

    def quit_all():
        parent = os.environ.get("WAI_PARENT_PID")
        if parent:  # App-Fenster samt Server beenden (funktioniert auch mit einem Fenster älterer Versionen)
            subprocess.run(["taskkill", "/T", "/F", "/PID", parent], capture_output=True, creationflags=NOWIN)
        os._exit(0)
    threading.Timer(1.0, quit_all).start()
