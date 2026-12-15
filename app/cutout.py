"""Figur freistellen (Anime-Segmentierung, skytnt/anime-seg ISNet, ONNX) – für „Foto + Charakter“.

Liefert das Bild als RGBA mit transparentem Hintergrund, zugeschnitten auf die Figur.
"""
from __future__ import annotations

import gc
import threading

from PIL import Image

from .config import MODELS_DIR

CUTOUT_DIR = MODELS_DIR / "cutout"
REPO = "skytnt/anime-seg"
FILE = "isnetis.onnx"
SIZE_MB = 176  # ungefähre Downloadgröße (für die Fortschrittsanzeige)
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher
ALPHA_FLOOR = 0.05  # darunter gilt ein Pixel als Hintergrund
BBOX_THRESHOLD = 0.1  # ab hier zählt ein Pixel für den Zuschnitt

_session = None
_lock = threading.Lock()
_timer: threading.Timer | None = None
_downloading = False


def model_path():
    return CUTOUT_DIR / FILE


def status() -> dict:
    """Ob das Modell schon da ist bzw. gerade geladen wird (für eine Anzeige beim ersten Aufruf)."""
    mb = 0.0
    if _downloading:  # huggingface_hub lädt in eine .incomplete-Datei unter local_dir/.cache
        for f in (CUTOUT_DIR / ".cache").rglob("*.incomplete") if (CUTOUT_DIR / ".cache").exists() else []:
            try:
                mb += f.stat().st_size / 1e6
            except OSError:
                pass
    return {"ready": model_path().exists(), "downloading": _downloading, "downloaded_mb": round(mb, 1),
            "total_mb": SIZE_MB, "loaded": _session is not None}


def _load():
    global _session, _downloading
    if _session is not None:
        return
    import onnxruntime as ort
    path = model_path()
    if not path.exists():
        from huggingface_hub import hf_hub_download
        CUTOUT_DIR.mkdir(parents=True, exist_ok=True)
        _downloading = True
        try:
            path = hf_hub_download(REPO, FILE, local_dir=CUTOUT_DIR)
        except Exception as e:
            raise RuntimeError(f"Freistell-Modell konnte nicht geladen werden ({REPO}/{FILE}, ca. {SIZE_MB} MB): {e}") from e
        finally:
            _downloading = False
    # Nur CPU wie beim Tagger: soll der Grafikkarte keinen Speicher wegnehmen
    _session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])


def _predict(img: Image.Image):
    """Maske 0..1 (float32, H×W in Originalgröße). Bild wird mit Rand auf ein Quadrat gebracht (Seitenverhältnis bleibt)."""
    import numpy as np
    inp = _session.get_inputs()[0]
    shape = inp.shape  # [1, 3, 1024, 1024]
    s = shape[2] if isinstance(shape[2], int) else 1024
    w0, h0 = img.size
    if h0 > w0:
        h, w = s, max(1, round(s * w0 / h0))
    else:
        h, w = max(1, round(s * h0 / w0)), s
    ph, pw = (s - h) // 2, (s - w) // 2
    canvas = np.zeros((s, s, 3), dtype=np.float32)
    canvas[ph:ph + h, pw:pw + w] = np.asarray(img.convert("RGB").resize((w, h), Image.BILINEAR), dtype=np.float32) / 255
    x = np.transpose(canvas, (2, 0, 1))[np.newaxis]
    out = _session.run(None, {inp.name: x})[0]
    m = np.asarray(out, dtype=np.float32).reshape(out.shape[-2], out.shape[-1])[ph:ph + h, pw:pw + w]
    m = np.asarray(Image.fromarray(m, mode="F").resize((w0, h0), Image.BILINEAR), dtype=np.float32)
    return np.clip(m, 0.0, 1.0)


def alpha_bbox(alpha, threshold: float = BBOX_THRESHOLD, margin: int | None = None) -> tuple[int, int, int, int] | None:
    """Rechteck (x, y, w, h) um alle Pixel mit alpha > threshold plus kleinem Rand; None wenn keine Figur."""
    import numpy as np
    ys, xs = np.nonzero(alpha > threshold)
    if len(xs) == 0:
        return None
    H, W = alpha.shape
    if margin is None:
        margin = max(4, int(max(W, H) * 0.01))
    x0, y0 = max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin)
    x1, y1 = min(W, int(xs.max()) + 1 + margin), min(H, int(ys.max()) + 1 + margin)
    return x0, y0, x1 - x0, y1 - y0


def cutout(img: Image.Image) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Figur freistellen → (RGBA-Ausschnitt, (x, y, w, h) im Quellbild)."""
    import numpy as np
    img = img.convert("RGB")
    with _lock:
        _load()
        try:
            m = _predict(img)
        finally:
            _schedule_release()
    m[m < ALPHA_FLOOR] = 0.0
    box = alpha_bbox(m)
    if box is None:
        raise ValueError("Keine Figur erkannt – das Bild sollte einen Anime-Charakter zeigen.")
    x, y, w, h = box
    a = Image.fromarray((m * 255 + 0.5).astype(np.uint8), mode="L")
    rgba = img.copy()
    rgba.putalpha(a)
    return rgba.crop((x, y, x + w, y + h)), box


def _schedule_release():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_RELEASE, release)
    _timer.daemon = True
    _timer.start()


def release():
    """ONNX-Sitzung freigeben (wird beim nächsten Freistellen neu geladen)."""
    global _session, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _session is None:
            return
        _session = None
    gc.collect()
