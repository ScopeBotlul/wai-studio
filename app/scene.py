"""Szenen-Analyse für „Foto + Charakter“: findet Sitzgelegenheiten, Personen usw. im Foto (YOLO, COCO) und
schlägt Ankerpunkt und Figurgröße für das automatische Platzieren vor."""
from __future__ import annotations

import gc
import threading

from PIL import Image

from .config import MODELS_DIR

SCENE_DIR = MODELS_DIR / "scene"
MODEL = "yolov8n.pt"  # COCO, ca. 6 MB
CONF = 0.3
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher

# COCO-Klasse -> (deutsche Bezeichnung, Art)
CLASSES = {
    "chair": ("Stuhl", "seat"), "couch": ("Sofa", "seat"), "bench": ("Bank", "seat"), "toilet": ("Toilette", "seat"),
    "bed": ("Bett", "bed"), "dining table": ("Tisch", "table"), "person": ("Person", "person"),
    "motorcycle": ("Motorrad", "ride"), "bicycle": ("Fahrrad", "ride"), "horse": ("Pferd", "ride"),
    "car": ("Auto", "object"), "dog": ("Hund", "object"), "cat": ("Katze", "object"),
    "potted plant": ("Pflanze", "object"), "tv": ("Fernseher", "object"), "laptop": ("Laptop", "object"),
    "umbrella": ("Schirm", "object"),
}

_model = None
_lock = threading.Lock()
_timer: threading.Timer | None = None


def _load():
    global _model
    if _model is not None:
        return
    try:
        from ultralytics import YOLO
    except ImportError as e:
        raise RuntimeError("Die Szenen-Analyse braucht das Paket 'ultralytics' – bitte die Start-Datei mit „install“ "
                           "starten (Windows: start.bat install) oder 'pip install ultralytics' in der .venv.") from e
    path = SCENE_DIR / MODEL
    if not path.exists():
        SCENE_DIR.mkdir(parents=True, exist_ok=True)
        try:
            from huggingface_hub import hf_hub_download
            hf_hub_download("Ultralytics/YOLOv8", MODEL, local_dir=str(SCENE_DIR))
        except Exception:
            try:  # Ersatz: offizielle Release-Dateien von Ultralytics (GitHub)
                from ultralytics.utils.downloads import attempt_download_asset
                attempt_download_asset(str(path))
            except Exception as e:
                raise RuntimeError(f"Erkennungsmodell ({MODEL}, ca. 6 MB) konnte nicht geladen werden: {e}") from e
        if not path.exists():
            raise RuntimeError(f"Erkennungsmodell ({MODEL}) konnte nicht geladen werden.")
    _model = YOLO(str(path))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def suggest(label: str, box: tuple[float, float, float, float], W: int, H: int) -> dict:
    """Ankerpunkt (Fußpunkt bzw. Sitzfläche) und Figurhöhe für einen Charakter an diesem Objekt.

    Die Faktoren sind grobe Schätzungen aus typischen realen Größen (Stuhl ~0,9 m, Sofa ~0,85 m hoch,
    Mensch ~1,65 m, Tisch ~0,75 m) – nur ein Startwert, den man im Editor nachjustiert."""
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    cx = (x1 + x2) / 2
    kind = CLASSES[label][1]
    alt = None

    def beside(fig_h):
        """Fußpunkt neben dem Objekt – auf der Seite mit mehr Platz."""
        gap = 0.22 * fig_h  # etwa halbe Schulterbreite + Abstand
        x = x2 + gap if (W - x2) >= x1 else x1 - gap
        return {"x": round(_clamp(x, 0, W)), "y": round(y2)}

    if kind == "seat":
        if label == "chair":
            anchor = {"x": round(cx), "y": round(y1 + 0.55 * bh)}  # Sitzfläche
            fig_h = 1.35 * bh  # sitzend: Kopf bis Füße ≈ 1,35 × Stuhlhöhe (Schätzung)
        else:
            anchor = {"x": round(cx), "y": round(y1 + 0.45 * bh)}
            # Sofa/Bank/Toilette sitzend ≈ 1,6 × Höhe; begrenzt, weil die Box je nach Blickwinkel täuscht
            fig_h = _clamp(1.6 * bh, 1.1 * bh, max(1.1 * bh, 1.3 * bw))
        stand_h = 1.85 * bh  # stehend daneben ≈ 1,85 × Stuhlhöhe (Schätzung)
        alt = {"pose": "standing", "anchor": beside(stand_h), "figure_h": round(stand_h)}
        pose = "sitting"
    elif kind == "bed":
        anchor = {"x": round(cx), "y": round(y1 + 0.5 * bh)}
        fig_h = 0.9 * bw  # liegend/sitzend ≈ 0,9 × Bettbreite im Bild (Schätzung)
        pose = "lying"
    elif kind == "ride":
        anchor = {"x": round(cx), "y": round(y1 + 0.4 * bh)}  # Sattel
        fig_h = 1.1 * bh  # aufsitzend ≈ 1,1 × Höhe von Rad/Pferd (Schätzung)
        pose = "riding"
    else:
        if kind == "person":
            fig_h = 1.0 * bh  # gleich groß wie die Person daneben
        elif kind == "table":
            fig_h = 2.1 * bh  # Tisch ≈ 0,75 m → Mensch ≈ 2,1 × Tischhöhe (Schätzung)
        else:
            fig_h = 1.0 * bh  # sonstige Objekte: keine verlässliche Größe – nur Startwert
        anchor = beside(fig_h)
        pose = "standing"
    out = {"kind": kind, "pose": pose, "anchor": anchor, "figure_h": round(fig_h)}
    if alt:
        out["alt"] = alt
    return out


def analyze(img: Image.Image) -> dict:
    img = img.convert("RGB")
    W, H = img.size
    with _lock:
        _load()
        try:
            res = _model.predict(img, conf=CONF, device="cpu", verbose=False)
        finally:
            _schedule_release()
    objects = []
    if res:
        r = res[0]
        names = r.names
        for b, c, k in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy(), r.boxes.cls.cpu().numpy()):
            label = names[int(k)]
            if label not in CLASSES:
                continue
            box = tuple(float(v) for v in b)
            objects.append({"label": label, "label_de": CLASSES[label][0], "conf": round(float(c), 3),
                            "box": [round(v) for v in box], **suggest(label, box, W, H)})
    objects.sort(key=lambda o: -o["conf"])
    floors = [o["box"][3] for o in objects if o["kind"] in ("seat", "table", "person")]
    return {"width": W, "height": H, "objects": objects, "floor_y_hint": max(floors) if floors else None}


def _schedule_release():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_RELEASE, release)
    _timer.daemon = True
    _timer.start()


def release():
    """Modell freigeben (wird bei der nächsten Analyse neu geladen)."""
    global _model, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _model is None:
            return
        _model = None
    gc.collect()
