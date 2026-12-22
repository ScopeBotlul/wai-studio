"""Merkliste (🔖) für LoRAs von Civitai: eine Liste für PC und Handy, in data/merkliste.json.

Ein Eintrag ist das Modell, wie es civitai.normalize_model liefert, dazu _video (Video-LoRA) und _added (Zeit in ms)."""
from __future__ import annotations

import threading
import time

from . import config

MAX = 500
_lock = threading.RLock()
_list: list[dict] | None = None  # nach dem ersten Lesen im Speicher


def _ok(m) -> bool:
    return isinstance(m, dict) and type(m.get("id")) is int and isinstance(m.get("versions"), list) and bool(m["versions"])


def load() -> list[dict]:
    """Alle Einträge, zuletzt Gemerktes zuerst."""
    global _list
    with _lock:
        if _list is None:
            data = config.read_json(config.MARKS_FILE, [])
            _list = [m for m in data if _ok(m)] if isinstance(data, list) else []
        return list(_list)


def _save(entries: list[dict]):
    global _list
    config.MARKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.write_json(config.MARKS_FILE, entries)
    _list = entries


def ids() -> set[int]:
    return {m["id"] for m in load()}


def get(mid: int) -> dict | None:
    return next((m for m in load() if m["id"] == mid), None)


def add(m: dict, video: bool = False):
    if not _ok(m):
        raise ValueError("Diese LoRA lässt sich nicht merken.")
    with _lock:
        rest = [x for x in load() if x["id"] != m["id"]]
        if len(rest) >= MAX:
            raise ValueError(f"Die Merkliste ist voll ({MAX}). Bitte erst ein paar LoRAs entfernen.")
        _save([{**m, "_video": bool(video), "_added": int(time.time() * 1000)}, *rest])


def remove(mid: int):
    with _lock:
        rest = [x for x in load() if x["id"] != mid]
        if len(rest) < len(load()):
            _save(rest)


def merge(items):
    """Liste aus dem Browser übernehmen (bis 1.6.4 lag sie dort). Was hier schon steht, bleibt."""
    with _lock:
        have = ids()
        new = {m["id"]: m for m in items if _ok(m) and m["id"] not in have} if isinstance(items, list) else {}
        if new:
            _save(sorted([*load(), *new.values()], key=lambda m: -_time(m)))


def _time(m: dict) -> float:
    t = m.get("_added")
    return t if isinstance(t, (int, float)) else 0
