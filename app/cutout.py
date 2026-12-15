"""Figur freistellen (Anime-Segmentierung, skytnt/anime-seg ISNet, ONNX) – für „Foto + Charakter“.

Liefert das Bild als RGBA mit transparentem Hintergrund, zugeschnitten auf die Figur.
"""
from __future__ import annotations

import gc
import threading

from PIL import Image

from .config import MODELS_DIR
from .helpers import Fetcher, fetch_hf, remove_files

CUTOUT_DIR = MODELS_DIR / "cutout"
REPO = "skytnt/anime-seg"
FILE = "isnetis.onnx"
SIZE_MB = 176  # ungefähre Downloadgröße (für die Fortschrittsanzeige)
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher
ALPHA_FLOOR = 0.05  # darunter gilt ein Pixel als Hintergrund
BBOX_THRESHOLD = 0.1  # ab hier zählt ein Pixel für den Zuschnitt
# Nachbessern bei einfarbigem Hintergrund (typisch: „simple background, white background“)
BG_TOL = 12.0      # Farbabstand (0..441), bis zu dem ein Pixel als Hintergrundfarbe gilt
BG_UNIFORM = 0.9   # so viel des sicheren Hintergrunds muss diese Farbe haben, sonst kein Nachbessern
HOLE_SURE = 0.93   # Insel in Hintergrundfarbe, deren Pixel überwiegend darunter liegen → Lücke (z. B. zwischen Haarsträhnen)
HOLE_EDGE = 120.0  # Rand einer Lücke: mind. die Hälfte mit Farbabstand darüber = dunkle Konturlinie (Glanzlichter: helles Haar)
EDGE_RAMP = 42.0   # Kantenpixel: ab BG_TOL/2 + EDGE_RAMP Farbabstand voll deckend

INFO = {"id": "cutout", "name": "Anime-Ausschneide-Modell", "size_mb": SIZE_MB,
        "desc": "Stellt Anime-Figuren frei (Hintergrund entfernen) für „Foto + Charakter“."}

_session = None
_lock = threading.Lock()
_timer: threading.Timer | None = None
FETCH = Fetcher(CUTOUT_DIR)


def model_path():
    return CUTOUT_DIR / FILE


def installed() -> bool:
    return model_path().exists()


def status() -> dict:
    """Ob das Modell schon da ist bzw. gerade geladen wird (für eine Anzeige beim ersten Aufruf)."""
    return {"ready": installed(), "downloading": FETCH.active, "downloaded_mb": FETCH.downloaded_mb(),
            "total_mb": SIZE_MB, "loaded": _session is not None, "error": FETCH.error}


def ensure_files(fetcher: Fetcher = FETCH) -> None:
    if installed():
        return
    try:
        fetch_hf(REPO, FILE, CUTOUT_DIR, fetcher)
    except Exception as e:
        raise RuntimeError(f"Freistell-Modell konnte nicht geladen werden ({REPO}/{FILE}, ca. {SIZE_MB} MB): {e}") from e


def delete_files() -> None:
    remove_files([model_path()], CUTOUT_DIR)


def _load():
    global _session
    if _session is not None:
        return
    import onnxruntime as ort
    if not installed():
        FETCH.run(ensure_files)
    # Nur CPU wie beim Tagger: soll der Grafikkarte keinen Speicher wegnehmen
    _session = ort.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"])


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


def _refine(rgb, m):
    """Bei einfarbigem Hintergrund: Lücken in Hintergrundfarbe (zwischen Haarsträhnen, unter dem Arm …), die das
    Modell nur halb erkannt hat, ganz ausschneiden; Kanten nach Farbe nachschärfen und den hellen Saum entfernen.
    rgb float32 H×W×3 (0..255), m Alpha 0..1 → (m, rgb) neu. Ohne einfarbigen Hintergrund unverändert."""
    import numpy as np
    import cv2
    sure_bg = m < 0.02
    if sure_bg.sum() < 0.05 * m.size:
        return m, rgb
    bgp = rgb[sure_bg]
    B = np.median(bgp, axis=0)
    if (np.sqrt(((bgp - B) ** 2).sum(-1)) < BG_TOL).mean() < BG_UNIFORM:
        return m, rgb  # Hintergrund nicht einfarbig – Farbe taugt nicht als Merkmal
    d = np.sqrt(((rgb - B) ** 2).sum(-1))
    m = m.copy()
    # 1) Inseln in Hintergrundfarbe, bei denen das Modell überwiegend unsicher ist (weiße Kleidung liegt bei ~1.0
    #    und bleibt). Lücke = hängt am sicheren Hintergrund oder ist von dunklen Konturlinien umrandet;
    #    von hellem Haar umrandet = Glanzlicht im Haar → bleibt.
    cand = ((d < BG_TOL) & (m >= ALPHA_FLOOR)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cand, connectivity=4)
    if n > 1:
        flat = lab.ravel()
        cnt = np.bincount(flat, minlength=n)
        unsure = np.bincount(flat, weights=(m < HOLE_SURE).ravel().astype(np.float64), minlength=n)
        H, W = m.shape
        k = np.ones((3, 3), np.uint8)
        for i in np.nonzero(unsure > 0.5 * np.maximum(cnt, 1))[0]:
            if i == 0:
                continue
            x, y, w, h = (int(v) for v in st[i, :4])
            x0, y0, x1, y1 = max(0, x - 4), max(0, y - 4), min(W, x + w + 4), min(H, y + h + 4)
            comp = (lab[y0:y1, x0:x1] == i).astype(np.uint8)
            near = cv2.dilate(comp, k, iterations=1).astype(bool)
            ring = cv2.dilate(comp, k, iterations=3).astype(bool) & ~near
            touches_bg = bool((m[y0:y1, x0:x1][near & ~comp.astype(bool)] < 0.02).any())  # direkt am Hintergrund
            dr = d[y0:y1, x0:x1][ring]
            fg_ring = dr[dr >= BG_TOL]
            outlined = fg_ring.size > 0 and float((fg_ring > HOLE_EDGE).mean()) >= 0.5
            if touches_bg or outlined:
                m[y0:y1, x0:x1][comp.astype(bool)] = 0.0
    # 2) Kanten (bis 2 px um den Hintergrund): Deckkraft höchstens so groß, wie die Farbe vom Hintergrund abweicht
    bg = (m < ALPHA_FLOOR).astype(np.uint8)  # nur echter Hintergrund (inkl. eben ausgeschnittener Lücken)
    #    – wächst nur über helle Übergangspixel, an der Konturlinie ist Schluss (Haar dahinter bleibt unberührt)
    soft = (d < BG_TOL / 2 + EDGE_RAMP).astype(np.uint8)
    grow = bg
    for _ in range(2):
        grow = cv2.dilate(grow, np.ones((3, 3), np.uint8)) & (soft | bg)
    band = grow.astype(bool) & (m > 0)
    ramp = np.clip((d - BG_TOL / 2) / EDGE_RAMP, 0.0, 1.0)
    m[band] = np.minimum(m[band], ramp[band])
    # 3) Hintergrundfarbe aus halbtransparenten Pixeln herausrechnen (kein heller Saum auf dem Foto)
    part = (m > 0.02) & (m < 0.999)
    a = m[part][:, None]
    rgb = rgb.copy()
    rgb[part] = np.clip(B + (rgb[part] - B) / a, 0, 255)
    m[m <= 0.02] = 0.0
    return m, rgb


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
    rgb = np.asarray(img, dtype=np.float32)
    try:
        m, rgb = _refine(rgb, m)
    except Exception as e:  # Nachbessern ist Zugabe – nie daran scheitern
        print(f"[cutout] Nachbessern übersprungen: {e}")
    box = alpha_bbox(m)
    if box is None:
        raise ValueError("Keine Figur erkannt – das Bild sollte einen Anime-Charakter zeigen.")
    x, y, w, h = box
    a = Image.fromarray((m * 255 + 0.5).astype(np.uint8), mode="L")
    rgba = Image.fromarray((rgb + 0.5).astype(np.uint8), mode="RGB")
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
