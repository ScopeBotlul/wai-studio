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


def tag_image(img: Image.Image, general_threshold=0.35, character_threshold=0.85) -> dict:
    import numpy as np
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

    general, characters, rating = [], [], {}
    for (name, cat), p in zip(_tags, probs):
        if cat == 9:
            rating[name] = float(p)
        elif cat == 4 and p >= character_threshold:
            characters.append((name, float(p)))
        elif cat == 0 and p >= general_threshold:
            general.append((name, float(p)))
    general.sort(key=lambda x: -x[1])
    characters.sort(key=lambda x: -x[1])

    def fmt(t):  # Danbooru-Unterstriche -> Leerzeichen, Klammern escapen
        if len(t) > 3:
            t = t.replace("_", " ")
        return t.replace("(", "\\(").replace(")", "\\)")

    prompt = ", ".join(fmt(t) for t, _ in characters + general)
    return {"prompt": prompt, "general": general[:60], "characters": characters,
            "rating": max(rating, key=rating.get) if rating else None}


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
