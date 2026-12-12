"""Bild → Danbooru-Tags (WD14-Tagger v3, ONNX). Ideal, um Prompts aus Bildern zu gewinnen."""
from __future__ import annotations

import csv
import gc
import threading

from PIL import Image

from .config import TAGGER_DIR

REPO = "SmilingWolf/wd-vit-tagger-v3"
_session = None
_tags: list[tuple[str, int]] = []
_lock = threading.Lock()
_timer: threading.Timer | None = None
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher


def _load():
    global _session, _tags
    if _session is not None:
        return
    import onnxruntime as ort
    from huggingface_hub import hf_hub_download
    model = hf_hub_download(REPO, "model.onnx", local_dir=TAGGER_DIR)
    tags = hf_hub_download(REPO, "selected_tags.csv", local_dir=TAGGER_DIR)
    # Nur CPU: läuft oft parallel zur Generierung (18+-Prüfung der Galerie, Trainings-Beschriftung) und soll der
    # Grafikkarte keinen Speicher wegnehmen
    _session = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    with open(tags, encoding="utf-8") as f:
        _tags = [(r["name"], int(r["category"])) for r in csv.DictReader(f)]


# Wie beim Tag-Import: sexualisierte Minderjährige werden nicht vorgeschlagen
_NEVER = {"loli", "shota", "toddlercon", "lolidom", "shotadom", "lolicon", "shotacon"}
_CHILD = {"child", "female_child", "male_child", "toddler", "baby", "aged_down", "kindergarten_uniform"}
FLOOR = 0.15  # darunter wird nichts zurückgegeben (der Dialog filtert per Regler weiter)


def fmt(t: str) -> str:
    """Danbooru-Unterstriche -> Leerzeichen (außer bei Emoticons wie ^_^), Klammern escapen."""
    if len(t) > 3:
        t = t.replace("_", " ")
    return t.replace("(", "\\(").replace(")", "\\)")


def _key(t: str) -> str:
    return t.replace("\\(", "(").replace("\\)", ")").strip().lower().replace(" ", "_")


def tag_image(img: Image.Image, general_threshold=0.35, character_threshold=0.85, prompt: str | None = None) -> dict:
    import numpy as np
    from .booru import _SEXUAL
    with _lock:
        _load()
        size = _session.get_inputs()[0].shape[1]
        img = img.convert("RGB")
        side = max(img.size)
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        canvas = canvas.resize((size, size), Image.BICUBIC)
        arr = np.asarray(canvas, dtype=np.float32)[:, :, ::-1]  # RGB -> BGR
        probs = _session.run(None, {_session.get_inputs()[0].name: np.expand_dims(arr, 0)})[0][0]
        _schedule_release()

    general, characters, rating, cands, prob = [], [], {}, [], {}
    for (name, cat), p in zip(_tags, probs):
        p = float(p)
        if cat == 9:
            rating[name] = p
        elif cat in (0, 4):
            prob[name] = (p, cat)
            if p >= FLOOR:
                cands.append((name, cat, p))
    top = max(rating, key=rating.get) if rating else None
    shown = {n for n, c, p in cands if p >= (character_threshold if c == 4 else general_threshold)}
    sexual = top in ("questionable", "explicit") or any(_SEXUAL.search(n) for n in shown)
    for name, cat, p in cands:
        if name in _NEVER or (name in _CHILD and sexual):
            continue
        (characters if cat == 4 else general).append((name, p))
    general.sort(key=lambda x: -x[1])
    characters.sort(key=lambda x: -x[1])
    prompt_tags = ", ".join(fmt(t) for t, p in characters + general
                            if p >= (character_threshold if (t, p) in characters else general_threshold))
    out = {"prompt": prompt_tags,
           "general": [(t, p) for t, p in general if p >= general_threshold][:60],
           "characters": [(t, p) for t, p in characters if p >= character_threshold],
           "rating": top,
           # für den Tagger-Dialog: alle Kandidaten ab FLOOR mit Anzeigeform
           "all": [{"tag": fmt(t), "p": round(p, 3), "char": (t, p) in characters} for t, p in characters + general][:200],
           "ratings": {k: round(v, 3) for k, v in sorted(rating.items(), key=lambda x: -x[1])}}
    if prompt is not None:  # Prompt-Tags, die der Tagger kennt, im Bild aber kaum sieht
        miss, seen = [], set()
        for raw in prompt.replace("\n", ",").split(","):
            t = raw.strip()
            if t.startswith("(") and ":" in t:  # (tag:1.2)
                t = t[1:].rsplit(":", 1)[0]
            k = _key(t).strip("()[]")
            if not k or k in seen or k not in prob:
                continue
            seen.add(k)
            p, cat = prob[k]
            if p < (character_threshold if cat == 4 else general_threshold):
                miss.append({"tag": fmt(k), "p": round(p, 3)})
        out["missing"] = miss
    return out


def _schedule_release():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_RELEASE, release)
    _timer.daemon = True
    _timer.start()


def release():
    """ONNX-Sitzung freigeben (wird beim nächsten tag_image neu geladen)."""
    global _session, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _session is None:
            return
        _session = None
    gc.collect()
