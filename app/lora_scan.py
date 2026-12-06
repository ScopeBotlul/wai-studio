"""PC nach kompatiblen LoRAs und Modellen (Checkpoints wie WAI/NoobAI) durchsuchen.

Läuft alle Laufwerke ab, liest von jeder .safetensors-Datei nur den Header (wenige KB) und prüft:
LoRA (nicht Checkpoint/VAE/…), SDXL-Architektur, Familie (WAI/Illustrious, NoobAI, Pony, SDXL).
Ergebnis nach Ordnern gruppiert – Ordner lassen sich einbinden (extra_lora_dirs) oder die Dateien kopieren.
"""
from __future__ import annotations

import os
import re
import shutil
import string
import threading
import time
from pathlib import Path

from . import models
from .config import CHECKPOINT_DIR, LORA_DIR, load_config, save_config

SKIP_NAMES = {
    "windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information",
    "$windows.~bt", "$windows.~ws", "recovery", "perflogs", "msocache", "node_modules", ".git", "__pycache__",
    "site-packages", ".venv", "venv", "temp", "tmp", "cache", ".cache", "inetcache", "packages", "winsxs",
    "steamapps", "windowsapps", "onedrivetemp",
}
LORA_KEYS = ("lora_", "lora.", ".lora_down", ".lora_up", "lora_a", "lora_b", "hada_", "lokr_", ".oft_", "loha")
MIN_SIZE, MAX_SIZE = 1_000_000, 2_500_000_000
CKPT_MIN, CKPT_MAX = 3_000_000_000, 16_000_000_000   # SDXL-Checkpoints: ~6,5 GB (fp16) bis ~13 GB (fp32)

_lock = threading.Lock()
_state: dict = {"running": False}


def _known_dirs(kind: str = "lora") -> list[Path]:
    return [d.resolve() for d in (models.lora_dirs() if kind == "lora" else models.checkpoint_dirs())]


def _inside(p: Path, dirs: list[Path]) -> bool:
    return any(p == d or d in p.parents for d in dirs)


def _drives() -> list[Path]:
    if os.name != "nt":
        return [Path.home()]
    return [Path(f"{c}:\\") for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]


def _check(p: Path, size: int) -> dict | None:
    try:
        keys, meta = models.header(p)
    except Exception:
        return None
    low = [k.lower() for k in keys[:4000]]
    if not any(any(m in k for m in LORA_KEYS) for k in low):
        return None  # Checkpoint, VAE, Embedding, ControlNet …
    arch = models.lora_arch(p)
    if arch not in ("SDXL", "unbekannt"):
        return {"name": p.name, "size_mb": round(size / 1e6), "arch": arch, "family": None, "ok": False}
    try:
        fam = models.lora_family(p, None, p.stem)
    except Exception:
        fam = "unbekannt"
    if fam in ("unbekannt", "sdxl"):  # Dateiname verrät es oft: „…_illustrious_v2“, „…-IL“, „…_noobai“
        s = p.stem.lower()
        if "noob" in s:
            fam = "noobai"
        elif re.search(r"illu|(^|[-_ .])(il|ilxl|wai)([-_ .\d]|$)", s):
            fam = "wai"
        elif "pony" in s or re.search(r"(^|[-_ ])pdxl([-_ .\d]|$)", s):
            fam = "pony"
    return {"name": p.name, "size_mb": round(size / 1e6), "arch": arch, "family": fam,
            "ok": fam in ("wai", "beide", "noobai", "sdxl", "unbekannt")}


def _check_ckpt(p: Path, size: int) -> dict | None:
    """SDXL-Checkpoint? Familie (WAI/NoobAI/…) aus Name und Header."""
    try:
        arch = models.checkpoint_arch(p)
    except Exception:
        return None
    if arch == "andere" or arch == "defekt" or arch == "unbekannt":
        return None  # Flux, Wan, VAE, Upscaler …
    if arch != "SDXL":
        return {"name": p.name, "size_mb": round(size / 1e6), "arch": arch, "family": None, "ok": False, "kind": "ckpt"}
    try:
        info = models.checkpoint_info(p)
    except Exception:
        info = {"family": "andere", "vpred": False}
    s = p.stem.lower()
    fam = info["family"]
    if fam == "andere" and "pony" in s:
        fam = "pony"
    return {"name": p.name, "size_mb": round(size / 1e6), "arch": arch, "family": fam, "vpred": info.get("vpred"),
            "ok": True, "kind": "ckpt"}


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/") + os.sep


def _walk(root: Path, known: dict, have: set, folders: dict, flock: threading.Lock):
    st = _state
    stack = [str(root)]
    while stack and not st.get("cancel"):
        d = stack.pop()
        st["current"] = d
        st["dirs"] += 1
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        hit = False
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    n = e.name.lower()
                    if n in SKIP_NAMES or n.startswith(("$", ".")):
                        continue
                    np = _norm(e.path)
                    if all(any(np.startswith(k) for k in ks) for ks in known.values()):
                        continue  # für LoRAs und Modelle schon eingebunden
                    stack.append(e.path)
                elif e.name.lower().endswith((".safetensors", ".ckpt")):
                    size = e.stat().st_size
                    here = _norm(d)
                    if MIN_SIZE <= size <= MAX_SIZE and e.name.lower().endswith(".safetensors") \
                            and not any(here.startswith(k) for k in known["lora"]):
                        info = _check(Path(e.path), size)
                        if info:
                            info["kind"] = "lora"
                    elif CKPT_MIN <= size <= CKPT_MAX and e.name.lower().endswith(".safetensors") \
                            and not any(here.startswith(k) for k in known["ckpt"]):
                        info = _check_ckpt(Path(e.path), size)
                    else:
                        continue
                    st["files"] += 1
                    if not info:
                        continue
                    info["dup"] = (info["kind"], e.name.lower(), size) in have  # liegt schon in der Sammlung
                    if info["dup"]:
                        info["ok"] = False
                    with flock:
                        folders.setdefault((d, info["kind"]), {"folder": d, "kind": info["kind"], "files": []})["files"].append(info)
                        st["found"] += info["ok"]
                    hit = True
            except OSError:
                continue
        if hit:
            with flock:
                st["folders"] = sorted(
                    ({**f, "ok": sum(x["ok"] for x in f["files"]), "dups": sum(x["dup"] for x in f["files"]),
                      "other": sum(not x["ok"] and not x["dup"] for x in f["files"])}
                     for f in folders.values()), key=lambda f: (f["kind"] != "ckpt", -f["ok"], f["folder"].lower()))


def _run():
    st = _state
    known = {k: [_norm(str(d)) for d in _known_dirs(k)] for k in ("lora", "ckpt")}
    have = set()
    for l in models.list_loras():
        try:
            have.add(("lora", l["path"].name.lower(), l["path"].stat().st_size))
        except OSError:
            pass
    for c in models.list_checkpoints():
        have.add(("ckpt", Path(c["path"]).name.lower(), c["size"]))
    folders: dict[str, dict] = {}
    flock = threading.Lock()
    try:
        # jedes Laufwerk in einem eigenen Thread – Platten arbeiten parallel
        ts = [threading.Thread(target=_walk, args=(d, known, have, folders, flock), daemon=True) for d in _drives()]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    except Exception as e:  # noqa: BLE001
        st["error"] = str(e)
    finally:
        st["running"] = False
        st["current"] = ""
        st["seconds"] = round(time.time() - st["started"])


def start() -> dict:
    with _lock:
        if _state.get("running"):
            return status()
        _state.clear()
        _state.update(running=True, cancel=False, dirs=0, files=0, found=0, folders=[], current="", error=None,
                      started=time.time(), seconds=0,
                      known=[str(d) for d in _known_dirs()] + [str(d) for d in _known_dirs("ckpt")])
        threading.Thread(target=_run, daemon=True, name="lora-scan").start()
    return status()


def cancel():
    _state["cancel"] = True


def status() -> dict:
    s = {k: v for k, v in _state.items() if k != "cancel"}
    if s.get("running"):
        s["seconds"] = round(time.time() - s["started"])
    return s


def add(folders: list[str], mode: str = "link", kind: str = "lora") -> dict:
    """mode=link: Ordner einbinden (keine Kopie) – Dateien werden direkt von dort geladen.
    mode=copy: kompatible LoRAs nach models/loras kopieren (nur LoRAs; Modelle werden immer eingebunden)."""
    found = {f["folder"]: f for f in _state.get("folders", []) if f.get("kind", "lora") == kind}
    chosen = [f for f in folders if f in found]
    if not chosen:
        raise ValueError("Keine Ordner gewählt.")
    if mode == "copy" and kind == "lora":
        n = 0
        for f in chosen:
            for x in found[f]["files"]:
                if not x["ok"]:
                    continue
                src = Path(f) / x["name"]
                dst = LORA_DIR / x["name"]
                if dst.exists():
                    continue
                shutil.copy2(src, dst)
                for side in (".civitai.json", ".preview.png", ".preview.jpg", ".json", ".txt"):
                    s2 = src.with_name(src.stem + side)
                    if s2.exists() and not (LORA_DIR / s2.name).exists():
                        shutil.copy2(s2, LORA_DIR / s2.name)
                n += 1
        return {"copied": n}
    key, own = ("extra_lora_dirs", LORA_DIR) if kind == "lora" else ("extra_checkpoint_dirs", CHECKPOINT_DIR)
    cfg = load_config()
    have = [Path(d).resolve() for d in cfg.get(key, [])]
    # übergeordnete Ordner zuerst; Unterordner eines eingebundenen Ordners sind schon dabei (rekursiv)
    new = []
    for f in sorted(chosen, key=len):
        p = Path(f).resolve()
        if _inside(p, have + [Path(x) for x in new] + [own.resolve()]):
            continue
        new.append(str(p))
    save_config({key: [*cfg.get(key, []), *new]})
    for f in chosen:  # aus der Trefferliste nehmen
        _state["folders"] = [x for x in _state.get("folders", []) if not (x["folder"] == f and x.get("kind", "lora") == kind)]
    return {"linked": new}
