"""Programm-Updates von GitHub.

Quelle: config "github_repo" (z. B. "name/wai-studio"). Geprüft wird zuerst das neueste GitHub-Release
(Tag + Änderungsnotizen), sonst version.json im Hauptzweig. Beim Installieren wird das Archiv geladen,
der aktuelle Stand gesichert (backup/) und nur Programmdateien ersetzt – config.json, models/, outputs/,
.venv/ bleiben unberührt. Haben sich die Python-Pakete geändert, wird requirements.txt nachinstalliert.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import requests

from .config import ROOT, app_version, load_config

KEEP = {"config.json", "models", "outputs", ".venv", ".venv-new", ".venv-old", "venv", "backup", ".git"}  # niemals überschreiben
API = "https://api.github.com/repos/{repo}"
HEAD = {"Accept": "application/vnd.github+json", "User-Agent": "WAI-Studio-Updater"}

_state: dict = {"running": False, "log": [], "done": False, "error": None, "restart": False}


def _parse(v: str) -> tuple:
    out = []
    for p in str(v or "0").lstrip("vV").split("."):
        num = "".join(c for c in p if c.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def repo() -> str:
    r = (load_config().get("github_repo") or "").strip()
    r = r.removeprefix("https://github.com/").removeprefix("http://github.com/").removesuffix(".git").strip("/")
    return r


def _branch(r: str) -> str:
    try:
        j = requests.get(API.format(repo=r), headers=HEAD, timeout=10).json()
        return j.get("default_branch") or "main"
    except Exception:
        return "main"


def check() -> dict:
    cur = app_version()
    r = repo()
    res = {"current": cur, "latest": None, "update_available": False, "repo": r, "notes": "", "source": None}
    if not r:
        return res
    try:
        rel = requests.get(API.format(repo=r) + "/releases/latest", headers=HEAD, timeout=10)
        if rel.status_code == 200:
            j = rel.json()
            res.update(latest=j.get("tag_name", "").lstrip("vV"), notes=j.get("body") or "", source="release",
                       zip=j.get("zipball_url"), published=(j.get("published_at") or "")[:10])
        else:
            br = _branch(r)
            # Über die GitHub-API lesen: raw.githubusercontent.com hält Dateien bis zu 5 Min. im Zwischenspeicher –
            # ein frisch veröffentlichtes Update wäre sonst erst nach einer Weile sichtbar.
            v = requests.get(API.format(repo=r) + f"/contents/version.json?ref={br}",
                             headers={**HEAD, "Accept": "application/vnd.github.raw+json"}, timeout=10)
            if v.status_code != 200:  # z. B. API-Limit erreicht → Rohdatei, mit Zeitstempel gegen den Zwischenspeicher
                v = requests.get(f"https://raw.githubusercontent.com/{r}/{br}/version.json?t={int(time.time())}",
                                 headers=HEAD, timeout=10)
            if v.status_code == 404:
                raise RuntimeError(f"Repository „{r}“ nicht gefunden oder privat (Updates brauchen ein öffentliches Repository).")
            v.raise_for_status()
            j = json.loads(v.content.decode("utf-8-sig"))
            ch = j.get("changes") or []
            res.update(latest=j.get("version"), notes="\n".join(f"- {c}" for c in ch) if isinstance(ch, list) else str(ch),
                       source="branch", zip=f"https://github.com/{r}/archive/refs/heads/{br}.zip")
        res["update_available"] = bool(res["latest"] and _parse(res["latest"]) > _parse(cur))
    except Exception as e:  # noqa: BLE001
        res["error"] = str(e)
    return res


def state() -> dict:
    return {k: v for k, v in _state.items()}


def _log(msg: str):
    _state["log"].append(msg)
    print("[Update]", msg)


def _backup():
    dst = ROOT / "backup" / f"{app_version()}_{time.strftime('%Y%m%d-%H%M%S')}"
    dst.mkdir(parents=True, exist_ok=True)
    for p in ROOT.iterdir():
        if p.name in KEEP or p.name.startswith(".") or p.name == "__pycache__":
            continue
        if p.is_dir():
            shutil.copytree(p, dst / p.name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(p, dst / p.name)
    # nur die letzten 3 Sicherungen behalten
    olds = sorted((ROOT / "backup").iterdir(), key=lambda x: x.stat().st_mtime)
    for o in olds[:-3]:
        shutil.rmtree(o, ignore_errors=True)
    return dst


def _install(info: dict):
    try:
        _log(f"Lade Version {info['latest']} von github.com/{info['repo']} …")
        r = requests.get(info["zip"], headers={"User-Agent": HEAD["User-Agent"]}, timeout=120)
        r.raise_for_status()
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = z.namelist()
        top = names[0].split("/")[0] + "/"
        if not any(n == top + "app/server.py" for n in names):
            raise RuntimeError("Das Archiv sieht nicht nach WAI Studio aus (app/server.py fehlt).")
        old_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        b = _backup()
        _log(f"Sicherung des alten Stands: backup/{b.name}")
        n = 0
        for name in names:
            rel = name[len(top):]
            if not rel or name.endswith("/"):
                continue
            first = rel.split("/")[0]
            if first in KEEP:
                continue
            dst = ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
        _log(f"{n} Dateien aktualisiert.")
        new_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        if new_req.strip() != old_req.strip():
            _log("Python-Pakete haben sich geändert – installiere nach (kann ein paar Minuten dauern) …")
            p = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")],
                               capture_output=True, text=True, cwd=ROOT,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _log("Pakete aktualisiert." if p.returncode == 0 else "Paket-Installation mit Fehlern:\n" + p.stdout[-1500:] + p.stderr[-1500:])
        _log(f"Fertig – Version {info['latest']} ist installiert. Bitte WAI Studio neu starten.")
        _state["restart"] = True
    except Exception as e:  # noqa: BLE001
        _state["error"] = str(e)
        _log("Fehler: " + str(e))
    finally:
        _state["running"] = False
        _state["done"] = True


def install() -> dict:
    if _state.get("running"):
        return state()
    info = check()
    if info.get("error"):
        raise RuntimeError(info["error"])
    if not info.get("update_available"):
        raise RuntimeError("Kein Update verfügbar.")
    _state.update(running=True, log=[], done=False, error=None, restart=False)
    threading.Thread(target=_install, args=(info,), daemon=True).start()
    return state()


def restart():
    """Startet das Programm neu. Unter dem App-Fenster: nur den Server beenden (Code 3) – das Fenster startet ihn
    neu und lädt die Seite. Im Browser-Modus: Prozess mit denselben Argumenten neu starten."""
    if os.environ.get("WAI_HOST") == "1":
        threading.Timer(0.8, lambda: os._exit(3)).start()
        return
    args = [sys.executable, *sys.argv]
    launcher = ("import subprocess, sys, time; time.sleep(2.5); "
                "subprocess.Popen(sys.argv[1:], cwd=%r)" % str(ROOT))
    flags = 0
    if os.name == "nt":
        # ohne Konsole gestartet (pythonw) → auch der Neustart ohne Konsolenfenster
        hidden = Path(sys.executable).name.lower() == "pythonw.exe"
        flags = getattr(subprocess, "CREATE_NO_WINDOW" if hidden else "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen([sys.executable, "-c", launcher, *args], cwd=ROOT, creationflags=flags)
    threading.Timer(0.8, lambda: os._exit(0)).start()
