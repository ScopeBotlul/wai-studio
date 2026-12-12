"""Galerie: Such-Index über die eingebetteten Parameter, Favoriten und Sammlungen."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

from .config import COMIC_DIR, OUTPUT_DIR, read_json, write_json

INDEX_FILE = OUTPUT_DIR / ".gallery_index.json"
STATE_FILE = OUTPUT_DIR / ".gallery.json"
_lock = threading.Lock()
_index: dict[str, dict] | None = None
_cache: dict[str, tuple[float, list]] = {}  # Ordner -> (Zeit, Ergebnis von refresh)
CACHE_SECONDS = 4  # die Galerie fragt alle 2,5 s nach – nicht jedes Mal den ganzen Ordnerbaum durchsuchen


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
        _index = read_json(INDEX_FILE, None, backup=False)  # nur ein Zwischenspeicher – wird neu aufgebaut
        if not isinstance(_index, dict):
            _index = {}
    return _index


def _save_index():
    write_json(INDEX_FILE, _load_index())


def invalidate():
    """Nach Änderungen an den Dateien (Speichern, Löschen): nächste Abfrage liest den Ordner neu."""
    _cache.clear()


def refresh(folder: str) -> list[tuple[Path, dict]]:
    """Aktualisiert den Index für neue/geänderte Bilder und liefert (Pfad, Eintrag)."""
    with _lock:
        hit = _cache.get(folder)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return list(hit[1])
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
            _save_index()
        _cache[folder] = (time.monotonic(), out)
        return list(out)


def forget(rel: str):
    with _lock:
        _cache.clear()
        _load_index().pop(rel, None)
        st = state()
        st["favorites"] = [x for x in st["favorites"] if x != rel]
        for c in st["collections"].values():
            if rel in c:
                c.remove(rel)
        st["covers"] = {k: v for k, v in st["covers"].items() if v != rel}
        _save_state(st)


# ------------------------------------------------------------------ Favoriten & Sammlungen
def state() -> dict:
    st = read_json(STATE_FILE, {})
    if not isinstance(st, dict):
        st = {}
    st.setdefault("favorites", [])
    st.setdefault("collections", {})
    st.setdefault("covers", {})
    return st


def _save_state(st: dict):
    write_json(STATE_FILE, st, indent=1)


def set_favorite(paths: list[str], on: bool):
    with _lock:
        st = state()
        fav = [x for x in st["favorites"] if x not in paths]
        st["favorites"] = fav + (paths if on else [])
        _save_state(st)
        return st


def clean_name(name: str, strict: bool = False) -> str:
    """Album-Pfad normalisieren: „Anime / Frieren“ → „Anime/Frieren“ (/ trennt Ober- und Unteralben)."""
    parts = [p.strip()[:60] for p in str(name or "").replace("\\", "/").split("/")]
    parts = [p for p in parts if p]
    if strict and len(parts) > MAX_DEPTH:  # nur beim Anlegen – alte, tiefere Alben bleiben öffnen- und löschbar
        raise ValueError("Unteralben können keine weiteren Unteralben enthalten – nur Hauptalben.")
    return "/".join(parts)


MAX_DEPTH = 2  # Hauptalbum → Unteralbum, nicht tiefer


def _subtree(name: str, keys) -> list[str]:
    """Das Album selbst und alle seine Unteralben."""
    return [k for k in keys if k == name or k.startswith(name + "/")]


def _ensure_parents(cols: dict, name: str):
    parts = name.split("/")
    for i in range(1, len(parts)):
        cols.setdefault("/".join(parts[:i]), [])


def edit_collection(name: str, add: list[str] = (), remove: list[str] = (), delete: bool = False, rename: str = "",
                    cover: str | None = None):
    name = clean_name(name)
    if not name:
        raise ValueError("Name des Albums fehlt")
    with _lock:
        st = state()
        cols, covers = st["collections"], st["covers"]
        if delete:  # samt Unteralben – die Bilder selbst bleiben
            for k in _subtree(name, list(cols)):
                cols.pop(k, None)
                covers.pop(k, None)
        else:
            if name not in cols:
                clean_name(name, strict=True)
            _ensure_parents(cols, name)
            c = cols.setdefault(name, [])
            c += [p for p in add if p not in c]
            if remove:  # aus dem Album und seinen Unteralben, sonst bliebe das Bild in der Ansicht
                for k in _subtree(name, list(cols)):
                    cols[k] = [p for p in cols[k] if p not in remove]
                    if covers.get(k) in remove:
                        covers.pop(k, None)
            if cover is not None:
                if cover and not any(cover in cols[k] for k in _subtree(name, cols)):
                    cols[name].append(cover)
                covers[name] = cover
            new = clean_name(rename, strict=True) if rename else ""
            if new and new != name:
                if new.startswith(name + "/"):
                    raise ValueError("Ein Album kann nicht in sein eigenes Unteralbum verschoben werden.")
                if new in cols:
                    raise ValueError(f"Ein Album „{new}“ gibt es schon.")
                if any((new + k[len(name):]).count("/") >= MAX_DEPTH for k in _subtree(name, cols)):
                    raise ValueError("Ein Album mit Unteralben kann nur auf der obersten Ebene liegen.")
                _ensure_parents(cols, new)
                old_parent, new_parent = name.rpartition("/")[0], new.rpartition("/")[0]
                if old_parent and old_parent != new_parent and old_parent in cols:
                    # Album zieht aus seinem Hauptalbum aus: seine Bilder mitnehmen, sonst stünden sie dort als „Unsortiert“
                    moved = {p for k in _subtree(name, cols) for p in cols[k]}
                    cols[old_parent] = [p for p in cols[old_parent] if p not in moved]
                    if covers.get(old_parent) in moved:
                        covers.pop(old_parent, None)
                for k in _subtree(name, list(cols)):
                    nk = new + k[len(name):]
                    cols[nk] = cols.pop(k)
                    if k in covers:
                        covers[nk] = covers.pop(k)
        _save_state(st)
        return st


# ------------------------------------------------------------------ Abfrage
def query(folder="", q="", fav=False, collection="", lora="", date_from="", date_to="", sort="new",
          offset=0, limit=60, mode="") -> dict:
    items = refresh(folder)
    st = state()
    favs = set(st["favorites"])
    cols = dict(st["collections"])
    for k in list(cols):  # Oberalben, die nur als Pfad vorkommen (z. B. von Hand bearbeitete Datei)
        _ensure_parents(cols, k)
    in_any = {p for v in cols.values() for p in v}
    if collection == "__none":  # Bilder ohne Album
        col = None
    elif collection.startswith("__own:"):  # „Unsortiert“: Bilder des Albums, die in keinem seiner Unteralben liegen
        nm = clean_name(collection[6:])
        col = set(cols.get(nm, [])) - {p for k in _subtree(nm, cols) if k != nm for p in cols[k]}
    elif collection:  # Album samt Unteralben
        collection = clean_name(collection)
        col = {p for k in _subtree(collection, cols) for p in cols[k]}
    else:
        col = None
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
        if collection == "__none" and rel in in_any:
            continue
        if lora and lora not in e.get("loras", []):
            continue
        if mode and e.get("mode", "") != mode:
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
    mt = {_rel(p): e["mtime"] for p, e in items}
    albums = []
    ent = {_rel(p): e for p, e in items}
    for k in cols:
        have = list(dict.fromkeys(r for sk in _subtree(k, cols) for r in cols[sk] if r in mt))
        cov = st["covers"].get(k)
        if cov not in mt:
            own = [r for r in cols[k] if r in mt]
            cov = max(own or have, key=mt.get) if have else None
        in_sub = {r for sk in _subtree(k, cols) if sk != k for r in cols[sk]}
        unsorted = [r for r in dict.fromkeys(cols[k]) if r in mt and r not in in_sub]
        # Vorschau für „Unsortiert“ nur aus Bildern, die wirklich noch unsortiert sind
        own_cov = st["covers"].get(k) if st["covers"].get(k) in unsorted else (max(unsorted, key=mt.get) if unsorted else None)
        albums.append({"name": k, "n": len(have), "own": len(unsorted),
                       "own_cover": "/thumb/" + own_cov if own_cov else None, "own_cover_nsfw": bool(own_cov) and _nsfw_entry(ent[own_cov]),
                       "subs": sum(1 for x in cols if x.startswith(k + "/") and "/" not in x[len(k) + 1:]), "cover": "/thumb/" + cov if cov else None,
                       "cover_nsfw": bool(cov) and _nsfw_entry(ent[cov]),
                       "last": max((mt[r] for r in have), default=0)})
    albums.sort(key=lambda a: a["name"].lower())
    return {"total": len(res), "loras": loras, "collections": {a["name"]: a["n"] for a in albums}, "albums": albums,
            "favorites": len(favs), "all": len(items), "no_album": sum(1 for p, _ in items if _rel(p) not in in_any),
            "items": [{"url": "/outputs/" + rel, "thumb": "/thumb/" + rel, "path": rel, "fav": rel in favs,
                       "seed": e.get("seed"), "w": e.get("w"), "h": e.get("h"), "mode": e.get("mode", ""),
                       "loras": [Path(l).stem for l in e.get("loras", []) if l], "nsfw": _nsfw_entry(e),
                       "cols": [k for k, v in cols.items() if rel in v],
                       "day": datetime.fromtimestamp(e["mtime"]).strftime("%Y-%m-%d"),
                       "time": datetime.fromtimestamp(e["mtime"]).strftime("%d.%m.%Y %H:%M")}
                      for p, e, rel in res[offset:offset + limit]]}


# ------------------------------------------------------------------ 18+-Erkennung am Bild (WD14-Tagger)
_rater: threading.Thread | None = None
_rate_error: str | None = None


def _nsfw_entry(e: dict) -> bool:
    return e.get("rating") in ("questionable", "explicit") or is_nsfw(e.get("prompt", ""))


def nsfw_status(folder: str = "") -> dict:
    """Startet bei Bedarf die Prüfung noch nicht bewerteter Bilder und liefert den Stand."""
    global _rater
    items = refresh(folder)
    pending = [(p, e) for p, e in items if "rating" not in e]
    if pending and (_rater is None or not _rater.is_alive()) and not _rate_error:
        _rater = threading.Thread(target=_rate, args=(pending,), daemon=True)
        _rater.start()
    return {"pending": len(pending), "error": _rate_error,
            "nsfw": [_rel(p) for p, e in items if _nsfw_entry(e)]}


def _rate(pending: list):
    global _rate_error
    from .tagger import tag_image
    done = 0
    for p, e in pending:
        try:
            with Image.open(p) as im:
                im.thumbnail((640, 640))
                r = tag_image(im)["rating"]
        except ImportError as ex:
            _rate_error = f"Bild-Tagger nicht verfügbar: {ex}"
            break
        except Exception as ex:
            print("18+-Prüfung fehlgeschlagen:", p.name, ex)
            r = None
        with _lock:
            e["rating"] = r
            done += 1
            if done % 20 == 0:
                _save_index()
    with _lock:
        _save_index()
    try:  # Tagger-Modell nicht dauerhaft im Speicher lassen
        from . import tagger
        tagger.release()
    except Exception:  # noqa: BLE001
        pass


def is_nsfw(prompt: str) -> bool:
    """18+-Bild? Gleiche Begriffsliste wie der Tag-Filter (rating-Tags zählen mit)."""
    from .tags import _NSFW
    for t in prompt.lower().replace("\n", ",").split(","):
        t = re.sub(r":\s*[\d.]+$", "", t.strip().strip("()[]")).strip().replace(" ", "_")
        if t in ("rating:explicit", "rating_explicit", "explicit", "rating:questionable", "rating_questionable", "nsfw") \
                or (t and _NSFW.search(t)):
            return True
    return False
