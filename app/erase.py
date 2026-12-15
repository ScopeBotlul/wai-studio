"""Objekte entfernen (LaMa-Inpainting, ONNX, nur CPU) – für „Foto + Charakter“.

Modell: Carve/LaMa-ONNX, lama_fp32.onnx (Port von big-lama, feste Eingabe 512×512).
Eingänge (laut Sitzung): image [1, 3, 512, 512] float 0..1 (RGB), mask [1, 1, 512, 512] float 0/1 (1 = füllen);
Ausgang: output [1, 3, 512, 512] float 0..255 – gegen das Beispielbild/-ergebnis im Repo geprüft.
Es wird nur ein Ausschnitt um die Maske berechnet; Pixel außerhalb der (erweiterten, weich auslaufenden) Maske
bleiben unverändert.
"""
from __future__ import annotations

import gc
import threading

from PIL import Image, ImageFilter

from .config import MODELS_DIR
from .helpers import Fetcher, fetch_hf, remove_files

ERASE_DIR = MODELS_DIR / "erase"
REPO = "Carve/LaMa-ONNX"
FILE = "lama_fp32.onnx"
SIZE_MB = 208  # ungefähre Downloadgröße
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher
MODEL_SIZE = 512

INFO = {"id": "erase", "name": "Objekte entfernen", "size_mb": SIZE_MB,
        "desc": "Entfernt markierte Dinge aus dem Foto und füllt die Stelle passend auf (LaMa)."}

_session = None
_lock = threading.Lock()
_timer: threading.Timer | None = None
FETCH = Fetcher(ERASE_DIR)


def model_path():
    return ERASE_DIR / FILE


def installed() -> bool:
    return model_path().exists()


def status() -> dict:
    return {"ready": installed(), "downloading": FETCH.active, "downloaded_mb": FETCH.downloaded_mb(),
            "total_mb": SIZE_MB, "loaded": _session is not None, "error": FETCH.error}


def ensure_files(fetcher: Fetcher = FETCH) -> None:
    if installed():
        return
    try:
        fetch_hf(REPO, FILE, ERASE_DIR, fetcher)
    except Exception as e:
        raise RuntimeError(f"Modell zum Entfernen konnte nicht geladen werden ({REPO}/{FILE}, ca. {SIZE_MB} MB): {e}") from e


def delete_files() -> None:
    remove_files([model_path()], ERASE_DIR)


def _load():
    global _session
    if _session is not None:
        return
    import onnxruntime as ort
    if not installed():
        FETCH.run(ensure_files)
    _session = ort.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"])


def _crop_box(bbox, W: int, H: int) -> tuple[int, int, int, int]:
    """Ausschnitt um die Masken-Box mit viel Umgebung, möglichst quadratisch, im Bild gehalten."""
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    pad = max(64, bw, bh)
    side = max(bw, bh) + 2 * pad
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    sw, sh = min(W, side), min(H, side)

    def place(c, s, n, lo, hi):
        a = int(round(c - s / 2))
        a = max(0, min(n - s, a))
        # die Maske muss ganz drin sein
        a = min(a, lo)
        a = max(a, hi - s)
        return max(0, a), min(n, max(0, a) + s)

    cx0, cx1 = place(cx, sw, W, x0, x1)
    cy0, cy1 = place(cy, sh, H, y0, y1)
    return cx0, cy0, cx1, cy1


def _dilate(m, r: int):
    """Bool-Maske um r Pixel erweitern (kreisförmig mit OpenCV, sonst quadratisch mit Pillow)."""
    import numpy as np
    if r <= 0:
        return m.copy()
    u8 = m.astype(np.uint8) * 255
    try:
        import cv2
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        return cv2.dilate(u8, k) > 0
    except ImportError:
        img = Image.fromarray(u8, mode="L")
        while r > 0:  # Pillow-MaxFilter ist bei großen Kernen langsam → in Schritten
            step = min(r, 3)
            img = img.filter(ImageFilter.MaxFilter(2 * step + 1))
            r -= step
        return np.asarray(img) > 0


def erase(img: Image.Image, mask: Image.Image) -> Image.Image:
    """Weiße Bereiche der Maske entfernen und auffüllen → Bild in voller Größe (RGB)."""
    import numpy as np
    img = img.convert("RGB")
    W, H = img.size
    if mask.size != img.size:
        raise ValueError(f"Maske ({mask.size[0]}×{mask.size[1]}) und Bild ({W}×{H}) müssen gleich groß sein.")
    hard = np.asarray(mask.convert("L")) > 127
    if mask.mode in ("RGBA", "LA", "PA") or (mask.mode == "P" and "transparency" in mask.info):
        hard &= np.asarray(mask.convert("RGBA"))[..., 3] > 127  # transparente Stellen zählen nicht
    if not hard.any():
        raise ValueError("Die Maske ist leer – bitte zuerst markieren, was entfernt werden soll.")

    # Maske etwas erweitern (Ränder/Schatten des Objekts mit erwischen); gerechnet nur im Fenster um die Maske
    grow = max(4, round(0.005 * max(W, H)))
    feather = max(2, grow // 2)
    ys, xs = np.nonzero(hard)
    r = grow + 2 * feather + 2
    wx0, wy0 = max(0, int(xs.min()) - r), max(0, int(ys.min()) - r)
    wx1, wy1 = min(W, int(xs.max()) + 1 + r), min(H, int(ys.max()) + 1 + r)
    dil = _dilate(hard[wy0:wy1, wx0:wx1], grow)
    outer = _dilate(dil, feather)
    # Einfügemaske: innen voll deckend, nach außen um feather weich auslaufend, außerhalb exakt 0
    blur = np.asarray(Image.fromarray(dil.astype(np.uint8) * 255, mode="L")
                      .filter(ImageFilter.GaussianBlur(feather / 2)), dtype=np.float32)
    soft_w = np.where(dil, 255.0, np.where(outer, blur, 0.0)).astype(np.float32)
    oys, oxs = np.nonzero(outer)
    bbox = wx0 + int(oxs.min()), wy0 + int(oys.min()), wx0 + int(oxs.max()) + 1, wy0 + int(oys.max()) + 1
    x0, y0, x1, y1 = _crop_box(bbox, W, H)
    # Fenster-Masken in Ausschnitt-Koordinaten umsetzen (alles Nicht-Null liegt in beiden)
    soft = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    dil_c = np.zeros((y1 - y0, x1 - x0), dtype=bool)
    ix0, iy0, ix1, iy1 = max(wx0, x0), max(wy0, y0), min(wx1, x1), min(wy1, y1)
    soft[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0] = soft_w[iy0 - wy0:iy1 - wy0, ix0 - wx0:ix1 - wx0]
    dil_c[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0] = dil[iy0 - wy0:iy1 - wy0, ix0 - wx0:ix1 - wx0]

    crop = img.crop((x0, y0, x1, y1))
    S = MODEL_SIZE
    x = np.asarray(crop.resize((S, S), Image.BICUBIC), dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    # Flächen-Mittelung beim Verkleinern: dünne Striche verschwinden nicht (jede Berührung zählt)
    mcrop = Image.fromarray(dil_c.astype(np.float32), mode="F")
    mk = (np.asarray(mcrop.resize((S, S), Image.BOX), dtype=np.float32) > 1e-3).astype(np.float32)[None, None]
    with _lock:
        _load()
        try:
            out = _session.run(None, {"image": x, "mask": mk})[0]
        finally:
            _schedule_release()
    res = np.clip(out[0].transpose(1, 2, 0), 0, 255).astype(np.uint8)
    res = np.asarray(Image.fromarray(res).resize((x1 - x0, y1 - y0), Image.BICUBIC), dtype=np.float32)

    arr = np.asarray(img).copy()
    a = soft[..., None] / 255.0
    region = arr[y0:y1, x0:x1].astype(np.float32)
    blended = np.clip(res * a + region * (1 - a) + 0.5, 0, 255).astype(np.uint8)
    keep = a[..., 0] <= 0
    blended[keep] = arr[y0:y1, x0:x1][keep]  # Rundung darf unveränderte Pixel nicht anfassen
    arr[y0:y1, x0:x1] = blended
    return Image.fromarray(arr)


def _schedule_release():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_RELEASE, release)
    _timer.daemon = True
    _timer.start()


def release():
    """ONNX-Sitzung freigeben (wird beim nächsten Entfernen neu geladen)."""
    global _session, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _session is None:
            return
        _session = None
    gc.collect()
