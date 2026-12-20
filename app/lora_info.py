"""Ermittelt automatisch den Aktivierungs-Prompt einer LoRA.

Quellen (kombiniert):
  1. Civitai – Trigger-Wörter der Version (auch für fremde Dateien: Erkennung per SHA256-Hash)
  2. Trainings-Metadaten in der Datei (kohya `ss_tag_frequency`): Tags, die in (fast) allen
     Trainingsbildern vorkamen = Aktivierung bzw. typisches Aussehen; Trainings-Unterordner = Outfit-Varianten
  3. Prompts der Civitai-Beispielbilder (Fallback)
Trigger-Wörter erkennt man daran, dass sie keine echten Danbooru-Tags sind (Abgleich mit der Tagger-Tagliste).
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path

import requests

from .config import LORA_DIR, MODELS_DIR, TAGGER_DIR, load_config
from .models import header

META_CACHE = MODELS_DIR / "lora_meta"
META_CACHE.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "WAI-Studio/1.0"}

GENERIC = {
    "1girl", "1boy", "1other", "2girls", "2boys", "solo", "solo focus", "multiple girls", "multiple boys",
    "anime screencap", "screencap", "official art", "simple background", "white background", "grey background",
    "transparent background", "highres", "absurdres", "lowres", "monochrome", "greyscale", "comic", "sketch",
    "multiple views", "reference sheet", "realistic", "photorealistic", "3d", "english text", "text",
    "signature", "watermark", "artist name", "twitter username", "border", "letterboxed", "fake screenshot",
    "masterpiece", "best quality", "amazing quality", "high quality", "very aesthetic", "aesthetic", "newest",
    "looking at viewer", "upper body", "full body", "cowboy shot", "portrait", "close-up", "standing",
    "closed mouth", "open mouth", "smile", "blush", "outdoors", "indoors", "day", "night", "blurry",
    "blurry background", "depth of field", "score_9", "score_8_up", "score_7_up", "source_anime",
}
QUALITY_RE = re.compile(r"^(score_\d|source_|rating_|masterpiece|best quality|amazing quality|very aesthetic|absurdres|highres|newest|year \d)")

_vocab: set[str] | None = None
_vocab_lock = threading.Lock()
_bulk = {"running": False, "done": 0, "total": 0, "current": None}


def norm(tag: str) -> str:
    return tag.strip().lower().replace("_", " ").replace("\\(", "(").replace("\\)", ")")


def vocab() -> set[str]:
    """Danbooru-Tagliste (vom WD14-Tagger, ~300 KB, wird bei Bedarf geladen)."""
    global _vocab
    with _vocab_lock:
        if _vocab is None:
            _vocab = set()
            try:
                from huggingface_hub import hf_hub_download
                f = hf_hub_download("SmilingWolf/wd-vit-tagger-v3", "selected_tags.csv", local_dir=TAGGER_DIR)
                with open(f, encoding="utf-8") as fh:
                    _vocab = {norm(r["name"]) for r in csv.DictReader(fh)}
            except Exception as e:
                print("Tagliste nicht verfügbar:", e)
        return _vocab


_chars: list[str] | None = None


def character_tags() -> list[str]:
    """Danbooru-Figurennamen (Kategorie 4 der Tagliste) – für die Prompt-Sortierung."""
    global _chars
    if _chars is None:
        vocab()
        f = TAGGER_DIR / "selected_tags.csv"
        _chars = []
        if f.exists():
            with open(f, encoding="utf-8") as fh:
                _chars = [norm(r["name"]) for r in csv.DictReader(fh) if r.get("category") == "4"]
    return _chars


def is_custom(tag: str) -> bool:
    """True für erfundene Trigger-Wörter (kein bekannter Danbooru-Tag)."""
    t = norm(tag)
    v = vocab()
    if not t or GENERIC.__contains__(t):
        return False
    if v and (t in v or t.rstrip("s") in v or t + "s" in v):
        return False
    # Trigger sind Kunstwörter ("frierencasual") oder Figur-Tags mit Serie ("rossi (arknights)"),
    # keine beschreibenden Mehrwort-Tags wie "pink cropped jacket"
    return (" " not in t and len(t) >= 4) or bool(re.search(r"\(.+\)", t))


JUNK_TRIGGER = re.compile(r"^(see|check|read)( the)? (description|desc|notes?|below|details)|^(no|none|n/?a|not needed|no trigger( words?)?|trigger( words?)?|description)$", re.I)


def split_tags(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in text or "":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch in ",\n" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    tags = []
    for t in out:
        t = re.sub(r"<lora:[^>]*>", "", t).strip().strip(".").strip()
        t = re.sub(r"\s+", " ", t)
        if t and t not in tags:
            tags.append(t)
    return tags


# ------------------------------------------------------------------ Metadaten-Speicher
def _cache_file(p: Path, size: int | None = None) -> Path:
    safe = re.sub(r"[^\w\-.]", "_", p.stem)[:80]
    return META_CACHE / f"{safe}_{p.stat().st_size if size is None else size}.json"


_OWN: dict = {}  # Pfad → liegt in models/loras? (resolve() ist unter Windows teuer – bei Tausenden LoRAs spürbar)


def _is_own(p: Path) -> bool:
    k = str(p)
    hit = _OWN.get(k)
    if hit is None:
        root = str(LORA_DIR).rstrip("\\/").lower()
        low = k.lower()
        if low.startswith(root) and low[len(root):len(root) + 1] in ("\\", "/"):
            hit = True  # liegt direkt darunter – kein Auflösen nötig
        else:
            try:
                hit = LORA_DIR.resolve() in p.resolve().parents  # z. B. Verknüpfungen
            except OSError:
                hit = False
        if len(_OWN) > 50000:
            _OWN.clear()
        _OWN[k] = hit
    return hit


def meta_file(p: Path) -> Path:
    """Eigene LoRAs: Datei daneben. Eingebundene Ordner werden nie verändert -> Cache."""
    return p.with_suffix(".civitai.json") if _is_own(p) else _cache_file(p)


def load_meta(p: Path) -> dict:
    # zuerst die Datei, in die auch gespeichert wird (bei eingebundenen Ordnern der Cache)
    for f in (meta_file(p), p.with_suffix(".civitai.json"), _cache_file(p)):
        if f.exists():
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {}


GEN = 0  # zählt jede Änderung an LoRA-Infos/-Dateien hoch – die fertige LoRA-Liste (Server) gilt dann nicht mehr


def touch() -> None:
    global GEN
    GEN += 1


def save_meta(p: Path, meta: dict):
    meta_file(p).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    touch()


def preview_path(p: Path) -> Path:
    return p.with_suffix(".preview.jpg") if _is_own(p) else _cache_file(p).with_suffix(".preview.jpg")


# ------------------------------------------------------------------ Quellen
def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _civitai_get(path: str, params=None):
    cfg = load_config()
    base = (cfg.get("civitai_base_url") or "https://civitai.red").rstrip("/")
    h = dict(UA)
    if cfg.get("civitai_api_key"):
        h["Authorization"] = f"Bearer {cfg['civitai_api_key']}"
    r = requests.get(f"{base}/api/v1/{path}", params=params, headers=h, timeout=25)
    return r.json() if r.ok else None


KIND_BY_TAG = [("character", "charakter"), ("style", "stil"), ("clothing", "kleidung"), ("poses", "pose"),
               ("pose", "pose"), ("background", "ort"), ("objects", "kleidung"), ("concept", "sonstiges")]


def civitai_lookup(p: Path, meta: dict) -> dict:
    """Ergänzt fehlende Civitai-Infos per Hash (Name, Version, Trigger, Vorschau, Art)."""
    if not meta.get("versionId"):
        meta.setdefault("sha256", sha256(p))
        v = _civitai_get(f"model-versions/by-hash/{meta['sha256']}")
        if v and v.get("id"):
            meta.update({"modelId": v.get("modelId"), "modelName": (v.get("model") or {}).get("name"),
                         "versionId": v["id"], "versionName": v.get("name"), "baseModel": v.get("baseModel"),
                         "trainedWords": v.get("trainedWords") or []})
            img = next((i for i in v.get("images", []) if (i.get("nsfwLevel") or 1) <= 1 and i.get("type") == "image"), None)
            if img:
                meta["preview"] = re.sub(r"/width=\d+/", "/width=450/", img["url"])
        else:
            meta["civitai"] = "nicht gefunden"
    if meta.get("modelId") and "modelTags" not in meta:
        m = _civitai_get(f"models/{meta['modelId']}")
        meta["modelTags"] = (m or {}).get("tags", [])
    pv = preview_path(p)
    if meta.get("preview") and not pv.exists() and not p.with_suffix(".preview.png").exists():
        try:
            r = requests.get(meta["preview"], headers=UA, timeout=25)
            if r.ok and r.headers.get("content-type", "").startswith("image"):
                pv.write_bytes(r.content)
        except Exception:
            pass
    return meta


def kohya_analysis(p: Path) -> dict | None:
    _, m = header(p)
    raw = m.get("ss_tag_frequency")
    if not raw:
        return None
    try:
        freq = json.loads(raw)
    except Exception:
        return None
    dirs, raw = [], {}
    for d, tags in freq.items():
        if not tags:
            continue
        for t in tags:  # trainierte Schreibweise merken (z. B. „hinoki_deep_voice“ mit Unterstrichen)
            if norm(t):
                raw.setdefault(norm(t), t.strip())
        tags = {norm(t): c for t, c in tags.items() if norm(t)}
        if not tags:  # nur leere/ungültige Tags in diesem Ordner
            continue
        n = max(tags.values())
        dirs.append((re.sub(r"^\d+_", "", d).replace("_", " ").strip() or d, n, tags))
    if not dirs:
        return None
    total = sum(n for _, n, _ in dirs)
    glob = Counter()
    for _, _, tags in dirs:
        glob.update(tags)
    g = {t: c / total for t, c in glob.items()}

    core = [t for t, f in sorted(g.items(), key=lambda x: -x[1]) if f >= 0.75 and t not in GENERIC and not QUALITY_RE.match(t)]
    variants = []
    if len(dirs) > 1:
        for name, n, tags in sorted(dirs, key=lambda x: -x[1]):
            if n < 3:
                continue
            vt = [t for t, c in sorted(tags.items(), key=lambda x: -x[1])
                  if c / n >= 0.8 and t not in core and t not in GENERIC and not QUALITY_RE.match(t)][:15]
            trig = [t for t in vt if is_custom(t)]
            if trig or vt:
                key = tuple(trig) or tuple(vt[:4])
                if not any((tuple(v["trigger"]) or tuple(v["tags"][:4])) == key for v in variants):
                    variants.append({"name": name, "trigger": trig, "tags": [t for t in vt if t not in trig]})
    v = vocab()
    known = lambda t: bool(v) and (t in v or t.rstrip("s") in v or t + "s" in v)  # noqa: E731
    # Trigger: Kunstwort – oder ein Tag in (fast) jedem Bild, den keine Tagliste kennt, auch aus mehreren Wörtern
    # („hinoki_deep_voice“ in 291 von 291 Bildern)
    trigger = [t for t in core if is_custom(t) or (g[t] >= 0.9 and v and not known(t))]
    # Trigger, die nur in Varianten vorkommen, aber insgesamt häufig sind (z. B. 60 %)
    trigger += [t for t, f in g.items() if f >= 0.5 and is_custom(t) and t not in trigger
                and not any(t in v["trigger"] for v in variants)]
    person = max(g.get("1girl", 0), g.get("1boy", 0), g.get("solo", 0))
    return {"trigger": [raw.get(t, t) for t in trigger], "core": [t for t in core if t not in trigger][:25],
            "variants": [v for v in variants if v["trigger"] or len(variants) > 1][:8],
            "images": total, "output_name": m.get("ss_output_name"), "person": person}


def example_prompts(version_id: int) -> list[str]:
    data = _civitai_get("images", {"modelVersionId": version_id, "limit": 40, "nsfw": "None"}) or {}
    tags_per = []
    for it in data.get("items", []):
        prompt = (it.get("meta") or {}).get("prompt") if isinstance(it.get("meta"), dict) else None
        if prompt:
            tags_per.append({norm(t) for t in split_tags(prompt)})
    if len(tags_per) < 3:
        return []
    c = Counter(t for s in tags_per for t in s)
    return [t for t, n in c.most_common(40) if n / len(tags_per) >= 0.4 and t not in GENERIC
            and not QUALITY_RE.match(t) and not re.search(r"\(.*:\s*[\d.]+\)|^\d", t)][:20]


_NOQ_RE = re.compile(r"(remove|without|no|don'?t use|avoid|delete|quitar|sin)\W+[^.\n]{0,40}(high[\s_-]*quality|quality\s*tags|masterpiece|best\s*quality)", re.I)


def creator_hints(version_id: int, file_stem: str = "") -> dict:
    """Empfehlungen des Erstellers: übliches Gewicht (aus seinen Beispielbildern) und Hinweistext."""
    hints: dict = {"weight": None, "note": "", "no_quality": False}
    v = _civitai_get(f"model-versions/{version_id}") or {}
    clean = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()
    vdesc = clean(v.get("description"))
    mdesc = clean((_civitai_get(f"models/{v['modelId']}") or {}).get("description")) if v.get("modelId") else ""
    txt = (vdesc + " · " + mdesc).strip(" ·")
    hints["note"] = txt[:500]
    hints["no_quality"] = bool(_NOQ_RE.search(txt))
    m = re.search(r"(?:weight|strength|gewicht)\s*[:=]?\s*(?:of\s*)?([0-2](?:[.,]\d+)?)", txt, re.I)
    weights = []
    stems = {s.lower() for s in (file_stem, *(f["name"].rsplit(".", 1)[0] for f in v.get("files", []) if f.get("name")))} - {""}
    for it in v.get("images", []):  # Beispielbilder des Erstellers (mit Generierungsdaten)
        me = it.get("meta") if isinstance(it.get("meta"), dict) else {}
        for r in me.get("resources") or []:
            if r.get("type") == "lora" and str(r.get("name", "")).lower() in stems and isinstance(r.get("weight"), (int, float)):
                weights.append(float(r["weight"]))
                break
        else:
            for name, w in re.findall(r"<lora:([^:>]+):([\d.]+)", me.get("prompt") or ""):
                if name.lower() in stems:
                    weights.append(float(w))
                    break
    if len(weights) >= 2:
        weights.sort()
        hints["weight"] = round(weights[len(weights) // 2], 2)
    elif m:
        hints["weight"] = float(m.group(1).replace(",", "."))
    if hints["weight"] is not None:
        hints["weight"] = min(1.6, max(0.2, hints["weight"]))
    return hints


def ensure_hints(p: Path, meta: dict, refresh: bool = False) -> dict:
    if meta.get("versionId") and ("hints" not in meta or refresh):
        try:
            meta["hints"] = creator_hints(int(meta["versionId"]), p.stem)
            save_meta(p, meta)
        except Exception as e:
            print("Ersteller-Hinweise nicht geladen:", e)
    return meta


def _kind(meta: dict, k: dict | None = None) -> str:
    tags = [t.lower() for t in meta.get("modelTags") or []]
    for key, kind in KIND_BY_TAG:
        if key in tags:
            return kind
    if any(is_custom(t) for t in meta.get("trainedWords", [])[:1]):
        return "charakter"
    # ohne Civitai-Angaben: eigener Trigger und die Trainingsbilder zeigen fast immer eine einzelne Figur → Charakter
    if not meta.get("trainedWords") and k and k.get("trigger") and k.get("person", 0) >= 0.8:
        return "charakter"
    return "sonstiges"


def analyze(p: Path, refresh: bool = False, online: bool = True) -> dict:
    meta = load_meta(p)
    if meta.get("activation") and not refresh:
        return meta
    sources = []
    if online:
        try:
            meta = civitai_lookup(p, meta)
        except Exception as e:
            print("Civitai-Abfrage fehlgeschlagen:", e)

    trigger, core, variants = [], [], []
    # 1) Civitai-Trigger-Wörter: jede Gruppe = eine Variante
    # Platzhalter wie „see description“ sind keine Trigger
    groups = [[t for t in split_tags(w) if not JUNK_TRIGGER.match(t.strip())] for w in meta.get("trainedWords") or [] if w and w.strip(" ,")]
    groups = [g for g in groups if g]
    if groups:
        sources.append("Civitai-Trigger-Wörter")
        if len(groups) == 1:
            g = groups[0]
            trig = [t for t in g if is_custom(t)] or g[:1]
            trigger, core = trig, [t for t in g if t not in trig]
        else:
            common = [t for t in groups[0] if all(t in g for g in groups[1:])]
            trigger = [t for t in common if is_custom(t)] or common[:1]
            for i, g in enumerate(groups):
                rest = [t for t in g if t not in trigger]
                variants.append({"name": f"Variante {i + 1}", "trigger": [t for t in rest if is_custom(t)],
                                 "tags": [t for t in rest if not is_custom(t)]})

    # 2) Trainingsdaten aus der Datei
    k = kohya_analysis(p)
    if k:
        sources.append(f"Trainingsdaten ({k['images']} Bilder)")
        if not trigger:
            trigger = k["trigger"]
        core += [t for t in k["core"] if norm(t) not in {norm(x) for x in core + trigger}]
        if k["variants"] and any(v["trigger"] for v in k["variants"]):
            # benannte Varianten aus den Trainingsordnern bevorzugen, Civitai-Tags dazumischen
            civ = {norm(t): v for v in variants for t in v["trigger"]}
            for kv in k["variants"]:
                for t in list(kv["trigger"]):
                    cv = civ.get(norm(t))
                    if cv:
                        kv["trigger"] = [x if norm(x) != norm(t) else next(c for c in cv["trigger"] if norm(c) == norm(t))
                                         for x in kv["trigger"]]
                        kv["tags"] += [x for x in cv["tags"] if norm(x) not in {norm(y) for y in kv["tags"]}]
            variants = [v for v in k["variants"] if v["trigger"]]
        elif not variants:
            variants = k["variants"]
    # Varianten ohne eigenen Trigger und mit kaum Inhalt sind keine echten Outfits
    variants = [v for v in variants if v["trigger"] or len(v["tags"]) >= 3]

    # 3) Beispielbilder (nur wenn sonst wenig bekannt ist)
    if online and meta.get("versionId") and len(trigger) + len(core) < 3:
        ex = example_prompts(meta["versionId"])
        if ex:
            sources.append("Civitai-Beispielbilder")
            for t in ex:
                if is_custom(t) and not trigger:
                    trigger.append(t)
                elif norm(t) not in {norm(x) for x in core + trigger}:
                    core.append(t)

    meta["activation"] = {"trigger": trigger, "core": core[:25], "variants": variants,
                          "kind": _kind(meta, k), "sources": sources, "analyzed": time.time(),
                          "edited": False}
    meta.setdefault("modelName", (k or {}).get("output_name") or p.stem)
    save_meta(p, meta)
    if online:
        ensure_hints(p, meta, refresh=refresh)
    return meta


def set_activation(p: Path, trigger: list[str], core: list[str]):
    meta = load_meta(p)
    act = meta.get("activation") or {"variants": [], "sources": [], "kind": "sonstiges"}
    act.update(trigger=trigger, core=core, edited=True)
    meta["activation"] = act
    save_meta(p, meta)
    return meta


# ------------------------------------------------------------------ Alle analysieren (Hintergrund)
def analyze_all(paths: list[Path]):
    if _bulk["running"]:
        return False
    todo = [p for p in paths if not load_meta(p).get("activation")]
    _bulk.update(running=True, done=0, total=len(todo), current=None)

    def run():
        try:
            for p in todo:
                _bulk["current"] = p.name
                try:
                    analyze(p)
                except Exception as e:
                    print("Analyse fehlgeschlagen:", p, e)
                _bulk["done"] += 1
        finally:
            _bulk.update(running=False, current=None)

    threading.Thread(target=run, daemon=True).start()
    return True


def bulk_state() -> dict:
    return dict(_bulk)


# ------------------------------------------------------------------ Updates installierter LoRAs
_upd = {"running": False, "done": 0, "total": 0, "current": None, "last": 0.0}
UPD_STATE = META_CACHE / "_updates.json"


def _version_info(v: dict, model: dict) -> dict:
    files = [f for f in v.get("files", []) if f.get("name", "").endswith(".safetensors")]
    f = next((f for f in files if f.get("primary")), files[0]) if files else {}
    img = next((i for i in v.get("images", []) if (i.get("nsfwLevel") or 1) <= 1 and i.get("type") == "image"), None)
    return {"versionId": v["id"], "versionName": v.get("name"), "baseModel": v.get("baseModel"),
            "published": v.get("publishedAt") or v.get("createdAt"), "file": f.get("name"),
            "sizeKB": f.get("sizeKB", 0), "downloadUrl": f.get("downloadUrl") or v.get("downloadUrl"),
            "trainedWords": v.get("trainedWords") or [], "modelName": model.get("name"),
            "modelTags": model.get("tags", []), "creator": (model.get("creator") or {}).get("username"),
            "preview": re.sub(r"/width=\d+/", "/width=450/", img["url"]) if img else None}


def check_updates(paths: list[Path]) -> bool:
    """Sucht im Hintergrund nach neueren, WAI-kompatiblen Versionen installierter LoRAs."""
    if _upd["running"]:
        return False
    from .civitai import compatible_bases
    bases = compatible_bases(load_config().get("include_noobai"))
    by_model: dict[int, list[Path]] = {}
    for p in paths:
        mid = load_meta(p).get("modelId")
        if mid:
            by_model.setdefault(int(mid), []).append(p)
    _upd.update(running=True, done=0, total=len(by_model), current=None)

    def run():
        try:
            for mid, ps in by_model.items():
                _upd["current"] = load_meta(ps[0]).get("modelName") or ps[0].stem
                try:
                    m = _civitai_get(f"models/{mid}")
                    if m:
                        vs = [v for v in m.get("modelVersions", []) if v.get("baseModel") in bases
                              and any(f.get("name", "").endswith(".safetensors") for f in v.get("files", []))]
                        order = [v["id"] for v in m.get("modelVersions", [])]  # neueste zuerst
                        mine = {int(load_meta(p).get("versionId") or 0) for p in ps}
                        newest = vs[0] if vs else None
                        best = min((order.index(i) for i in mine if i in order), default=None)
                        upd = None
                        if newest and newest["id"] not in mine and (best is None or order.index(newest["id"]) < best):
                            upd = _version_info(newest, m)
                        for p in ps:
                            meta = load_meta(p)
                            meta["update"], meta["update_checked"] = upd, time.time()
                            save_meta(p, meta)
                except Exception as e:
                    print("Update-Prüfung fehlgeschlagen:", mid, e)
                _upd["done"] += 1
        finally:
            _upd.update(running=False, current=None, last=time.time())
            UPD_STATE.write_text(json.dumps({"last": _upd["last"]}), encoding="utf-8")

    threading.Thread(target=run, daemon=True).start()
    return True


def updates_state() -> dict:
    if not _upd["last"] and UPD_STATE.exists():
        try:
            _upd["last"] = json.loads(UPD_STATE.read_text(encoding="utf-8")).get("last", 0)
        except Exception:
            pass
    return dict(_upd)
