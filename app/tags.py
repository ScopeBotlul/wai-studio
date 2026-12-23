"""Tag-Autovervollständigung: Danbooru-Tags mit Häufigkeit (+ Aliase) und Trigger installierter LoRAs."""
from __future__ import annotations

import csv
import re
import threading
import time

import requests

from .config import TAGGER_DIR

BIG_URL = "https://raw.githubusercontent.com/DominikDoom/a1111-sd-webui-tagcomplete/main/tags/danbooru.csv"
BIG_FILE = TAGGER_DIR / "danbooru.csv"
CAT = {0: "general", 1: "artist", 3: "copyright", 4: "character", 5: "meta", 9: "rating"}

_tags: list[tuple[str, int, int, str]] | None = None  # (name, Kategorie, Anzahl, Alias-Text)
_lock = threading.Lock()
_lora_cache = {"t": 0.0, "items": []}


def _load() -> list:
    global _tags
    with _lock:
        if _tags is not None:
            return _tags
        rows: list = []
        if not BIG_FILE.exists():
            try:
                r = requests.get(BIG_URL, timeout=30, headers={"User-Agent": "WAI-Studio/1.0"})
                if r.ok and r.text.count("\n") > 10000:
                    BIG_FILE.write_text(r.text, encoding="utf-8")
            except Exception as e:
                print("Große Tagliste nicht geladen:", e)
        if BIG_FILE.exists():
            with open(BIG_FILE, encoding="utf-8") as fh:
                for row in csv.reader(fh):
                    if len(row) >= 3 and row[2].isdigit() and int(row[2]) >= 20:
                        rows.append((row[0], int(row[1] or 0), int(row[2]), (row[3] if len(row) > 3 else "").lower()))
        if not rows:  # Fallback: Tagliste des WD14-Taggers
            from .lora_info import vocab
            vocab()
            f = TAGGER_DIR / "selected_tags.csv"
            if f.exists():
                with open(f, encoding="utf-8") as fh:
                    rows = [(r["name"], int(r["category"]), int(r["count"]), "") for r in csv.DictReader(fh)
                            if r["category"] != "9"]
        rows.sort(key=lambda r: -r[2])
        _tags = rows
        return _tags


def _triggers_of(path) -> list[tuple[str, str]]:
    from . import lora_info
    meta = lora_info.load_meta(path)
    a = meta.get("activation") or {}
    title = meta.get("modelName") or path.stem
    return [(t, title) for t in a.get("trigger", []) + [t for v in a.get("variants", []) for t in v.get("trigger", [])]]


def _lora_triggers() -> list[tuple[str, str]]:
    if time.time() - _lora_cache["t"] > 60:
        from . import models
        items = []
        for l in models.list_loras():
            if l["arch"] not in ("SDXL", "unbekannt"):
                continue
            items += _triggers_of(l["path"])
        _lora_cache.update(t=time.time(), items=items)
    return _lora_cache["items"]


_NSFW = re.compile(r"(^|_)(sex|cunnilingus|fellatio|paizuri|penis|pussy|vagina|clitoris|nipples?|areolae|cum|ejaculation|"
                   r"masturbation|rape|anus|anal|orgasm|erection|testicles|bukkake|handjob|footjob|ahegao|"
                   r"missionary|doggystyle|cowgirl_position|nude|naked|pubic|sex_toy|dildo|vibrator|bondage|"
                   r"tentacle_sex|hentai|nsfw|condom|after_sex|spread_pussy|cameltoe|topless|bottomless|penetration|"
                   r"anilingus|irrumatio|deepthroat|creampie|gangbang|threesome|groping|lactation|futanari|"
                   r"fingering|cunt|breast_grab|breast_sucking|oral|rimjob|69|fisting|urethra|ass_grab)(_|$)")


_cat_map: dict[str, int] | None = None


def categories(names: list[str]) -> dict[str, str]:
    """Danbooru-Kategorie je Tag (general/artist/copyright/character/meta) – fürs Sortieren unbekannter Tags."""
    global _cat_map
    if _cat_map is None:
        _cat_map = {n.lower(): c for n, c, _cnt, _a in _load()}
        for n, c, _cnt, alias in _load():  # Aliase ("hatsune_miku_(vocaloid)" ...) zeigen auf dieselbe Kategorie
            for a in filter(None, alias.split(",")):
                _cat_map.setdefault(a.strip(), c)
    out = {}
    for t in names[:300]:
        key = re.sub(r"\\([()])", r"\1", str(t)).strip().lower().replace(" ", "_")
        if key in _cat_map:
            out[t] = CAT.get(_cat_map[key], "general")
    return out


def search(q: str, limit: int = 14, loras: list[str] | None = None) -> list[dict]:
    """Vorschläge beim Tippen. loras: Dateinamen der LoRAs im Prompt – nur deren Trigger werden vorgeschlagen."""
    q = q.strip().lower().replace("\\(", "(").replace("\\)", ")")
    if len(q) < 2:
        return []
    from .config import load_config
    sfw = not load_config().get("show_nsfw")
    qu = q.replace(" ", "_")
    out, seen = [], set()

    def add(name, cat, count, alias=None, lora=None):
        key = name.lower().replace(" ", "_")
        if key in seen:
            return
        seen.add(key)
        out.append({"tag": name if lora else (name.replace("_", " ") if len(name) > 3 else name),
                    "cat": "lora" if lora else CAT.get(cat, "general"), "count": count, "alias": alias, "lora": lora})

    from . import models
    paths = filter(None, (models.find_lora(n) for n in (loras or [])[:30] if n))
    for t, title in (x for p in paths for x in _triggers_of(p)):
        if len(out) < 3 and (t.lower().startswith(q) or q in t.lower()):
            add(t, 0, 0, lora=title)
    tags = _load()
    # 1) Präfix- und Alias-Treffer (nach Häufigkeit)  2) Treffer am Wortanfang
    later = []
    word = re.compile(r"(^|_)" + re.escape(qu))
    key = "," + qu
    for name, cat, cnt, alias in tags:
        if sfw and _NSFW.search(name):
            continue
        if name.startswith(qu):
            add(name, cat, cnt)
        elif alias and ("," + alias).find(key) >= 0:
            a = next((a for a in alias.split(",") if a.startswith(qu)), None)
            add(name, cat, cnt, alias=a.replace("_", " ") if a else None)
        elif len(later) < limit and word.search(name):
            later.append((name, cat, cnt))
        if len(out) >= limit:
            return _with_german(q, out, limit)
    for name, cat, cnt in later:
        add(name, cat, cnt)
    return _with_german(q, out, limit)


def _with_german(q: str, out: list, limit: int) -> list:
    """Deutsche Begriffe mitsuchen ("rote ha" -> red hair) und jedem Treffer die deutsche Bedeutung anhängen."""
    try:
        from . import translate
        from .config import load_config
        sfw = not load_config().get("show_nsfw")
        cnt = translate._counts()
        have = {o["tag"].lower().replace("_", " ") for o in out}
        de_hits = []
        for tag, de in translate.search_de(q, 8):
            if tag.lower() in have or (sfw and _NSFW.search(tag.replace(" ", "_"))):
                continue
            de_hits.append({"tag": tag, "cat": categories([tag]).get(tag, "general"), "count": cnt.get(tag, 0), "alias": None, "lora": None, "de": de})
        loras = [o for o in out if o.get("lora")]
        rest = sorted([o for o in out if not o.get("lora")] + de_hits, key=lambda o: -(o["count"] or 0)) if de_hits else \
            [o for o in out if not o.get("lora")]
        out = (loras + rest)[:limit]
        for o in out:
            if not o.get("de") and not o.get("lora"):
                o["de"] = translate.german_of(o["tag"])
    except Exception as e:
        print("Deutsche Tag-Suche:", e)
    return out[:limit]
