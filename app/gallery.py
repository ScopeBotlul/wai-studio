"""Galerie: Such-Index über die eingebetteten Parameter, Favoriten und Sammlungen."""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from PIL import Image

from .config import COMIC_DIR, OUTPUT_DIR

INDEX_FILE = OUTPUT_DIR / ".gallery_index.json"
STATE_FILE = OUTPUT_DIR / ".gallery.json"
_lock = threading.Lock()
_index: dict[str, dict] | None = None


def _rel(p: Path) -> str:
    return p.relative_to(OUTPUT_DIR).as_posix()


def _read_entry(p: Path) -> dict:
    e = {"mtime": p.stat().st_mtime, "prompt": "", "loras": [], "seed": None, "mode": "", "model": "", "w": 0, "h": 0}
    try:
        with Image.open(p) as im:  # liest nur die Kopf-Chunks, nicht die Pixel
            e["w"], e["h"] = im.size
            info = im.info or {}
        meta = json.loads(info["wai_params"]) if "wai_params" in info else None
        if meta:
            e.update(prompt=meta.get("prompt", ""), seed=meta.get("seed"), mode=meta.get("mode", ""),
                     model=meta.get("checkpoint") or "", loras=[l.get("name", "") for l in meta.get("loras") or []])
        elif info.get("parameters"):
            par = info["parameters"]
            e["prompt"] = par.split("\nNegative prompt:")[0]
            for part in par.rsplit("\n", 1)[-1].split(", "):
                if part.startswith("Seed: "):
                    e["seed"] = int(part[6:]) if part[6:].isdigit() else None
    except Exception:
        pass
    return e


def _files(folder: str) -> list[Path]:
    base = COMIC_DIR if folder == "comics" else OUTPUT_DIR
    # Ordner mit „_“ (ungespeicherte Bilder, Comic-Panels) gehören nicht in die Galerie
    return [p for p in base.rglob("*.png") if (folder == "comics" or COMIC_DIR not in p.parents)
            and ".thumbs" not in p.parts and not p.name.startswith("_upload_")
            and not any(x.startswith("_") for x in p.relative_to(base).parts[:-1])]


def _load_index() -> dict:
    global _index
    if _index is None:
        try:
            _index = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except Exception:
            _index = {}
    return _index


def refresh(folder: str) -> list[tuple[Path, dict]]:
    """Aktualisiert den Index für neue/geänderte Bilder und liefert (Pfad, Eintrag)."""
    with _lock:
        idx = _load_index()
        out, changed = [], False
        for p in _files(folder):
            rel = _rel(p)
            e = idx.get(rel)
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if not e or e.get("mtime") != mt:
                e = idx[rel] = _read_entry(p)
                changed = True
            out.append((p, e))
        if changed:
            INDEX_FILE.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        return out


def forget(rel: str):
    with _lock:
        _load_index().pop(rel, None)
        st = state()
        st["favorites"] = [x for x in st["favorites"] if x != rel]
        for c in st["collections"].values():
            if rel in c:
                c.remove(rel)
        _save_state(st)


# ------------------------------------------------------------------ Favoriten & Sammlungen
def state() -> dict:
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        st = {}
    st.setdefault("favorites", [])
    st.setdefault("collections", {})
    return st


def _save_state(st: dict):
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def set_favorite(paths: list[str], on: bool):
    with _lock:
        st = state()
        fav = [x for x in st["favorites"] if x not in paths]
        st["favorites"] = fav + (paths if on else [])
        _save_state(st)
        return st


def edit_collection(name: str, add: list[str] = (), remove: list[str] = (), delete: bool = False, rename: str = ""):
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError("Name der Sammlung fehlt")
    with _lock:
        st = state()
        cols = st["collections"]
        if delete:
            cols.pop(name, None)
        else:
            c = cols.setdefault(name, [])
            c += [p for p in add if p not in c]
            cols[name] = [p for p in c if p not in remove]
            if rename and rename.strip() and rename.strip() != name:
                cols[rename.strip()[:60]] = cols.pop(name)
        _save_state(st)
        return st


# ------------------------------------------------------------------ Abfrage
def query(folder="", q="", fav=False, collection="", lora="", date_from="", date_to="", sort="new",
          offset=0, limit=60) -> dict:
    items = refresh(folder)
    st = state()
    favs = set(st["favorites"])
    col = set(st["collections"].get(collection, [])) if collection else None
    terms = [t.strip().lower() for t in q.replace(",", " ").split() if t.strip()]
    d0 = datetime.strptime(date_from, "%Y-%m-%d").timestamp() if date_from else None
    d1 = datetime.strptime(date_to, "%Y-%m-%d").timestamp() + 86400 if date_to else None
    res = []
    for p, e in items:
        rel = _rel(p)
        if fav and rel not in favs:
            continue
        if col is not None and rel not in col:
            continue
        if lora and lora not in e.get("loras", []):
            continue
        if d0 and e["mtime"] < d0 or d1 and e["mtime"] >= d1:
            continue
        if terms:
            hay = f"{e.get('prompt', '')} {e.get('seed', '')} {p.name} {e.get('model', '')} {' '.join(e.get('loras', []))}".lower()
            if not all(t in hay for t in terms):
                continue
        res.append((p, e, rel))
    res.sort(key=lambda x: x[1]["mtime"], reverse=sort != "old")
    loras = sorted({l for _, e in items for l in e.get("loras", []) if l})
    return {"total": len(res), "loras": loras, "collections": {k: len(v) for k, v in st["collections"].items()},
            "favorites": len(favs),
            "items": [{"url": "/outputs/" + rel, "thumb": "/thumb/" + rel, "path": rel, "fav": rel in favs,
                       "seed": e.get("seed"), "w": e.get("w"), "h": e.get("h"),
                       "cols": [k for k, v in st["collections"].items() if rel in v],
                       "time": datetime.fromtimestamp(e["mtime"]).strftime("%d.%m.%Y %H:%M")}
                      for p, e, rel in res[offset:offset + limit]]}
