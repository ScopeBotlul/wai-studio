"""Programm-Updates von GitHub.

Quelle: config "github_repo" (z. B. "name/wai-studio"). Geprüft wird zuerst das neueste GitHub-Release
(Tag + Änderungsnotizen), sonst version.json im Hauptzweig. Beim Installieren wird das Archiv geladen, in
backup/.staging entpackt und geprüft, der aktuelle Stand gesichert (backup/) und nur Programmdateien ersetzt –
config.json, models/, outputs/, .venv/ bleiben unberührt. Haben sich die Python-Pakete geändert, wird
requirements.txt nachinstalliert. version.json kommt zuletzt; geht unterwegs etwas schief, wird die Sicherung
automatisch zurückgespielt.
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

KEEP = {"config.json", "models", "outputs", ".venv", ".venv-new", ".venv-old", "venv", "backup", ".git", "logs", "data",
        "__pycache__", "_python_wechsel.bat"}  # niemals überschreiben
ALLOW = {"models/tagger/tags_de.json"}  # gehört trotz models/ zum Programm (deutsches Tag-Wörterbuch)
PRUNE = ("app", "web")  # nur hier werden Dateien gelöscht, die es im neuen Stand nicht mehr gibt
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
            shutil.copytree(p, dst / p.name, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        else:
            shutil.copy2(p, dst / p.name)
    for rel in ALLOW:
        if (ROOT / rel).is_file():
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst / rel)
    # nur die letzten 3 Sicherungen behalten (.staging ist der Zwischenordner des laufenden Updates)
    olds = sorted((p for p in (ROOT / "backup").iterdir() if not p.name.startswith(".")), key=lambda x: x.stat().st_mtime)
    for o in olds[:-3]:
        shutil.rmtree(o, ignore_errors=True)
    return dst


def _rel_files(base: Path) -> set[str]:
    """Programmdateien unter base (relativ, mit „/“) – ohne Nutzerdaten (KEEP) und Caches."""
    out = set()
    for p in base.rglob("*"):
        rel = p.relative_to(base).as_posix()
        if not p.is_file() or "__pycache__" in p.parts or (rel.split("/")[0] in KEEP and rel not in ALLOW):
            continue
        out.add(rel)
    return out


def _restore(b: Path):
    """Gesicherten Stand zurückspielen; Dateien, die erst das Update in app/ bzw. web/ angelegt hat, entfernen."""
    old = _rel_files(b)
    for d in PRUNE:
        if (ROOT / d).is_dir() and (b / d).is_dir():
            for rel in _rel_files(ROOT / d):
                if f"{d}/{rel}" not in old:
                    (ROOT / d / rel).unlink(missing_ok=True)
    for rel in old:
        dst = ROOT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(b / rel, dst)


def _pip(req: Path):
    """requirements.txt nachinstallieren; Fehler → Ausnahme (dann wird der alte Stand wiederhergestellt)."""
    p = subprocess.run([sys.executable, "-m", "pip", "install", "--progress-bar", "off", "-r", str(req)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        _log("pip-Ausgabe:\n" + (p.stdout or "")[-1500:] + (p.stderr or "")[-1500:])
        raise RuntimeError(f"Paket-Installation fehlgeschlagen (pip-Code {p.returncode}).")


def _install(info: dict):
    stage = ROOT / "backup" / ".staging"
    b = None
    try:
        _log(f"Lade Version {info['latest']} von github.com/{info['repo']} …")
        r = requests.get(info["zip"], headers={"User-Agent": HEAD["User-Agent"]}, timeout=120)
        r.raise_for_status()
        # 1. Entpacken in einen Zwischenordner und prüfen – am Programm selbst ändert sich dabei noch nichts
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            z.extractall(stage)
        tops = [p for p in stage.iterdir() if p.is_dir()]
        src = tops[0] if len(tops) == 1 else stage
        if not (src / "app" / "server.py").is_file():
            raise RuntimeError("Das Archiv sieht nicht nach WAI Studio aus (app/server.py fehlt).")
        try:
            json.loads((src / "version.json").read_text(encoding="utf-8-sig"))["version"]
        except Exception:  # noqa: BLE001
            raise RuntimeError("Das Archiv enthält keine gültige version.json.") from None
        files = _rel_files(src)
        for rel in files:  # Syntaxfehler im neuen Stand → gar nicht erst installieren
            if rel.endswith(".py"):
                try:
                    compile((src / rel).read_bytes(), rel, "exec")
                except SyntaxError as e:
                    raise RuntimeError(f"Der neue Stand ist fehlerhaft ({e}), es wurde nichts geändert.") from None
        # 2. Sicherung, dann Dateien ersetzen – version.json zuletzt, damit ein halbes Update nicht als fertig gilt
        old_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        b = _backup()
        _log(f"Sicherung des alten Stands: backup/{b.name}")
        for rel in sorted(files - {"version.json"}):
            dst = ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / rel, dst)
            if os.name != "nt" and rel.endswith((".command", ".sh")):  # Mac: Startdatei muss ausführbar bleiben
                dst.chmod(0o755)
        gone = 0
        for d in PRUNE:  # Dateien, die es im neuen Stand nicht mehr gibt (nur Programmordner, nie Nutzerdaten)
            if (ROOT / d).is_dir() and (src / d).is_dir():
                for rel in _rel_files(ROOT / d):
                    if f"{d}/{rel}" not in files:
                        (ROOT / d / rel).unlink()
                        gone += 1
        _log(f"{len(files)} Dateien aktualisiert" + (f", {gone} entfernt." if gone else "."))
        new_req = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
        if new_req.strip() != old_req.strip():
            _log("Python-Pakete haben sich geändert – installiere nach (kann ein paar Minuten dauern) …")
            _pip(ROOT / "requirements.txt")
            _log("Pakete aktualisiert.")
        shutil.copyfile(src / "version.json", ROOT / "version.json")
        _log(f"Fertig – Version {info['latest']} ist installiert. Bitte WAI Studio neu starten.")
        _state["restart"] = True
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if b is not None:
            try:
                _restore(b)
                msg += " – der alte Stand wurde wiederhergestellt."
            except Exception as e2:  # noqa: BLE001
                msg += f" – Wiederherstellen fehlgeschlagen ({e2}). Sicherung liegt in backup/{b.name}."
        _state["error"] = msg
        _log("Fehler: " + msg)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        _state["running"] = False
        _state["done"] = True


def install() -> dict:
    if _state.get("running"):
        return state()
    if (ROOT / ".git").exists():
        raise RuntimeError("Dieser Ordner ist eine Entwickler-Kopie (git). Bitte mit „git pull“ aktualisieren, "
                           "nicht über das Update-Center.")
    info = check()
    if info.get("error"):
        raise RuntimeError(info["error"])
    if not info.get("update_available"):
        raise RuntimeError("Kein Update verfügbar.")
    _state.update(running=True, log=[], done=False, error=None, restart=False)
    threading.Thread(target=_install, args=(info,), daemon=True).start()
    return state()


def restart():
    """Startet das Programm neu. Unter dem App-Fenster: nur den Server mit dem Neustart-Code beenden – das Fenster
    startet ihn neu und lädt die Seite. Im Browser-Modus: Prozess mit denselben Argumenten neu starten."""
    if os.environ.get("WAI_HOST") == "1":
        # Code gibt das Fenster vor (75). Fenster älterer Versionen setzen ihn nicht und erwarten 3.
        code = int(os.environ.get("WAI_RESTART_CODE") or 3)
        threading.Timer(0.8, lambda: os._exit(code)).start()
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
