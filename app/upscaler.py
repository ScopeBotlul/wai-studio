"""KI-Hochskalieren mit Real-ESRGAN – für den Tab „Hochskalieren“: Bilder, GIFs, animierte WebPs und Videos.

- eigenes, kleines RRDBNet (Real-ESRGAN-Architektur) in PyTorch – kein Zusatzpaket nötig
- Modelle: Anime (RealESRGAN_x4plus_anime_6B, 18 MB) und Foto/allgemein (RealESRGAN_x4plus, 64 MB), BSD-3
- rechnet in Kacheln (wenig Grafikspeicher, läuft auch neben dem geladenen Bild-Modell), immer ×4 und
  verkleinert danach sauber auf den gewünschten Faktor (×1 = nur verbessern: Artefakte/Dithering weg, Linien scharf)
- Animationen Bild für Bild: gleiche Bildzeiten, Schleife und Transparenz; Ausgabe als GIF, WebP oder MP4
"""
from __future__ import annotations

import base64
import gc
import io
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageSequence

from .config import MODELS_DIR, OUTPUT_DIR, UNSAVED_DIR
from .helpers import Fetcher, fetch_url, remove_files

UP_DIR = MODELS_DIR / "upscale"
MODELS = {
    "anime": {"file": "RealESRGAN_x4plus_anime_6B.pth", "size_mb": 18, "label": "Anime / Illustration",
              "urls": ["https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth"]},
    "photo": {"file": "RealESRGAN_x4plus.pth", "size_mb": 64, "label": "Foto / allgemein",
              "urls": ["https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
                       "https://huggingface.co/ai-forever/Real-ESRGAN/resolve/main/RealESRGAN_x4.pth"]},
}
SIZE_MB = sum(m["size_mb"] for m in MODELS.values())
IDLE_RELEASE = 120          # s ohne Nutzung → Netz aus dem (Grafik-)Speicher
MAX_SIDE = 8192             # längste Seite des Ergebnisses
MAX_FRAMES = 1500           # Bilder pro Animation/Video
MAX_ANIM_MP = 600           # GIF/WebP: Summe aller Ergebnis-Bilder in Megapixeln (liegt komplett im Arbeitsspeicher)

INFO = {"id": "upscale", "name": "KI-Hochskalierer (Real-ESRGAN)", "size_mb": SIZE_MB,
        "desc": "Schärferes Hochskalieren von Bildern, GIFs und Videos im Tab „Hochskalieren“ (Anime- und Foto-Modell)."}

_nets: dict = {}
_lock = threading.Lock()
_timer: threading.Timer | None = None
FETCH = Fetcher(UP_DIR)


def model_path(mid: str) -> Path:
    return UP_DIR / MODELS[mid]["file"]


def installed() -> bool:
    return all(model_path(m).exists() for m in MODELS)


def status() -> dict:
    return {"models": {m: {"label": v["label"], "size_mb": v["size_mb"], "ready": model_path(m).exists()}
                       for m, v in MODELS.items()},
            "downloading": FETCH.active, "downloaded_mb": FETCH.downloaded_mb(), "error": FETCH.error}


def _ensure(mid: str, fetcher: Fetcher = FETCH) -> None:
    if model_path(mid).exists():
        return
    try:
        fetch_url(MODELS[mid]["urls"], model_path(mid), fetcher, min_bytes=5_000_000)
    except Exception as e:
        raise RuntimeError(f"Hochskalier-Modell „{MODELS[mid]['label']}“ konnte nicht geladen werden "
                           f"(ca. {MODELS[mid]['size_mb']} MB): {e}") from e


def ensure_files(fetcher: Fetcher = FETCH) -> None:
    for m in MODELS:
        _ensure(m, fetcher)


def delete_files() -> None:
    remove_files([model_path(m) for m in MODELS], UP_DIR)


# ---------------------------------------------------------------- Netz (RRDBNet, wie Real-ESRGAN/ESRGAN)
def _build(sd: dict):
    import torch
    from torch import nn
    from torch.nn import functional as F

    class RDB(nn.Module):
        def __init__(self, nf, gc):
            super().__init__()
            self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
            self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
            self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            return self.conv5(torch.cat((x, x1, x2, x3, x4), 1)) * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, nf, gc):
            super().__init__()
            self.rdb1, self.rdb2, self.rdb3 = RDB(nf, gc), RDB(nf, gc), RDB(nf, gc)

        def forward(self, x):
            return self.rdb3(self.rdb2(self.rdb1(x))) * 0.2 + x

    class Net(nn.Module):
        def __init__(self, nf, nb, gc, cin):
            super().__init__()
            self.conv_first = nn.Conv2d(cin, nf, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(nf, gc) for _ in range(nb)])
            self.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_last = nn.Conv2d(nf, 3, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            feat = self.conv_first(x)
            feat = feat + self.conv_body(self.body(feat))
            feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
            return self.conv_last(self.lrelu(self.conv_hr(feat)))

    nf, cin = sd["conv_first.weight"].shape[:2]
    if cin != 3:
        raise RuntimeError("Dieses Hochskalier-Modell wird nicht unterstützt (nur ×4-Modelle).")
    nb = len({k.split(".")[1] for k in sd if k.startswith("body.")})
    gc_ = sd["body.0.rdb1.conv1.weight"].shape[0]
    net = Net(nf, nb, gc_, cin)
    net.load_state_dict(sd, strict=True)
    return net.eval()


def _device():
    import torch
    from . import gpu
    if gpu.cuda_ok():
        return torch.device("cuda"), torch.float16, 384
    if gpu.mps_ok():
        return torch.device("mps"), torch.float32, 256
    return torch.device("cpu"), torch.float32, 256


def _net(mid: str, fetcher: Fetcher = FETCH):
    if mid not in MODELS:
        raise ValueError(f"Unbekanntes Hochskalier-Modell: {mid}")
    if mid in _nets:
        return _nets[mid]
    import torch
    if not model_path(mid).exists():
        fetcher.run(lambda f=fetcher: _ensure(mid, f))
        if not model_path(mid).exists():
            raise RuntimeError(fetcher.error or "Download fehlgeschlagen")
    sd = torch.load(str(model_path(mid)), map_location="cpu", weights_only=True)
    if isinstance(sd, dict):
        sd = sd.get("params_ema") or sd.get("params") or sd
    dev, dt, _ = _device()
    net = _build(sd).to(dev, dt)
    for prm in net.parameters():
        prm.requires_grad_(False)
    _nets.clear()  # immer nur eines im Speicher
    _nets[mid] = net
    return net


def _x4(net, img: Image.Image, cancel=None) -> Image.Image | None:
    """RGB-Bild ×4 in Kacheln (mit Überlappung, damit keine Nähte entstehen)."""
    import numpy as np
    import torch
    dev, dt, tile = _device()
    pad = 16
    a = torch.from_numpy(np.asarray(img.convert("RGB"), dtype=np.uint8).copy()).permute(2, 0, 1).float().div_(255)[None]
    _, _, H, W = a.shape
    out = torch.empty((3, H * 4, W * 4), dtype=torch.uint8)
    with torch.inference_mode():
        for y in range(0, H, tile):
            for x in range(0, W, tile):
                if cancel and cancel():
                    return None
                th, tw = min(tile, H - y), min(tile, W - x)
                y0, x0, y1, x1 = max(0, y - pad), max(0, x - pad), min(H, y + th + pad), min(W, x + tw + pad)
                o = net(a[..., y0:y1, x0:x1].to(dev, dt)).float().clamp_(0, 1).mul_(255).round_().byte().cpu()[0]
                oy, ox = (y - y0) * 4, (x - x0) * 4
                out[:, y * 4:(y + th) * 4, x * 4:(x + tw) * 4] = o[:, oy:oy + th * 4, ox:ox + tw * 4]
    return Image.fromarray(out.permute(1, 2, 0).numpy(), "RGB")


def target_size(w: int, h: int, factor: float) -> tuple[int, int]:
    f = max(1.0, min(4.0, float(factor)))
    tw, th = max(1, round(w * f)), max(1, round(h * f))
    if max(tw, th) > MAX_SIDE:
        s = MAX_SIDE / max(tw, th)
        tw, th = max(1, round(tw * s)), max(1, round(th * s))
    return tw, th


def upscale_image(img: Image.Image, mid: str, size: tuple[int, int], cancel=None, net=None) -> Image.Image | None:
    """Ein Bild (beliebiger Modus) auf size bringen – Farben über Real-ESRGAN, Transparenz über weiches Skalieren."""
    net = net or _net(mid)
    alpha = None
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        alpha = img.convert("RGBA").getchannel("A")
    rgb = img.convert("RGB")
    up = _x4(net, rgb, cancel)
    if up is None:
        return None
    if up.size != size:
        up = up.resize(size, Image.LANCZOS)
    if alpha is not None and alpha.getextrema()[0] < 255:
        up = up.convert("RGBA")
        up.putalpha(alpha.resize(size, Image.LANCZOS))
    return up


# ---------------------------------------------------------------- Auftrag (aus dem Engine-Worker)
def _bytes_of(src: str) -> tuple[bytes, str]:
    """data-URL oder /outputs/…-Pfad → (Bytes, Dateiname)."""
    if src.startswith("data:"):
        head, data = src.split(",", 1)
        ext = head.split(";")[0].split("/")[-1].replace("jpeg", "jpg") or "bin"
        return base64.b64decode(data), f"upload.{ext}"
    if src.startswith("/outputs/"):
        p = (OUTPUT_DIR / src.split("/outputs/", 1)[1].split("?")[0]).resolve()
        if OUTPUT_DIR.resolve() not in p.parents or not p.is_file():
            raise FileNotFoundError("Datei nicht (mehr) vorhanden")
        return p.read_bytes(), p.name
    raise ValueError("Kein Bild angegeben.")


def _preview(img: Image.Image) -> str:
    im = img.convert("RGB")
    im.thumbnail((384, 384))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def _out_dir() -> Path:
    d = UNSAVED_DIR / datetime.now().strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _url(p: Path) -> str:
    return "/outputs/" + p.relative_to(OUTPUT_DIR).as_posix()


def _free_name(d: Path, stem: str, ext: str) -> Path:
    p, n = d / f"{stem}{ext}", 1
    while p.exists():
        p, n = d / f"{stem}_{n}{ext}", n + 1
    return p


def run_job(engine, job: dict, p: dict):
    """mode=esrgan: image (data-URL/Pfad), model (anime|photo), factor (1–4), format (gif|webp|mp4, nur Animationen)."""
    mid = p.get("model") or "anime"
    factor = float(p.get("factor") or 2)
    raw, name = _bytes_of(p.get("image") or "")
    cancel = lambda: job["cancel"]  # noqa: E731
    with _lock:
        try:
            if mid not in _nets and not model_path(mid).exists():
                job["message"] = f"Lade Hochskalier-Modell „{MODELS.get(mid, {}).get('label', mid)}“ (einmalig ca. {MODELS.get(mid, {}).get('size_mb', '?')} MB) …"
            net = _net(mid)
            img = None
            try:
                img = Image.open(io.BytesIO(raw))
                img.load()
            except Exception:  # noqa: BLE001 – kein Bild → vielleicht ein Video
                img = None
            frames = getattr(img, "n_frames", 1) if img is not None else 0
            if img is not None and frames <= 1:
                return _single(engine, job, p, img, raw, net, mid, factor, cancel)
            return _animation(job, p, img, raw, name, net, mid, factor, cancel)
        finally:
            _schedule_release()


def _single(engine, job, p, img, raw, net, mid, factor, cancel):
    from .engine import read_png_info
    job["total"], job["step"] = 1, 0
    size = target_size(img.width, img.height, factor)
    job["message"] = f"Hochskalieren auf {size[0]}×{size[1]} …"
    up = upscale_image(img, mid, size, cancel, net)
    if up is None:
        return
    # Generierungsdaten des Originals behalten (Prompt, Seed …), Hochskalieren dazuschreiben
    try:
        orig = read_png_info(raw).get("params") or {}
    except Exception:  # noqa: BLE001
        orig = {}
    meta = {**orig, "mode": "upscale", "upscaler": f"Real-ESRGAN {MODELS[mid]['label']}", "upscale_factor": factor,
            "width": up.width, "height": up.height}
    meta.setdefault("prompt", "")
    seed = int(orig.get("seed") or 0)
    path = engine._save(up, meta, _out_dir(), seed)
    job["images"].append({"url": _url(path), "seed": seed, "width": up.width, "height": up.height})
    job["step"] = 1


def _animation(job, p, img, raw, name, net, mid, factor, cancel):
    """GIF/WebP/APNG (PIL) oder Video (imageio/ffmpeg) Bild für Bild."""
    import numpy as np
    fmt = (p.get("format") or "").lower()
    stamp = datetime.now().strftime("%H%M%S")
    out_dir = _out_dir()
    if img is not None:  # Animation über PIL
        n = min(img.n_frames, MAX_FRAMES)
        frames_in = ImageSequence.Iterator(img)
        size = target_size(img.width, img.height, factor)
        if fmt not in ("gif", "webp", "mp4"):
            fmt = "webp" if (img.format or "").upper() == "WEBP" else "gif"
        if fmt != "mp4" and n * size[0] * size[1] / 1e6 > MAX_ANIM_MP:
            raise RuntimeError(f"Zu groß: {n} Bilder × {size[0]}×{size[1]} – bitte einen kleineren Faktor wählen "
                               "oder als MP4 ausgeben.")
        loop = img.info.get("loop", 0)
        # Bildrate (nur für MP4-Ausgabe): aus den Bildzeiten
        ds = []
        for i in range(n):
            img.seek(i)
            ds.append(img.info.get("duration") or 100)
        img.seek(0)
        fps = max(1.0, min(60.0, 1000 * len(ds) / max(1, sum(ds))))
        src_iter = ((fr.convert("RGBA"), fr.info.get("duration", img.info.get("duration", 100)) or 100)
                    for i, fr in zip(range(n), frames_in))
    else:  # Video
        try:
            import imageio.v2 as imageio
        except ImportError as e:
            raise RuntimeError("Für Videos fehlt das Paket „imageio-ffmpeg“ (wird mit „Bild → Video“ installiert).") from e
        tmp = out_dir / f".up_in_{stamp}{Path(name).suffix or '.mp4'}"
        tmp.write_bytes(raw)
        try:
            rd = imageio.get_reader(str(tmp))
        except Exception as e:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Datei nicht lesbar – unterstützt: Bilder, GIF, WebP, MP4, WebM.") from e
        md = rd.get_meta_data()
        fps = float(md.get("fps") or 16)
        try:
            n = rd.count_frames()
        except Exception:  # noqa: BLE001
            n = int(md.get("nframes") or 0) or int(fps * float(md.get("duration") or 0)) or 0
        n = min(n or MAX_FRAMES, MAX_FRAMES)
        w0, h0 = md.get("size") or (0, 0)
        size = target_size(w0, h0, factor)
        size = (size[0] // 2 * 2, size[1] // 2 * 2)  # H.264 braucht gerade Maße
        fmt, loop = "mp4", 0

        def vid_iter():
            try:
                for i, fr in enumerate(rd):
                    if i >= n:
                        break
                    yield Image.fromarray(fr).convert("RGBA"), 1000 / fps
            finally:
                rd.close()
                tmp.unlink(missing_ok=True)
        src_iter = vid_iter()
    job["total"], job["step"] = max(1, n), 0
    ext = {"gif": ".gif", "webp": ".webp", "mp4": ".mp4"}[fmt]
    out = _free_name(out_dir, f"{stamp}_upscale", ext)
    writer, frames, durs, transparent = None, [], [], False
    if fmt == "mp4":
        import imageio.v2 as imageio
        size = (size[0] // 2 * 2, size[1] // 2 * 2)
        writer = imageio.get_writer(str(out), fps=fps, codec="libx264", quality=8, macro_block_size=2,
                                    pixelformat="yuv420p", ffmpeg_params=["-movflags", "+faststart"])
    t_prev, first = 0.0, None
    try:
        for i, (fr, dur) in enumerate(src_iter):
            if cancel():
                break
            job["message"] = f"Bild {i + 1} von {n} · {size[0]}×{size[1]}"
            up = upscale_image(fr, mid, size, cancel, net)
            if up is None:
                break
            if first is None:
                first = up
            if writer is not None:
                writer.append_data(np.asarray(up.convert("RGB")))
            elif fmt == "gif":
                frames.append(_to_gif_frame(up))
                transparent = transparent or up.mode == "RGBA"
            else:
                frames.append(up)
            durs.append(max(20, int(round(dur))))
            job["step"] = i + 1
            if time.time() - t_prev > 1.5:
                job["preview"], t_prev = _preview(up), time.time()
    except BaseException:
        if writer is not None:
            writer.close()
        out.unlink(missing_ok=True)
        raise
    if writer is not None:
        writer.close()
    if cancel() or first is None:
        out.unlink(missing_ok=True)
        return
    if fmt == "gif":
        frames[0].save(out, save_all=True, append_images=frames[1:], duration=durs, loop=loop,
                       disposal=2 if transparent else 1, optimize=False)
    elif fmt == "webp":
        frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:], duration=durs, loop=loop,
                       quality=92, method=4, lossless=False)
    thumb = out.with_suffix(".jpg") if fmt == "mp4" else None
    if thumb:
        first.convert("RGB").save(thumb, quality=88)
    job["images"].append({"url": _url(out), "seed": 0, "width": size[0], "height": size[1], "frames": len(durs),
                          "kind": "video" if fmt == "mp4" else "anim", "thumb": _url(thumb) if thumb else None})
    gc.collect()


def _to_gif_frame(up: Image.Image) -> Image.Image:
    """Ergebnisbild → GIF-Palettenbild (eigene Palette pro Bild; Transparenz als eigener Index)."""
    import numpy as np
    if up.mode != "RGBA":
        return up.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
    a = np.asarray(up.getchannel("A"))
    q = up.convert("RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
    idx = np.asarray(q).copy()
    idx[a < 128] = 255
    pal = q.getpalette()[:765]
    pal += [0] * (768 - len(pal))
    out = Image.fromarray(idx, "P")
    out.putpalette(pal)
    out.info["transparency"] = 255
    return out


def _schedule_release():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_RELEASE, release)
    _timer.daemon = True
    _timer.start()


def release():
    """Netz aus dem (Grafik-)Speicher (wird beim nächsten Hochskalieren neu geladen)."""
    global _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if not _nets:
            return
        _nets.clear()
    gc.collect()
    from . import gpu
    gpu.empty_cache()
