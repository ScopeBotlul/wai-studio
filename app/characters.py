"""Charakter-Bibliothek: gespeicherte Figuren (Prompt-Felder, LoRAs, Referenzbilder, Seed)."""
from __future__ import annotations

import base64
import json
import re
import time
import uuid

from .config import MODELS_DIR, OUTPUT_DIR

CHAR_DIR = MODELS_DIR / "characters"
CHAR_DIR.mkdir(parents=True, exist_ok=True)


def _file(cid: str):
    if not re.fullmatch(r"[a-f0-9]{12}", cid or ""):
        raise ValueError("Ungültige Charakter-ID")
    return CHAR_DIR / f"{cid}.json"


def list_all() -> list[dict]:
    out = []
    for f in CHAR_DIR.glob("*.json"):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        c["thumb"] = f"/char-thumb/{c['id']}?v={int(c.get('updated', 0))}" if (CHAR_DIR / f"{c['id']}.jpg").exists() else None
        c["ip_count"] = len(c.get("ip") or [])
        c.pop("ip", None)  # Referenzbilder erst beim Einsetzen laden
        out.append(c)
    return sorted(out, key=lambda c: c.get("name", "").lower())


def get(cid: str) -> dict:
    c = json.loads(_file(cid).read_text(encoding="utf-8"))
    if (CHAR_DIR / f"{cid}.jpg").exists():
        c["thumb"] = f"/char-thumb/{cid}?v={int(c.get('updated', 0))}"
    return c


def save(data: dict) -> dict:
    cid = data.get("id") or uuid.uuid4().hex[:12]
    f = _file(cid)
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    c = {**old, **{k: data[k] for k in ("name", "fields", "loras", "ip", "ipVariant", "ipScale", "seed", "notes",
                                          "negative") if k in data}}
    c["id"], c["updated"] = cid, time.time()
    c.setdefault("created", c["updated"])
    c["name"] = (c.get("name") or "Neuer Charakter").strip()[:60]
    thumb = data.get("thumb_image")
    if thumb:
        _write_thumb(cid, thumb)
    f.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    return get(cid)


def _write_thumb(cid: str, src: str):
    """src: data:-URL oder /outputs/…-Pfad eines Bildes."""
    from PIL import Image
    import io
    if src.startswith("data:"):
        im = Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1])))
    elif src.startswith("/outputs/"):
        p = (OUTPUT_DIR / src[len("/outputs/"):].split("?")[0]).resolve()
        if OUTPUT_DIR.resolve() not in p.parents:
            raise ValueError("Ungültiger Pfad")
        im = Image.open(p)
    else:
        return
    im = im.convert("RGB")
    # quadratischer Ausschnitt aus dem oberen Bildbereich (Gesicht)
    s = min(im.size)
    left = (im.width - s) // 2
    top = 0 if im.height > im.width else (im.height - s) // 2
    im = im.crop((left, top, left + s, top + s)).resize((320, 320), Image.LANCZOS)
    im.save(CHAR_DIR / f"{cid}.jpg", quality=88)


def delete(cid: str):
    _file(cid).unlink(missing_ok=True)
    (CHAR_DIR / f"{cid}.jpg").unlink(missing_ok=True)


def thumb_path(cid: str):
    _file(cid)
    return CHAR_DIR / f"{cid}.jpg"
