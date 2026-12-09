"""Update-Center: WAI-Checkpoint-Versionen, Python-Pakete und Programm-Version."""
from __future__ import annotations

import subprocess
import sys
import threading
from importlib import metadata

import requests

from . import civitai
from pathlib import Path

from .config import app_version, load_config
from .models import autov1, list_checkpoints, remember_family, sha256_cached

PACKAGES = ["diffusers", "transformers", "accelerate", "peft", "compel", "safetensors",
            "huggingface_hub", "onnxruntime-gpu", "fastapi", "uvicorn", "gguf", "ultralytics", "pywebview", "torch"]
PY_OK = ((3, 10), (3, 12))  # unterstützte Python-Versionen (torch/CUDA-Pakete gibt es nicht für jede)
NO_AUTO_UPGRADE = {"torch"}  # torch hängt an der CUDA-Version – nur manuell aktualisieren

_pip_state = {"running": False, "log": "", "package": None}


def _parse(v: str):
    out = []
    for part in v.replace("+", ".").split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out)


def _match(v: dict, local: list[dict], sha_ok: bool) -> dict | None:
    by_name = next((c for c in local if Path(c["name"]).name.lower() == v["file"].lower()), None)
    if by_name:
        return by_name
    size = int(round(v.get("sizeKB", 0) * 1024))
    for c in local:
        if size and abs(c["size"] - size) <= 1024 and v.get("autov1") and autov1(Path(c["path"])) == v["autov1"]:
            # gleiche Größe + AutoV1 ist bei NoobAI nicht eindeutig -> dann voller SHA256
            if sha_ok and v.get("sha256"):
                if sha256_cached(Path(c["path"])) == v["sha256"]:
                    return c
                continue
            return c
    return None


def checkpoint_status(family: str = "wai") -> dict:
    local = list_checkpoints()
    current = load_config().get("checkpoint")
    versions = civitai.model_versions(family)
    for v in versions:
        # mehrdeutig = mehrere Versionen mit gleicher Größe + AutoV1
        twins = [w for w in versions if w is not v and w.get("autov1") == v.get("autov1")
                 and abs(w.get("sizeKB", 0) - v.get("sizeKB", 0)) < 1]
        match = _match(v, local, sha_ok=bool(twins))
        v["installed"] = match is not None
        v["local_name"] = match["name"] if match else None
        v["active"] = bool(match and match["name"] == current)
        if match:
            remember_family(Path(match["path"]), family)
    branches = {}
    for v in versions:
        branches.setdefault(v["branch"], v)  # erste = neueste je Zweig
    updates = []
    for b, newest in branches.items():
        have = any(v["installed"] for v in versions if v["branch"] == b)
        if not newest["installed"] and (have or (family == "wai" and b == "main")):
            updates.append(newest)
    latest = versions[0] if versions else None
    return {
        "family": family,
        "versions": versions,
        "latest": latest,
        "branches": {b: v["id"] for b, v in branches.items()},
        "updates": [u["id"] for u in updates],
        "installed_files": [c["name"] for c in local],
        "update_available": bool(updates),
        "current": current,
    }


def package_status() -> list[dict]:
    out = []
    for pkg in PACKAGES:
        try:
            inst = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            inst = None
        latest = None
        try:
            r = requests.get(f"https://pypi.org/pypi/{pkg}/json", timeout=10)
            if r.ok:
                latest = r.json()["info"]["version"]
        except Exception:
            pass
        out.append({"name": pkg, "installed": inst, "latest": latest,
                    "outdated": bool(inst and latest and _parse(latest) > _parse(inst)),
                    "auto": pkg not in NO_AUTO_UPGRADE})
    return out


def pip_upgrade(pkg: str) -> bool:
    if _pip_state["running"] or pkg not in PACKAGES or pkg in NO_AUTO_UPGRADE:
        return False
    _pip_state.update(running=True, log="", package=pkg)

    def run():
        try:
            proc = subprocess.Popen([sys.executable, "-m", "pip", "install", "-U", pkg],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                _pip_state["log"] += line
            proc.wait()
            _pip_state["log"] += ("\n✔ Fertig – bitte Programm neu starten." if proc.returncode == 0
                                  else f"\n✘ pip beendet mit Code {proc.returncode}")
        finally:
            _pip_state["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return True


def _requirements() -> list[tuple[str, str | None]]:
    import re
    req = Path(__file__).resolve().parent.parent / "requirements.txt"
    out = []
    for line in req.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        line, _, marker = line.partition(";")
        if marker.strip() and not _marker_ok(marker.strip()):
            continue  # Zeile gilt nicht für diese Python-Version (z. B. diffusers 0.43+ erst ab 3.11)
        m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(?:>=\s*([\d.]+))?", line.strip())
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def _marker_ok(marker: str) -> bool:
    try:
        try:
            from packaging.markers import Marker
        except ImportError:
            from pip._vendor.packaging.markers import Marker
        return Marker(marker).evaluate()
    except Exception:  # noqa: BLE001
        return True


def python_info() -> dict:
    """Python-Version und welche Pakete aus requirements.txt fehlen oder zu alt sind (ohne Internet)."""
    v = sys.version_info
    problems = []
    for name, need in _requirements():
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            problems.append({"name": name, "need": need, "have": None})
            continue
        if need and _parse(have) < _parse(need):
            problems.append({"name": name, "need": need, "have": have})
    torch_v = cuda = None
    try:
        torch_v = metadata.version("torch")
        import torch
        cuda = torch.version.cuda if torch.cuda.is_available() else None
    except Exception:  # noqa: BLE001
        pass
    return {"python": f"{v.major}.{v.minor}.{v.micro}", "python_ok": PY_OK[0] <= (v.major, v.minor) <= PY_OK[1],
            "python_video_ok": (v.major, v.minor) >= (3, 11),
            "python_range": "3.10 – 3.12", "problems": problems, "torch": torch_v, "cuda": cuda}


def pip_requirements() -> bool:
    """Alle Pakete aus requirements.txt installieren bzw. auf die Mindestversion bringen.
    Bewusst ohne -U für alles: nur Fehlendes/zu Altes – so bleibt eine funktionierende Installation stabil."""
    if _pip_state["running"]:
        return False
    req = Path(__file__).resolve().parent.parent / "requirements.txt"
    _pip_state.update(running=True, log="", package="requirements")

    def run():
        try:
            proc = subprocess.Popen([sys.executable, "-m", "pip", "install", "-r", str(req)],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                _pip_state["log"] += line
            proc.wait()
            _pip_state["log"] += ("\n✔ Fertig – bitte Programm neu starten." if proc.returncode == 0
                                  else f"\n✘ pip beendet mit Code {proc.returncode}")
        except Exception as e:  # noqa: BLE001
            _pip_state["log"] += f"\n✘ {e}"
        finally:
            _pip_state["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return True


def pip_state() -> dict:
    return dict(_pip_state)


def app_status() -> dict:
    cur = app_version()
    url = load_config().get("app_update_url")
    res = {"current": cur, "latest": None, "update_available": False, "url": url}
    if url:
        try:
            r = requests.get(url, timeout=10)
            latest = r.json().get("version")
            res["latest"] = latest
            res["update_available"] = bool(latest and _parse(latest) > _parse(cur))
        except Exception as e:
            res["error"] = str(e)
    return res
