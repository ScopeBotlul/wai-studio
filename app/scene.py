"""Szenen-Analyse für „Foto + Charakter“: findet Sitzgelegenheiten, Personen usw. im Foto (YOLO, COCO) und
schlägt Ankerpunkt und Figurgröße für das automatische Platzieren vor."""
from __future__ import annotations

import gc
import shutil
import threading
from pathlib import Path

from PIL import Image

from .config import MODELS_DIR
from .helpers import Fetcher, fetch_url, remove_files

SCENE_DIR = MODELS_DIR / "scene"
SEG_MODEL = "yolov8n-seg.pt"  # COCO mit Umrissen (Instanz-Masken), ca. 7 MB – ersetzt das frühere yolov8n.pt
POSE_MODEL = "yolov8n-pose.pt"  # 17 Körperpunkte pro Person (COCO-Reihenfolge), ca. 7 MB
OLD_MODEL = "yolov8n.pt"  # frühere reine Erkennung – wird nicht mehr gebraucht, beim Löschen mit entfernt
RELEASE_URLS = ("https://github.com/ultralytics/assets/releases/download/v8.4.0/{}",
                "https://github.com/ultralytics/assets/releases/download/v8.2.0/{}")
CONF = 0.3
POSE_IOU = 0.3  # ab dieser Überlappung gehört eine Pose zur erkannten Person
MAX_POLY = 200  # höchstens so viele Punkte pro Umriss
IDLE_RELEASE = 120  # s ohne Nutzung → Modell aus dem Speicher

INFO = {"id": "scene", "name": "Szene-Erkennung", "size_mb": 14,
        "desc": "Erkennt Stühle, Sofas, Personen usw. mit Umriss und Körperhaltung (YOLO), "
                "für das automatische Platzieren in „Foto + Charakter“."}

# COCO-Klasse -> (deutsche Bezeichnung, Art)
CLASSES = {
    "chair": ("Stuhl", "seat"), "couch": ("Sofa", "seat"), "bench": ("Bank", "seat"), "toilet": ("Toilette", "seat"),
    "bed": ("Bett", "bed"), "dining table": ("Tisch", "table"), "person": ("Person", "person"),
    "motorcycle": ("Motorrad", "ride"), "bicycle": ("Fahrrad", "ride"), "horse": ("Pferd", "ride"),
    "car": ("Auto", "object"), "dog": ("Hund", "object"), "cat": ("Katze", "object"),
    "potted plant": ("Pflanze", "object"), "tv": ("Fernseher", "object"), "laptop": ("Laptop", "object"),
    "umbrella": ("Schirm", "object"),
}

_model = None  # Segmentierung
_pose = None
_lock = threading.Lock()
_timer: threading.Timer | None = None
FETCH = Fetcher(SCENE_DIR)


def installed() -> bool:
    return all((SCENE_DIR / n).exists() for n in (SEG_MODEL, POSE_MODEL))


def ensure_files(fetcher: Fetcher = FETCH) -> None:
    for name in (SEG_MODEL, POSE_MODEL):
        path = SCENE_DIR / name
        if path.exists():
            continue
        try:
            fetch_url([u.format(name) for u in RELEASE_URLS], path, fetcher)
        except Exception as e:
            try:  # Ersatz: Ultralytics sucht die Datei selbst in seinen Releases
                from ultralytics.utils.downloads import attempt_download_asset
                got = Path(attempt_download_asset(str(path)))
                if got.exists() and got != path:
                    shutil.copyfile(got, path)
            except Exception:
                pass
            if not path.exists():
                raise RuntimeError(f"Erkennungsmodell ({name}, ca. 7 MB) konnte nicht geladen werden: {e}") from e


def delete_files() -> None:
    remove_files([SCENE_DIR / n for n in (SEG_MODEL, POSE_MODEL, OLD_MODEL)], SCENE_DIR)


def _yolo():
    try:
        from ultralytics import YOLO
    except ImportError as e:
        raise RuntimeError("Die Szenen-Analyse braucht das Paket 'ultralytics' – bitte die Start-Datei mit „install“ "
                           "starten (Windows: start.bat install) oder 'pip install ultralytics' in der .venv.") from e
    return YOLO


def _load():
    global _model
    if _model is not None:
        return
    YOLO = _yolo()
    if not installed():
        FETCH.run(ensure_files)
    _model = YOLO(str(SCENE_DIR / SEG_MODEL))


def _load_pose():
    global _pose
    if _pose is None:
        _pose = _yolo()(str(SCENE_DIR / POSE_MODEL))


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


def _simplify(pts, max_points: int = MAX_POLY):
    """Umriss auf höchstens max_points Punkte vereinfachen (Douglas-Peucker, notfalls ausdünnen)."""
    import numpy as np
    pts = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    if len(pts) < 3:
        return None
    if len(pts) > max_points:
        try:
            import cv2
            c = pts.reshape(-1, 1, 2)
            eps = 0.5
            while len(pts) > max_points and eps < 1e4:
                pts = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
                eps *= 1.5
        except ImportError:
            pass
        if len(pts) > max_points:
            pts = pts[np.linspace(0, len(pts) - 1, max_points).astype(int)]
    return [[round(float(x), 1), round(float(y), 1)] for x, y in pts]


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def analyze(img: Image.Image) -> dict:
    img = img.convert("RGB")
    W, H = img.size
    objects, boxes = [], []
    with _lock:
        _load()
        try:
            res = _model.predict(img, conf=CONF, device="cpu", verbose=False)
            if res:
                r = res[0]
                names = r.names
                try:
                    polys = r.masks.xy if r.masks is not None else None
                except Exception:
                    polys = None
                for i, (b, c, k) in enumerate(zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy(),
                                                  r.boxes.cls.cpu().numpy())):
                    label = names[int(k)]
                    if label not in CLASSES:
                        continue
                    box = tuple(float(v) for v in b)
                    poly = _simplify(polys[i]) if polys is not None and i < len(polys) else None
                    o = {"label": label, "label_de": CLASSES[label][0], "conf": round(float(c), 3),
                         "box": [round(v) for v in box], **suggest(label, box, W, H), "polygon": poly}
                    if label == "person":
                        o["keypoints"] = None
                    objects.append(o)
                    boxes.append(box)
            persons = [i for i, o in enumerate(objects) if o["label"] == "person"]
            if persons:  # Körperhaltung nur, wenn Personen im Bild sind
                _load_pose()
                pres = _pose.predict(img, conf=CONF, device="cpu", verbose=False)
                if pres and pres[0].keypoints is not None and len(pres[0].boxes):
                    pboxes = pres[0].boxes.xyxy.cpu().numpy()
                    kps = pres[0].keypoints.data.cpu().numpy()  # (N, 17, 3): x, y, Sicherheit
                    pairs = sorted(((_iou(boxes[i], pb), i, j) for i in persons for j, pb in enumerate(pboxes)),
                                   reverse=True)
                    used_o, used_p = set(), set()
                    for iou, i, j in pairs:  # jede Pose höchstens einer Person zuordnen, beste Überlappung zuerst
                        if iou < POSE_IOU:
                            break
                        if i in used_o or j in used_p:
                            continue
                        used_o.add(i)
                        used_p.add(j)
                        objects[i]["keypoints"] = [[round(float(x), 1), round(float(y), 1), round(float(p), 3)]
                                                   for x, y, p in kps[j]]
        finally:
            _schedule_release()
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
    """Modelle freigeben (werden bei der nächsten Analyse neu geladen)."""
    global _model, _pose, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _model is None and _pose is None:
            return
        _model = _pose = None
    gc.collect()
