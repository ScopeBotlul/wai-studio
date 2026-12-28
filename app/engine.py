"""Bildgenerierung mit WAI-illustrious-SDXL über diffusers.

Ein einziger Worker-Thread arbeitet die Auftrags-Warteschlange ab, damit sich
Generierungen, Modellwechsel und LoRA-Ladevorgänge nicht in die Quere kommen.
"""
from __future__ import annotations

import base64
import inspect
import io
import json
import math
import random
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, PngImagePlugin

from .config import OUTPUT_DIR, PANEL_DIR, UNSAVED_DIR, load_config, remember_model
from .jobqueue import LOW, NORMAL, JobQueue
from .models import chosen_checkpoint, find_checkpoint, find_lora

MAX_SEED = 2**32 - 1
MAX_PIXELS = 4_200_000        # Basis-Durchgang (Oberfläche: bis 2048×2048)
MAX_PIXELS_HIRES = 6_600_000  # Hires-Fix / Hochskalieren (Oberfläche: bis ×2,5 von 832×1216)
MAX_STEPS = 150
LORA_POOL = 4                 # so viele LoRAs bleiben höchstens im Speicher
CN_IDLE_JOBS = 3              # ControlNet nach so vielen Aufträgen ohne ControlNet freigeben

SAMPLERS = ["Euler a", "Euler", "DPM++ 2M", "DPM++ 2M Karras", "DPM++ 2M SDE Karras",
            "DPM++ SDE Karras", "UniPC", "DDIM", "Heun", "LMS Karras"]

IP_ADAPTERS = {  # Reihenfolge = Anzeige; Plus Face funktioniert mit WAI am zuverlässigsten
    "plus-face": ("Plus Face (Gesicht/Charakter)", "ip-adapter-plus-face_sdxl_vit-h.safetensors"),
    "plus": ("Plus (Stil & Inhalt – niedrig dosieren)", "ip-adapter-plus_sdxl_vit-h.safetensors"),
    "standard": ("Standard (leicht)", "ip-adapter_sdxl_vit-h.safetensors"),
}

CONTROLNETS = {
    "canny": ("Kanten (Canny)", "xinsir/controlnet-canny-sdxl-1.0"),
    "scribble": ("Skizze / Lineart", "xinsir/controlnet-scribble-sdxl-1.0"),
    "openpose": ("Pose (OpenPose-Bild)", "xinsir/controlnet-openpose-sdxl-1.0"),
    "depth": ("Tiefe (Depth)", "xinsir/controlnet-depth-sdxl-1.0"),
}

# Näherung Latent -> RGB für schnelle Live-Vorschau (SDXL)
_LATENT_RGB = [[0.3651, 0.4232, 0.4341], [-0.2533, -0.0042, 0.1068],
               [0.1076, 0.1111, -0.0362], [-0.3165, -0.2492, -0.2188]]
_LATENT_BIAS = [0.1084, -0.0175, -0.0011]


# ---------------------------------------------------------------- Hilfen
def decode_image(data: str | None) -> Image.Image | None:
    if not data:
        return None
    if "," in data[:100]:
        data = data.split(",", 1)[1]
    img = Image.open(io.BytesIO(base64.b64decode(data)))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("P", "LA", "PA") or (img.mode != "RGBA" and "transparency" in img.info):
        img = img.convert("RGBA")  # Transparenz auf Weiß, nicht auf Schwarz
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        return bg
    return img.convert("RGB")


def to_data_url(img: Image.Image, fmt="JPEG", quality=80) -> str:
    buf = io.BytesIO()
    img.save(buf, format=fmt, quality=quality)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode()


def snap(v: float, m: int = 64) -> int:
    return max(m, int(round(v / m)) * m)


def a1111_to_compel(prompt: str) -> str:
    """Wandelt A1111-Gewichtung (tag:1.2), (tag), [tag] in Compel-Syntax um."""
    p = prompt.replace("BREAK", ",").replace("\\(", "\x01").replace("\\)", "\x02")
    paren = re.compile(r"\(([^()]*)\)")
    bracket = re.compile(r"\[([^\[\]]*)\]")

    def conv_paren(m):
        content = m.group(1)
        wm = re.match(r"^(.*):\s*(-?[0-9]*\.?[0-9]+)\s*$", content, re.S)
        text, w = (wm.group(1), float(wm.group(2))) if wm else (content, 1.1)
        return f"\x03{text}\x04{w:g}"

    for _ in range(10):
        new = paren.sub(conv_paren, p)
        new = bracket.sub(lambda m: f"\x03{m.group(1)}\x040.9", new)
        if new == p:
            break
        p = new
    p = p.replace("\x03", "(").replace("\x04", ")").replace("\x01", "\\(").replace("\x02", "\\)")
    return p


def strip_compel(prompt: str) -> str:
    """Letzte Rettung, wenn Compel einen Prompt nicht versteht: Syntaxzeichen entfernen (z. B. Tags wie „+_+“)."""
    p = re.sub(r"\.(and|blend|swap)\(", " (", prompt)
    p = re.sub(r"[()\[\]{}+\-\\\"]", " ", p)
    p = re.sub(r":\s*-?\d+(\.\d+)?", " ", p)
    return re.sub(r"\s+", " ", p).strip()


def adapter_name(fname: str, path: Path) -> str:
    """Eindeutiger PEFT-Adaptername: lesbarer ASCII-Teil + kurzer Hash aus Pfad, Größe und Änderungszeit
    (nicht-lateinische Namen wie „初音ミク“ / „鏡音リン“ kollidieren so nicht; eine geänderte Datei wird neu geladen)."""
    import hashlib
    try:
        st = path.stat()
        key = f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}"
    except OSError:
        key = str(path)
    stem = re.sub(r"[^a-zA-Z0-9_]", "_", Path(fname).stem)[-40:].strip("_")
    return f"l_{stem}_{hashlib.sha1(key.encode('utf-8', 'surrogatepass')).hexdigest()[:10]}"


def _lora_source(path: Path):
    """LyCORIS-Dateien (LoHa/LoKr) und LoRAs mit Original-UNet-Namen als umgewandeltes state_dict, sonst None."""
    if path.suffix.lower() != ".safetensors":
        return None
    from safetensors import safe_open
    with safe_open(str(path), "pt") as f:
        keys = list(f.keys())
    from .lycoris import needs_convert, prepare
    if not needs_convert(keys):
        return None
    from safetensors.torch import load_file
    return prepare(load_file(str(path)))


def resolve_wildcards(text: str, rng: random.Random) -> str:
    """{rote Haare|blaue Haare} -> zufällige Auswahl (pro Bild, abhängig vom Seed)."""
    pat = re.compile(r"\{([^{}]*\|[^{}]*)\}")
    for _ in range(10):
        new = pat.sub(lambda m: rng.choice(m.group(1).split("|")).strip(), text)
        if new == text:
            break
        text = new
    return text


def read_png_info(img_bytes: bytes, full: bool = False) -> dict:
    """Generierungsdaten aus einem Bild. full=True: zusätzlich Datei-Angaben, alle Metadaten, ComfyUI/NovelAI."""
    from . import imginfo
    img = Image.open(io.BytesIO(img_bytes))
    info = dict(img.info or {})
    params_txt = info.get("parameters", "")
    if isinstance(params_txt, bytes):
        params_txt = params_txt.decode("utf-8", "replace")
    if not params_txt:  # JPEG/WebP aus A1111/Forge: Parameter im EXIF-Benutzerkommentar
        uc = imginfo.user_comment(img)
        if "Steps:" in uc or "Negative prompt:" in uc:
            params_txt = uc
    out = {"parameters": params_txt, "params": None}
    if full:
        try:
            out.update(imginfo.describe(img, info, len(img_bytes)))
        except Exception as e:  # noqa: BLE001 – Zusatzangaben dürfen das Lesen nie verhindern
            print("Bild-Info unvollständig:", e)
    if "wai_params" in info:
        try:
            out["params"] = json.loads(info["wai_params"])
        except Exception:
            pass
    if out["parameters"] and not out["params"]:
        try:
            from .a1111 import to_params
            out["a1111"] = to_params(out["parameters"], SAMPLERS)
        except Exception as e:
            print("A1111-Parameter nicht lesbar:", e)
    return out


def _slerp(t: float, a, b):
    """Kugelförmige Interpolation zweier Rauschtensoren (hält die Rausch-Statistik, anders als lineares Mischen)."""
    import torch
    af, bf = a.float().flatten(), b.float().flatten()
    dot = (af / af.norm() * (bf / bf.norm())).sum().clamp(-1, 1)
    omega = torch.acos(dot)
    if omega.abs() < 1e-4:
        out = (1 - t) * a.float() + t * b.float()
    else:
        so = torch.sin(omega)
        out = (torch.sin((1 - t) * omega) / so) * a.float() + (torch.sin(t * omega) / so) * b.float()
    return out.to(a.dtype)


# ---------------------------------------------------------------- Regional Prompting
class RegionCtl:
    """Bereiche (Rechtecke in 0..1) mit eigenem Prompt. Jede Cross-Attention rechnet für den positiven
    Teil des Batches zusätzlich mit dem Text jedes Bereichs und mischt per Maske ("Attention Couple")."""

    def __init__(self, regions: list[dict], width: int, height: int, cfg: bool, base: float):
        import torch
        import torch.nn.functional as F
        self.cfg, self.base = cfg, max(0.0, min(0.9, base))
        self.ratio = height / width
        H8, W8 = height // 8, width // 8
        ms = []
        for r in regions:
            m = torch.zeros(H8, W8)
            x0, y0 = int(float(r["x"]) * W8), int(float(r["y"]) * H8)
            x1, y1 = int(math.ceil((float(r["x"]) + float(r["w"])) * W8)), int(math.ceil((float(r["y"]) + float(r["h"])) * H8))
            m[max(0, y0):min(H8, y1), max(0, x0):min(W8, x1)] = float(r.get("strength", 1.0))
            ms.append(m)
        m = torch.stack(ms)[None]
        # weiche Kanten, damit die Bereiche ohne harte Naht ineinander übergehen
        m = F.avg_pool2d(F.pad(m, (3, 3, 3, 3), mode="replicate"), 7, stride=1)
        self.masks = m[0]
        self.contexts: list = []
        self._cache: dict = {}
        self.cur = -1          # welcher Bereich gerade durch die Cross-Attention läuft (-1 = Hauptprompt)
        self._lcache: dict = {}
        # Gesichts-Fix: Ausschnitt gehört ganz zu einem Bereich (Index) bzw. zu keinem (-1);
        # Bereichs-Mischung ist dann aus, nur die LoRAs dieses Bereichs wirken
        self.face: int | None = None

    def lora_mask(self, i: int, h: int, w: int, device, dtype):
        """Maske eines Bereichs in Auflösung h×w – dort wirkt eine Bereichs-LoRA."""
        if self.face is not None:
            import torch
            return torch.full((h, w), 1.0 if i == self.face else 0.0, device=device, dtype=dtype)
        key = (i, h, w, str(device), dtype)
        if key not in self._lcache:
            import torch.nn.functional as F
            m = F.interpolate(self.masks[i][None, None], size=(h, w), mode="bilinear", align_corners=False)[0, 0]
            self._lcache[key] = m.clamp(0, 1).to(device, dtype)
        return self._lcache[key]

    def _hw(self, L: int):
        h0 = math.sqrt(L * self.ratio)
        best = None
        for h in range(max(1, int(h0) - 3), int(h0) + 4):
            if L % h == 0:
                d = abs(h / (L // h) - self.ratio)
                if best is None or d < best[0]:
                    best = (d, h, L // h)
        return best[1:] if best else None

    def weights(self, L: int, device, dtype):
        key = (L, str(device), dtype)
        if key not in self._cache:
            import torch
            import torch.nn.functional as F
            hw = self._hw(L)
            if hw is None:
                self._cache[key] = None
            else:
                m = F.interpolate(self.masks[None], size=hw, mode="bilinear", align_corners=False)[0].reshape(len(self.masks), -1)
                s = m.sum(0, keepdim=True)
                m = torch.where(s > 1, m / s.clamp(min=1e-6), m) * (1 - self.base)
                self._cache[key] = torch.cat([1 - m.sum(0, keepdim=True), m]).to(device, dtype)
        return self._cache[key]


def _regional_processor(inner, ctl: RegionCtl):
    import torch

    class RegionalAttn(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.inner = inner  # nn.Module (z. B. IP-Adapter) bleibt so Teil des Modells
            self.ctl = ctl

        def __call__(self, attn, hidden_states, encoder_hidden_states=None, attention_mask=None, temb=None, **kw):
            if temb is not None:
                kw["temb"] = temb
            out = self.inner(attn, hidden_states, encoder_hidden_states, attention_mask, **kw)
            c = self.ctl
            if c.face is not None or not c.contexts or encoder_hidden_states is None or hidden_states.ndim != 3:
                return out
            B, L, _ = hidden_states.shape
            n = B // 2 if c.cfg and B % 2 == 0 else B
            W = c.weights(L, hidden_states.device, out.dtype)
            if W is None:
                return out
            hs = hidden_states[B - n:]
            ip = None
            if isinstance(encoder_hidden_states, tuple):
                ip = [e[B - n:] for e in encoder_hidden_states[1]] if encoder_hidden_states[1] is not None else None
            res = out[B - n:] * W[0][None, :, None]
            for i, ctx in enumerate(c.contexts):
                t = ctx.to(hs.device, hs.dtype).expand(n, -1, -1)
                e = (t, ip) if isinstance(encoder_hidden_states, tuple) else t
                c.cur = i
                try:
                    res = res + self.inner(attn, hs, e, None, **kw) * W[i + 1][None, :, None]
                finally:
                    c.cur = -1
            return torch.cat([out[:B - n], res], 0)

    return RegionalAttn()


def _regional_lora_hooks(unet, ctl: RegionCtl, pairs: list[tuple[str, int]]) -> list:
    """Regional LoRA: Die Wirkung einer LoRA (Ausgabe ihrer lora_B-Schicht) wird mit der Maske ihres Bereichs
    multipliziert – außerhalb bleibt das Modell unverändert. Bild-Schichten (Faltungen, Self-Attention,
    Feed-Forward) werden räumlich maskiert; die Text-Schlüssel/-Werte der Cross-Attention (to_k/to_v)
    wirken nur, während der Text des eigenen Bereichs verarbeitet wird."""
    try:
        from peft.tuners.lora import LoraLayer
    except Exception:
        return []
    handles = []

    def spatial(ridx):
        def hook(_mod, _inp, out):
            if out.ndim == 4:  # Faltung [B, C, H, W]
                return out * ctl.lora_mask(ridx, out.shape[2], out.shape[3], out.device, out.dtype)[None, None]
            if out.ndim == 3:  # Token [B, H·W, C]
                hw = ctl._hw(out.shape[1])
                if hw is None:
                    return out
                return out * ctl.lora_mask(ridx, hw[0], hw[1], out.device, out.dtype).reshape(1, -1, 1)
            return out  # [B, C] (Zeit-Einbettung) bleibt global
        return hook

    def text_kv(ridx):
        def hook(_mod, _inp, out):
            if ctl.face is not None:
                return out if ctl.face == ridx else out * 0
            return out if ctl.cur == ridx else out * 0
        return hook

    for name, mod in unet.named_modules():
        if not isinstance(mod, LoraLayer) or not hasattr(mod, "lora_B"):
            continue
        kv = ".attn2.to_k" in name or ".attn2.to_v" in name
        for adapter, ridx in pairs:
            if adapter in mod.lora_B:
                handles.append(mod.lora_B[adapter].register_forward_hook(text_kv(ridx) if kv else spatial(ridx)))
    return handles


# ---------------------------------------------------------------- Modelldateien lesen
def _safetensors_pread():
    """safetensors-Dateien normal lesen statt in den Speicher einzublenden (mmap).

    Beim Einblenden einer 7-GB-Modelldatei reserviert Windows Speicher für eine private Kopie. Ist der
    Arbeitsspeicher samt Auslagerungsdatei knapp, stürzte der Server dabei ohne Meldung ab („access violation“
    in load_file). Beim normalen Lesen gibt es stattdessen einen lesbaren Speicherfehler – und es ist nicht
    langsamer. Gilt für alles, was über safetensors.torch.load_file lädt (Modell, LoRAs). Braucht safetensors ≥ 0.8."""
    import inspect
    import safetensors.torch as st
    orig = st.load_file
    if getattr(orig, "_wai_pread", False) or "backend" not in inspect.signature(orig).parameters:
        return

    def load_file(filename, device="cpu", backend=None, **kw):
        return orig(filename, device=device, backend=backend or "pread", **kw)
    load_file._wai_pread = True
    st.load_file = load_file


# ---------------------------------------------------------------- Foto + Charakter
PHOTOCHAR_TARGET = 1024 * 1024  # Ausschnitt wird für die Generierung auf etwa diese Fläche skaliert


def photochar_plan(size: tuple[int, int], mask: Image.Image, padding: int | None = None, blur: int = 8,
                   target: int = PHOTOCHAR_TARGET, budget: int = MAX_PIXELS) -> dict:
    """Ausschnitt um die Maske (+Rand) im vollen Foto und Generierungsgröße dafür.

    Der Rand wächst bei Bedarf, damit die weichgezeichnete Maske (Weichzeichnung in Quellpixeln) am Rand des
    Ausschnitts sicher 0 ist – sonst entstünde beim Einsetzen eine sichtbare Kante."""
    W, H = size
    bbox = mask.convert("L").point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox is None:
        raise RuntimeError("Die Maske ist leer – bitte den Bereich um den Charakter markieren.")
    bx0, by0, bx1, by1 = bbox
    bw, bh = bx1 - bx0, by1 - by0
    pad = int(padding) if padding not in (None, "") else max(32, int(0.2 * max(bw, bh)))
    pad = max(0, pad)

    def span(a0, a1, length, limit):
        """Intervall [a0, a1) auf mindestens length verlängern (mittig) und ins Bild schieben."""
        if a1 - a0 < length:
            g = length - (a1 - a0)
            a0, a1 = a0 - g / 2, a1 + g / 2
        if a0 < 0:
            a1, a0 = a1 - a0, 0
        if a1 > limit:
            a0, a1 = a0 - (a1 - limit), limit
        return max(0, int(math.floor(a0))), min(limit, int(math.ceil(a1)))

    for _ in range(6):
        x0, x1 = span(bx0 - pad, bx1 + pad, 0, W)
        y0, y1 = span(by0 - pad, by1 + pad, 0, H)
        cw, ch = x1 - x0, y1 - y0
        # extremes Seitenverhältnis vermeiden (höchstens 2:1) – das Modell malt sonst schlecht
        if cw > 2 * ch:
            y0, y1 = span(y0, y1, cw / 2, H)
        elif ch > 2 * cw:
            x0, x1 = span(x0, x1, ch / 2, W)
        cw, ch = x1 - x0, y1 - y0
        k = math.sqrt(target / max(1.0, cw * ch))
        gw, gh = snap(cw * k), snap(ch * k)
        if gw * gh > budget:
            gw, gh = Engine._fit(cw * k, ch * k, budget)
        scale = min(gw / cw, gh / ch)
        blur_src = blur / scale if blur > 0 else 0.0
        need = int(math.ceil(3 * blur_src)) + 4 if blur > 0 else 0
        if need <= pad:
            break
        pad = need
    return {"box": (x0, y0, x1, y1), "size": (gw, gh), "blur_src": blur_src, "padding": pad}


def photochar_alpha(mask: Image.Image, box: tuple[int, int, int, int], blur_src: float) -> Image.Image:
    """Weiche Maske (Quellauflösung) des Ausschnitts zum Einsetzen; an Innenkanten des Ausschnitts sicher 0."""
    W, H = mask.size
    a = mask.convert("L").crop(box)
    if blur_src > 0:
        a = a.filter(ImageFilter.GaussianBlur(blur_src))
    x0, y0, x1, y1 = box
    w, h = a.size
    edges = [(0, 0, w, 1) if y0 > 0 else None, (0, h - 1, w, h) if y1 < H else None,
             (0, 0, 1, h) if x0 > 0 else None, (w - 1, 0, w, h) if x1 < W else None]
    for e in edges:
        if e:
            a.paste(0, e)
    return a


def photochar_paste(full: Image.Image, gen: Image.Image, box: tuple[int, int, int, int], alpha: Image.Image) -> Image.Image:
    """Generierten Ausschnitt auf Ausschnittgröße bringen und mit weicher Maske ins volle Foto setzen.
    Pixel mit Maske 0 bleiben exakt erhalten."""
    x0, y0, x1, y1 = box
    region = full.crop(box)
    g = gen.convert(region.mode).resize(region.size, Image.LANCZOS)
    out = full.copy()
    out.paste(Image.composite(g, region, alpha), (x0, y0))
    return out


# ---------------------------------------------------------------- Engine
def is_chat(job: dict) -> bool:
    """Auftrag des Chats (kein Bild)? Er taucht in keiner Bild-Liste auf und meldet nichts."""
    return (job.get("params") or {}).get("mode") == "chat"


# Was in der Leiste oben steht, während ein Auftrag des Chats läuft: nur die Art der Arbeit, nie etwas aus dem Chat
CHAT_STATE = {"zug": "Chat antwortet", "szene": "Chat antwortet", "probe": "Chat antwortet", "impuls": "Chat schreibt", "foto": "Chat malt ein Bild",
              "figur": "Chat arbeitet an einer Figur", "vorschau": "Chat malt eine Vorschau", "ruhe": "Chat prüft in Ruhe", "notiz": "Chat merkt sich etwas", "treffen": "Chat merkt sich etwas"}


def _state(job: dict) -> str:
    return CHAT_STATE.get(job["params"].get("kind"), "Chat arbeitet") if is_chat(job) else "generiert"


class Engine:
    def __init__(self):
        self.pipe = None
        self.worked = 0.0  # wann zuletzt ein Auftrag fertig wurde, der nicht zum Chat gehört
        self.ckpt_name: str | None = None
        self.guest: str | None = None  # Name des Modells, mit dem gerade der Chat malt (chat/studio.py)
        self.device = "cpu"
        self.dtype = None
        self.compel = None
        self.base_sched_config = None
        self.loaded_loras: dict[str, str] = {}
        self.ip_variant: str | None = None
        self.controlnets: dict = {}
        self.depth_estimator = None
        self.low_vram = False
        self.mac_save = False  # Mac mit wenig Speicher: Aufmerksamkeit und VAE in Stücken (siehe _mac_save_on)
        self.vpred = False
        self.family = None
        self.jobs: dict[str, dict] = {}
        self.order: list[str] = []
        self.q = JobQueue()
        self._current: dict | None = None       # laufender Auftrag
        self.state = "bereit"
        self._lock = threading.Lock()
        # Grafikkarte: Worker (Generierung, Entladen) und Steuerbild-Vorschau (Tiefe) nie gleichzeitig
        self._gpu = threading.RLock()
        self._empty_cond: dict = {}
        self._lora_state: tuple = ((), (), {})  # (Adapter, Gewichte, Adapter -> Bereich)
        self._te_key = None                     # welcher Bereich gerade in den Text-Encodern aktiv ist
        self._cn_idle = 0
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------------------------------------------------- Status
    def info(self) -> dict:
        import importlib.util
        d = {"loaded": self.pipe is not None, "checkpoint": self.ckpt_name, "state": self.state,
             "vpred": self.vpred, "family": self.family,
             "device": self.device, "loras_in_memory": list(dict(self.loaded_loras).values()),
             "ip_adapter": self.ip_variant, "queue": self._queued(), "gpu": None, "mac_save": self.mac_save,
             "other": self._other_info()}
        if importlib.util.find_spec("torch"):
            from . import gpu
            d["gpu"] = gpu.info()
        from .sysinfo import memory
        d["ram"] = memory()
        return d

    def _other_info(self) -> dict | None:
        """Für die Anzeige oben: ein anderes Modell als das der Bildseite, geladen oder zuletzt benutzt (Sprachmodell, Video, Fotomodell des Chats).
        None: Dort gehört das Bild-Modell hin. load: Lässt es sich von dort aus laden?"""
        from .chat import packages
        if self.guest:
            return {"name": self.guest, "loaded": True, "load": False}
        if self.pipe is not None:
            return None
        m, v = sys.modules.get(__package__ + ".chat.llm"), sys.modules.get(__package__ + ".video")
        now = "llm:" + str(m.LLM.model) if m is not None and m.LLM.alive() and m.LLM.model else "video:" + str(v._pipe_id) if v is not None and v._pipe is not None else ""
        kind, _, mid = (now or str(load_config().get("last_model") or "")).partition(":")
        if kind == "foto":
            return {"name": packages.PHOTO["name"], "loaded": False, "load": False}
        if kind == "llm" and mid in packages.PACKAGES and (now or packages.installed(mid)):
            return {"name": packages.PACKAGES[mid].get("short") or packages.PACKAGES[mid]["name"], "loaded": bool(now), "load": True}
        if kind == "video" and v is not None and mid in v.MODELS and (now or v.installed(mid)):
            return {"name": v.MODELS[mid]["name"], "loaded": bool(now), "load": True}
        return None

    # ---------------------------------------------------- Jobs
    def submit(self, params: dict, prio: int = NORMAL) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "status": "wartet", "step": 0, "total": 1, "preview": None,
               "images": [], "error": None, "message": "In Warteschlange", "params": params,
               "created": time.time(), "cancel": False, "current": 0, "count": int(params.get("batch", 1)),
               "control_preview": None, "faces": None, "warnings": [], "prio": prio}  # Schlüssel vorab: Abfragen laufen parallel
        with self._lock:
            self.jobs[job_id] = job
            self.order.append(job_id)
            # alte Jobs aufräumen – nur erledigte, nie wartende oder laufende
            if len(self.order) > 200:
                drop = [j for j in self.order if self.jobs.get(j, {}).get("status") not in ("wartet", "läuft")]
                for j in drop[:len(self.order) - 200]:
                    self.jobs.pop(j, None)
                    self.order.remove(j)
        self.q.put(job_id, prio)
        self._make_way(prio)
        return job_id

    def _make_way(self, prio: int = NORMAL):
        """Hintergrund-Aufträge des Chats weichen allem anderen: abbrechen, der Worker reiht sie wieder ein."""
        with self._lock:
            cur = self._current
            if prio >= LOW or cur is None or cur["prio"] != LOW:
                return
            cur["yield"] = True
        self._chat_llm("interrupt")

    @staticmethod
    def _chat_llm(action: str):
        """Sprachmodell des Chats beenden (stop) oder seine Anfrage abbrechen (interrupt) – falls es je geladen wurde."""
        m = sys.modules.get(__package__ + ".chat.llm")
        if m is not None:
            getattr(m.LLM, action)()

    def _queued(self) -> int:
        """Wartende Aufträge für die Leiste oben, ohne die des Chats."""
        with self._lock:
            return sum(1 for j in self.jobs.values() if j["status"] == "wartet" and not j["cancel"] and not is_chat(j))

    def waiting(self, key: str) -> int:
        """Wie viele wartende/laufende Aufträge diesen Parameter gesetzt haben (z. B. „lora_preview“)."""
        with self._lock:
            return sum(1 for j in self.jobs.values() if j.get("status") in ("wartet", "läuft")
                       and not j.get("cancel") and (j.get("params") or {}).get(key))

    def get_job(self, job_id: str) -> dict | None:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return None
            snap = dict(job)  # Kopie in einem Schritt – der Worker kann währenddessen Schlüssel ergänzen
            if snap.get("status") == "wartet":  # Platz in der Warteschlange (1 = als Nächstes)
                waiting = sorted((j for j in self.jobs.values() if j.get("status") == "wartet" and not j.get("cancel")),
                                 key=lambda j: j.get("prio", NORMAL))
                snap["queue_pos"] = next((i + 1 for i, j in enumerate(waiting) if j is job), None)
        return {k: v for k, v in snap.items() if k not in ("params", "cancel", "yield", "prio")}

    def chat_job(self, job_id: str) -> bool:
        with self._lock:
            j = self.jobs.get(job_id)
        return bool(j and is_chat(j))

    def cancel(self, job_id: str):
        with self._lock:
            job = self.jobs.get(job_id)
        if job:
            self._cancel([job])

    def cancel_all(self):
        """Alle Bilder, Videos und Trainings abbrechen (der Chat hat eigene Knöpfe)."""
        with self._lock:
            jobs = [j for j in self.jobs.values() if not is_chat(j)]
        self._cancel(jobs)

    def _cancel(self, jobs: list[dict]):
        """Wartende sind sofort abgebrochen, laufende beim nächsten Schritt. Der Übergang „wartet“ → … geschieht nur
        unter _lock: So gewinnt immer genau einer, der Abbruch oder der Worker."""
        ended, chat = [], False
        with self._lock:
            for j in jobs:
                if j["status"] == "wartet":
                    j.update(cancel=True, status="abgebrochen", message="Abgebrochen")
                    ended.append(j)
                elif j["status"] == "läuft":
                    j["cancel"] = True
                    chat = chat or is_chat(j)
        if chat:
            self._chat_llm("interrupt")
        for j in ended:
            self.q.remove(j["id"])
            self._finish(j)

    def unload(self):
        self.q.put("__unload__")
        self._make_way()

    def _finish(self, job: dict):
        """Auftrag ist zu Ende (fertig, Fehler oder abgebrochen). Nie unter _lock aufrufen."""
        # Die letzten 200 Aufträge bleiben für die Statusabfrage im Speicher – ohne ihre großen Teile:
        # Eingabebilder (Bild → Bild, Maske, Referenz, Pose, Video-Startbild) und die Zwischenvorschau
        job["preview"] = None
        pp = job.get("params") or {}
        for k in ("image", "init_image", "mask", "pose_image"):
            pp.pop(k, None)
        for k in ("ip", "controlnet"):
            if isinstance(pp.get(k), dict):
                pp[k] = {kk: vv for kk, vv in pp[k].items() if kk not in ("images", "image")}
        if not is_chat(job):
            self.worked = time.time()  # solange an Bildern gearbeitet wird, melden sich die Figuren im Chat nicht
        else:  # Ergebnis steht in der Datenbank des Chats
            with self._lock:
                self.jobs.pop(job["id"], None)
                if job["id"] in self.order:
                    self.order.remove(job["id"])
            try:
                from .chat import jobs
                jobs.finished(job)
            except Exception as e:  # noqa: BLE001 – darf nie den Arbeits-Thread beenden
                print("[Chat]", type(e).__name__, e)

    def _worker(self):
        while True:
            job_id, prio = self.q.get()
            if job_id == "__unload__":
                try:
                    with self._gpu:
                        self._chat_llm("stop")
                        self._free()
                        from . import video
                        video.unload()
                except Exception as e:  # noqa: BLE001
                    print("Entladen:", e)
                self.q.done(prio)
                continue
            with self._lock:
                job = self.jobs.get(job_id)
                if not job or job["status"] != "wartet":
                    continue  # inzwischen abgebrochen
                job["status"], self._current = "läuft", job
            self.state = _state(job)
            t0, again = time.time(), False
            try:
                with self._gpu:
                    self._run_job(job)
                again = self._again(job)
                if again:
                    continue
                if job["status"] == "läuft":
                    job["status"] = "abgebrochen" if job["cancel"] else "fertig"
                    job["message"] = "Abgebrochen" if job["cancel"] else "Fertig"
                    if job.get("warnings"):
                        job["message"] += " · " + " · ".join(job["warnings"])
            except Exception as e:
                traceback.print_exc()
                msg = str(e)
                if "MPS backend out of memory" in msg:
                    msg = ("Zu wenig Speicher auf dem Mac. Hilft: kleinere Bildgröße (z. B. 832×832), 1 Bild pro "
                           "Durchgang, ohne Hires-Fix, weniger LoRAs, Referenzbild/Pose weglassen, andere Programme "
                           "schließen. „Mac: Speicher sparen“ (Einstellungen → Generieren) sollte an sein.")
                    from . import gpu
                    gpu.empty_cache()
                job["status"], job["error"], job["message"] = "fehler", msg, f"Fehler: {msg}"
            finally:
                self.state = "bereit"
                with self._lock:
                    self._current = None
                if not again:
                    self._finish(job)
                if not is_chat(job):
                    from . import gpu
                    gpu.empty_cache()
                self.q.done(prio)
            try:
                from . import notify
                notify.job_done(job, t0)
            except Exception as e:  # noqa: BLE001 – eine Meldung darf nie den Arbeits-Thread beenden
                print("Benachrichtigung:", e)

    def _again(self, job: dict) -> bool:
        """Wurde ein Chat-Auftrag unterbrochen, ohne dass ihn jemand abgebrochen hat (ein Bild geht vor), kommt er
        zurück an die Spitze seiner Stufe."""
        with self._lock:
            job.pop("yield", None)
            if not job.pop("yielded", False) or job["cancel"]:
                return False
            job["status"], job["message"] = "wartet", "In Warteschlange"
        self.q.put(job["id"], job["prio"], front=True)
        return True

    # ---------------------------------------------------- Modell
    def _free(self):
        import gc
        self.pipe = self.compel = None
        self.builtin_vae = None
        self.vae_choice = None
        self._empty_cond = {}
        self._lora_state = ((), (), {})
        self._te_key = None
        self.ckpt_name = None
        self.loaded_loras.clear()
        self.ip_variant = None
        self.controlnets = {}
        self.depth_estimator = None
        self.face_det = None
        self._cn_idle = 0
        try:
            from . import translate
            translate.unload()  # Übersetzungsmodelle (je ~300 MB)
        except Exception:
            pass
        gc.collect()
        from . import gpu
        gpu.empty_cache()

    def _ensure_model(self, job: dict, wanted: str | None):
        _safetensors_pread()
        cfg = load_config()
        name = wanted or chosen_checkpoint(cfg)
        if not name:
            raise RuntimeError("Kein Modell gefunden. Im Update-Center WAI herunterladen oder unter "
                               "Einstellungen einen vorhandenen Modell-Ordner einbinden.")
        path = find_checkpoint(name)
        if path is None:
            raise RuntimeError(f"Modell '{name}' nicht gefunden.")
        low_vram = bool(cfg.get("low_vram"))
        if self.pipe is not None and self.ckpt_name == name and self.low_vram == low_vram:
            self.mac_save = self._mac_save_on(cfg)
            self._place_te()
            if self._vae_choice(cfg) != getattr(self, "vae_choice", None):
                job["message"] = "Wechsle VAE …"
                self._set_vae(self.pipe, cfg, job=job)  # nur den VAE tauschen, Modell bleibt geladen
            return
        job["message"] = f"Lade Modell {name} … (beim ersten Mal dauert das etwas)"
        self.state = "lädt Modell"
        self._free()

        import torch
        from diffusers import AutoencoderKL, StableDiffusionXLPipeline

        if torch.cuda.is_available():
            self.device, self.dtype = "cuda", torch.float16
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            self.device, self.dtype = "mps", torch.float16
        else:
            self.device, self.dtype = "cpu", torch.float32

        from .models import checkpoint_info
        info = checkpoint_info(path)
        # BF16-Checkpoints (z. B. NoobAI) erst im Originalformat laden und dann Schicht für Schicht
        # umwandeln – eine Komplett-Umwandlung beim Laden braucht sonst den doppelten Arbeitsspeicher (~15 GB).
        load_dtype = torch.bfloat16 if info["dtype"] == "BF16" and self.dtype == torch.float16 else self.dtype
        pipe = StableDiffusionXLPipeline.from_single_file(str(path), torch_dtype=load_dtype)
        import gc
        gc.collect()
        if load_dtype != self.dtype:
            for comp in (pipe.unet, pipe.text_encoder, pipe.text_encoder_2, pipe.vae):
                if self.device == "cuda" and not low_vram:
                    comp.to(self.device)  # erst auf die GPU, dort umwandeln – spart RAM
                comp.to(dtype=self.dtype)
                gc.collect()
        self.vpred = info["vpred"]
        self.family = info["family"]
        self.low_vram = low_vram and self.device == "cuda"
        self.mac_save = self._mac_save_on(cfg)
        # VAE aus dem Checkpoint, für „Im Modell enthalten“. Eigene Kopie der Gewichte: Sie zeigen sonst in die
        # eingeblendete Modelldatei – bleibt der VAE (bei fp16-fix) als Reserve im Arbeitsspeicher, hielte er die
        # ganze Datei (~6,5 GB) belegt, obwohl das Modell längst auf der Grafikkarte liegt.
        for t in list(pipe.vae.parameters()) + list(pipe.vae.buffers()):
            if t.device.type == "cpu":
                t.data = t.data.clone()
        self.builtin_vae = pipe.vae
        self._set_vae(pipe, cfg, place=False, job=job)
        if self.low_vram:
            pipe.enable_model_cpu_offload()
        else:
            pipe.to(self.device)
        pipe.set_progress_bar_config(disable=True)
        self.pipe = pipe
        self.ckpt_name = name
        remember_model("")
        self.base_sched_config = dict(pipe.scheduler.config)
        if self.vpred:
            # v-prediction-Modelle (NoobAI V-Pred): Zero-Terminal-SNR, "trailing"-Zeitschritte
            self.base_sched_config.update(prediction_type="v_prediction", rescale_betas_zero_snr=True,
                                          timestep_spacing="trailing")
        self.compel = self._make_compel()
        self._place_te()

    def _make_compel(self):
        """Compel für die aktuellen Text-Encoder – merkt sich deren Gerät, daher nach einem Umzug neu anlegen."""
        pipe = self.pipe
        try:
            from compel import Compel, ReturnedEmbeddingsType
            return Compel(
                tokenizer=[pipe.tokenizer, pipe.tokenizer_2],
                text_encoder=[pipe.text_encoder, pipe.text_encoder_2],
                returned_embeddings_type=ReturnedEmbeddingsType.PENULTIMATE_HIDDEN_STATES_NON_NORMALIZED,
                requires_pooled=[False, True],
                truncate_long_prompts=False,
            )
        except Exception as e:
            print("Compel nicht verfügbar – lange Prompts werden gekürzt:", e)
            return None

    def _mac_save_on(self, cfg: dict) -> bool:
        """Mac-Sparmodus: nur mit Apple-Chip. Einstellung „mac_save“: True/False, sonst automatisch bei
        höchstens 16 GB Arbeitsspeicher (Programm, macOS und Modell teilen sich denselben Speicher)."""
        if self.device != "mps":
            return False
        v = cfg.get("mac_save")
        if isinstance(v, bool):
            return v
        from .sysinfo import memory
        total = (memory() or {}).get("total") or 0
        return 0 < total <= 16.5

    def _place_te(self):
        """Mac-Sparmodus: die beiden Text-Encoder (~1,6 GB) rechnen auf dem Prozessor. Sie laufen nur kurz pro
        Prompt; der Grafikteil hat auf dem Mac eine feste Obergrenze (MPS), normaler Arbeitsspeicher kann von
        macOS komprimiert bzw. ausgelagert werden. LoRA-Anteile in den Text-Encodern wandern mit."""
        if self.pipe is None or self.device != "mps":
            return
        # ohne Compel rechnet die Pipeline den Prompt selbst – dann alles auf einem Gerät lassen
        target = "cpu" if self.mac_save and self.compel is not None else self.device
        moved = False
        for te in (self.pipe.text_encoder, self.pipe.text_encoder_2):
            if te is not None and te.device.type != target:
                te.to(target)
                moved = True
        if not moved:
            return
        self._empty_cond = {}
        self.compel = self._make_compel()
        from . import gpu
        gpu.empty_cache()

    def _slice_attention(self):
        """Mac-Sparmodus: Aufmerksamkeit im UNet in Stücken rechnen – kleinere Speicherspitzen, etwas langsamer.
        Nur über den Standard-Prozessoren (IP-Adapter bringt eigene mit, die bleiben unangetastet)."""
        try:
            from diffusers.models.attention_processor import AttnProcessor, AttnProcessor2_0, SlicedAttnProcessor
            unet = self.pipe.unet
            procs = list(unet.attn_processors.values())
            if self.mac_save:
                if self.ip_variant is None and all(isinstance(p, (AttnProcessor, AttnProcessor2_0)) for p in procs):
                    unet.set_attention_slice("auto")
            elif procs and all(isinstance(p, SlicedAttnProcessor) for p in procs):
                unet.set_attn_processor(AttnProcessor2_0())  # Sparmodus ausgeschaltet -> wieder normal
        except Exception as e:
            print("Aufmerksamkeit in Stücken nicht möglich:", e)

    # ---------------------------------------------------- VAE
    @staticmethod
    def _vae_choice(cfg: dict) -> str:
        v = cfg.get("vae") or ""
        return v if v else ("fp16fix" if cfg.get("vae_fp16_fix") else "builtin")

    def _set_vae(self, pipe, cfg: dict, place: bool = True, job: dict | None = None):
        """VAE setzen: im Modell enthalten, SDXL fp16-fix oder eine Datei aus models/vae.
        Normale SDXL-VAEs laufen in fp16 über (schwarze Bilder) – sie dekodieren daher in fp32 (force_upcast).
        Lässt sich ein VAE nicht laden, bleibt der VAE aus dem Modell – mit Hinweis statt Fehler (sonst würde
        das gerade geladene Modell bei jedem Auftrag verworfen und neu geladen)."""
        import torch
        from diffusers import AutoencoderKL
        from .models import find_vae
        choice = self._vae_choice(cfg)
        fp16 = self.dtype == torch.float16
        vae, label, warn = None, choice, None
        if choice == "fp16fix" and fp16:
            try:
                vae = AutoencoderKL.from_pretrained("madebyollin/sdxl-vae-fp16-fix", torch_dtype=self.dtype)
                vae.config.force_upcast = False
                label = "SDXL fp16-fix"
            except Exception as e:
                traceback.print_exc()
                vae, warn = None, f"VAE „SDXL fp16-fix“ nicht ladbar ({str(e)[:120]}) – nutze den VAE aus dem Modell"
        elif choice not in ("builtin", "fp16fix"):
            path = find_vae(choice)
            if path is None:
                warn = f"VAE „{choice}“ nicht gefunden – nutze den VAE aus dem Modell"
            else:
                try:
                    try:
                        # Konfiguration vom (ohnehin zwischengespeicherten) SDXL-VAE, Gewichte aus der Datei
                        vae = AutoencoderKL.from_single_file(str(path), config="madebyollin/sdxl-vae-fp16-fix",
                                                             torch_dtype=self.dtype)
                    except Exception:
                        vae = AutoencoderKL.from_single_file(str(path), torch_dtype=self.dtype)
                    # fp16-fix-Varianten dürfen in fp16 bleiben, alle anderen dekodieren sicher in fp32
                    vae.config.force_upcast = fp16 and "fp16" not in path.name.lower()
                    label = path.name
                except Exception as e:
                    traceback.print_exc()
                    vae, warn = None, f"VAE „{path.name}“ ist defekt oder passt nicht ({str(e)[:120]}) – nutze den VAE aus dem Modell"
        if warn:
            print(warn)
            if job is not None:
                job.setdefault("warnings", []).append(warn)
                job["message"] = warn
        if vae is None:
            vae = getattr(self, "builtin_vae", None) or pipe.vae
            label = "im Modell enthalten"
        if place and not self.low_vram:
            vae.to(self.device)
        if self.low_vram and place:
            pipe.vae = vae
            pipe.enable_model_cpu_offload()  # Offload-Hooks für den neuen VAE neu setzen
        else:
            pipe.vae = vae
        if vae is not getattr(self, "builtin_vae", None) and getattr(self, "builtin_vae", None) is not None and place:
            self.builtin_vae.to("cpu")  # ungenutzten Modell-VAE aus dem Grafikspeicher
        pipe.vae.enable_slicing()
        self.vae_choice, self.vae_label = choice, label
        print("VAE:", label)

    # ---------------------------------------------------- Bausteine
    def _scheduler(self, name: str):
        from diffusers import (DDIMScheduler, DPMSolverMultistepScheduler, DPMSolverSinglestepScheduler,
                               EulerAncestralDiscreteScheduler, EulerDiscreteScheduler, HeunDiscreteScheduler,
                               LMSDiscreteScheduler, UniPCMultistepScheduler)
        c = self.base_sched_config
        table = {
            "Euler a": (EulerAncestralDiscreteScheduler, {}),
            "Euler": (EulerDiscreteScheduler, {}),
            "DPM++ 2M": (DPMSolverMultistepScheduler, {}),
            "DPM++ 2M Karras": (DPMSolverMultistepScheduler, {"use_karras_sigmas": True}),
            "DPM++ 2M SDE Karras": (DPMSolverMultistepScheduler, {"use_karras_sigmas": True, "algorithm_type": "sde-dpmsolver++"}),
            "DPM++ SDE Karras": (DPMSolverSinglestepScheduler, {"use_karras_sigmas": True}),
            "UniPC": (UniPCMultistepScheduler, {}),
            "DDIM": (DDIMScheduler, {}),
            "Heun": (HeunDiscreteScheduler, {}),
            "LMS Karras": (LMSDiscreteScheduler, {"use_karras_sigmas": True}),
        }
        cls, kw = table.get(name, table["Euler a"])
        return cls.from_config(c, **kw)

    def _apply_loras(self, loras: list[dict], n_regions: int = 0, keep: bool = True) -> dict:
        """Lädt/aktiviert die LoRAs. Bereichs-LoRAs (gültiger „region“-Index) wirken in den Text-Encodern nur
        beim Text ihres eigenen Bereichs (siehe _te_region), im UNet per Maske (_regional_lora_hooks)."""
        names, weights, amap, region, loaded_new = [], [], {}, {}, False
        for l in loras or []:
            fname = l.get("name")
            lpath = find_lora(fname) if fname else None
            if lpath is None:
                raise RuntimeError(f"LoRA nicht gefunden: {fname}")
            adapter = adapter_name(fname, lpath)
            if adapter not in self.loaded_loras:
                try:
                    src = _lora_source(lpath)
                    if isinstance(src, dict):
                        self.pipe.load_lora_weights(src, adapter_name=adapter)
                    else:
                        self.pipe.load_lora_weights(str(lpath.parent), weight_name=lpath.name, adapter_name=adapter)
                except Exception as e:
                    try:
                        self.pipe.delete_adapters(adapter)  # halb registrierten Adapter wieder entfernen
                    except Exception:
                        pass
                    msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
                    raise RuntimeError(f"LoRA '{fname}' konnte nicht geladen werden (inkompatibel?): {msg[:200]}") from e
                self.loaded_loras[adapter] = fname
                loaded_new = True
            else:
                self.loaded_loras[adapter] = self.loaded_loras.pop(adapter)  # zuletzt benutzt -> ans Ende
            amap[fname] = adapter
            r = l.get("region")
            r = int(r) if r is not None and str(r).lstrip("-").isdigit() and 0 <= int(r) < n_regions else None
            if adapter not in names:
                names.append(adapter)
                weights.append(float(l.get("weight", 1.0)))
                region[adapter] = r
            elif r is None:
                region[adapter] = None  # einmal global gewählt -> wirkt global
        state = (tuple(names), tuple(weights), region)
        if state != self._lora_state or loaded_new:
            self._empty_cond = {}  # Leer-Embedding hängt von den aktiven LoRAs ab
            self._te_key = None
        self._lora_state = state
        if names:
            self.pipe.enable_lora()
            self._te_region(-1)
        elif self.loaded_loras:
            self.pipe.disable_lora()
            self._te_key = None
        # Speicher: höchstens LORA_POOL LoRAs behalten, die am längsten unbenutzten zuerst entfernen
        unused = [a for a in self.loaded_loras if a not in names]
        # Kein Vorrat bei wenig Speicher und bei Vorschau-Aufträgen („Vorschau für alle“: jede LoRA nur einmal –
        # sonst liegen ständig mehrere fremde LoRAs im Grafikspeicher, was kleinere Karten überlaufen lässt)
        pool = 0 if (self.mac_save or self.low_vram or not keep) else LORA_POOL
        drop = unused[:max(0, len(self.loaded_loras) - max(pool, len(names)))]
        # geänderte Dateien (neuer Hash, gleicher Name) sofort entfernen
        drop += [a for a in unused if a not in drop and self.loaded_loras[a] in amap]
        if drop:
            try:
                self.pipe.delete_adapters(drop)
            except Exception as e:
                print("LoRA-Adapter nicht entfernt:", e)
            for a in drop:
                self.loaded_loras.pop(a, None)
            import gc
            gc.collect()
        return amap

    def _te_region(self, ridx: int):
        """Adapter-Gewichte setzen: UNet immer mit allen aktiven LoRAs; in den Text-Encodern wirken globale
        LoRAs immer, Bereichs-LoRAs nur für ihren Bereich ridx (-1 = Hauptprompt/Negativ -> keine)."""
        names, weights, region = self._lora_state
        if not names:
            return
        key = ridx if any(region.get(a) == ridx for a in names) else -1  # -1: alle Bereichs-LoRAs aus
        if key == self._te_key:
            return
        parts = self.pipe.get_list_adapters()
        ws = []
        for a, w in zip(names, weights):
            r = region.get(a)
            if r is None:
                ws.append(w)
                continue
            # nur Teile angeben, die die LoRA wirklich hat (sonst Warnungen von diffusers)
            d = {c: (w if c == "unet" or r == ridx else 0.0)
                 for c in ("unet", "text_encoder", "text_encoder_2") if a in parts.get(c, ())}
            ws.append(d or w)
        self.pipe.set_adapters(list(names), adapter_weights=ws)
        self._te_key = key

    def _setup_ip_adapter(self, ip: dict | None, job: dict):
        wanted = ip.get("variant", "plus-face") if ip and ip.get("images") else None
        if wanted == self.ip_variant:
            if wanted:
                self.pipe.set_ip_adapter_scale(float(ip.get("scale", 0.35)))
            return
        if self.ip_variant:
            self.pipe.unload_ip_adapter()
            self.ip_variant = None
        if wanted:
            job["message"] = "Lade IP-Adapter … (erster Start lädt ca. 3 GB herunter)"
            self.pipe.load_ip_adapter("h94/IP-Adapter", subfolder="sdxl_models",
                                      weight_name=IP_ADAPTERS[wanted][1],
                                      image_encoder_folder="models/image_encoder")
            if not self.low_vram:
                self.pipe.to(self.device)
                self._place_te()
            self.ip_variant = wanted
            self.pipe.set_ip_adapter_scale(float(ip.get("scale", 0.35)))

    def _controlnet(self, kind: str, job: dict):
        self._cn_idle = 0
        if kind not in self.controlnets:
            from diffusers import ControlNetModel
            self._release_controlnet()  # nur ein ControlNet im Speicher – altes zuerst freigeben
            job["message"] = f"Lade ControlNet '{CONTROLNETS[kind][0]}' … (erster Start lädt mehrere GB)"
            cn = ControlNetModel.from_pretrained(CONTROLNETS[kind][1], torch_dtype=self.dtype)
            if not self.low_vram:
                cn.to(self.device)
            self.controlnets = {kind: cn}
        return self.controlnets[kind]

    def _release_controlnet(self, depth: bool = False):
        """ControlNet (und auf Wunsch den Tiefenschätzer) aus Grafik- und Arbeitsspeicher entfernen."""
        if not self.controlnets and not (depth and self.depth_estimator is not None):
            return
        self.controlnets = {}
        if depth:
            self.depth_estimator = None
        import gc
        gc.collect()
        from . import gpu
        gpu.empty_cache()

    def preprocess_control(self, img: Image.Image, mode: str) -> Image.Image:
        if mode == "canny":
            import numpy as np
            try:
                import cv2
                arr = cv2.Canny(np.array(img.convert("L")), 100, 200)
            except ImportError:
                arr = np.array(img.convert("L").filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0))
            return Image.fromarray(arr).convert("RGB")
        if mode == "invert":
            return ImageOps.invert(img.convert("RGB"))
        if mode == "depth":
            # Vorschau (Server-Thread) und Generierung (Worker) teilen sich die Grafikkarte – nacheinander
            self.q.done(NORMAL)  # Ruhezeit: Was gleich im Hintergrund unterbrochen wird, drängelt sich nicht sofort wieder vor
            self._make_way()
            if not self._gpu.acquire(timeout=120):
                raise RuntimeError("Die Grafikkarte ist gerade belegt – Tiefen-Vorschau bitte gleich noch einmal versuchen.")
            try:
                self._chat_llm("stop")
                if self.depth_estimator is None:
                    import torch
                    from transformers import pipeline as hf_pipeline
                    self.depth_estimator = hf_pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf",
                                                       device=0 if torch.cuda.is_available() else
                                                       "mps" if self.device == "mps" else -1)
                return self.depth_estimator(img)["depth"].convert("RGB")
            finally:
                self._gpu.release()
        return img

    def _embed(self, prompt: str, negative: str) -> dict:
        if self.compel is None:
            return {"prompt": prompt, "negative_prompt": negative}
        cond, pooled = self._compel(prompt)
        ncond, npooled = self._compel(negative)
        if cond.shape != ncond.shape:
            # compel 2.5 kennt bei SDXL (zwei Text-Encoder) kein eigenes Leer-Embedding ("empty_z") –
            # lange Prompts (> 77 Token) würden sonst abstürzen. Leer-Prompt selbst als Auffüllung berechnen
            # (je LoRA-Zustand der Text-Encoder; _apply_loras leert den Zwischenspeicher bei Änderungen).
            key = (self._te_key, str(cond.device))
            if key not in self._empty_cond:
                self._empty_cond[key], _ = self.compel("")
            cond, ncond = self.compel.pad_conditioning_tensors_to_same_length(
                [cond, ncond], precomputed_padding=self._empty_cond[key].to(cond.dtype))
        d = {"prompt_embeds": cond, "pooled_prompt_embeds": pooled,
             "negative_prompt_embeds": ncond, "negative_pooled_prompt_embeds": npooled}
        return {k: v.to(self.device) for k, v in d.items()}  # Text-Encoder können im Mac-Sparmodus auf der CPU liegen

    def _compel(self, prompt: str):
        """Compel mit Rückfallstufen: A1111-Syntax -> ohne Klammern -> ohne jede Syntax (Tags wie „+_+“)."""
        try:
            return self.compel(a1111_to_compel(prompt))
        except Exception as e:
            print("Compel-Parsing fehlgeschlagen, nutze Rohtext:", e)
        try:
            return self.compel(prompt.replace("(", "").replace(")", ""))
        except Exception as e:
            print("Compel-Parsing auch ohne Klammern fehlgeschlagen, entferne Syntaxzeichen:", e)
        return self.compel(strip_compel(prompt))

    def _latent_preview(self, latents) -> str | None:
        try:
            import torch
            lat = latents[0, :4].float()
            f = torch.tensor(_LATENT_RGB, device=lat.device)
            b = torch.tensor(_LATENT_BIAS, device=lat.device)
            rgb = torch.einsum("chw,cr->rhw", lat, f) + b[:, None, None]
            arr = ((rgb + 1) / 2).clamp(0, 1).mul(255).byte().permute(1, 2, 0).cpu().numpy()
            img = Image.fromarray(arr)
            return to_data_url(img.resize((img.width * 3, img.height * 3), Image.BILINEAR), quality=70)
        except Exception:
            return None

    def _derive(self, cls, **extra):
        """Abgeleitete Pipeline, die ALLE Gewichte mit der Basis teilt (from_pipe kopiert in
        neueren diffusers-Versionen das Modell und verdoppelt so den VRAM-Bedarf)."""
        import inspect
        params = inspect.signature(cls.__init__).parameters
        comps = {k: v for k, v in self.pipe.components.items() if k in params}
        comps.update(extra)
        return cls(**comps)

    def _prepare(self, run_pipe):
        if self.low_vram:
            run_pipe.enable_model_cpu_offload()
        if self.device == "mps":
            self._slice_attention()
        run_pipe.set_progress_bar_config(disable=True)
        return run_pipe

    @staticmethod
    def _check_size(w: int, h: int, budget: int):
        if w * h > budget:
            mp = f"{budget / 1e6:.1f}".replace(".", ",")
            raise RuntimeError(f"Bildgröße {w}×{h} ist zu groß für den Grafikspeicher (höchstens ca. {mp} Megapixel, "
                               f"z. B. 2048×2048). Für größere Bilder Hires-Fix oder Hochskalieren nutzen.")

    @staticmethod
    def _fit(w: float, h: float, budget: int) -> tuple[int, int]:
        """Größte Größe (Vielfache von 64) mit gleichem Seitenverhältnis innerhalb des Pixel-Budgets."""
        k = min(1.0, math.sqrt(budget / max(1.0, w * h)))
        return max(64, int(w * k) // 64 * 64), max(64, int(h * k) // 64 * 64)

    # ---------------------------------------------------- Hauptablauf
    def _run_job(self, job: dict):
        p = job["params"]
        if is_chat(job):
            from .chat import jobs
            return jobs.run(self, job)
        if p.get("mode") == "load" and p.get("other"):  # Rechtsklick auf die Anzeige oben: Sprach- oder Video-Modell
            kind, mid = p["other"].split(":", 1)
            job["message"], self.state = "Lade Modell …", "lädt Modell"
            if kind == "llm":
                from .chat import jobs
                jobs._load(mid, lambda: bool(job["cancel"]))
            else:
                self._chat_llm("stop")
                from . import video
                video.preload(self, job, mid)
            job["message"] = "Modell geladen"
            return
        self._chat_llm("stop")  # das Sprachmodell des Chats macht Platz
        import torch
        from diffusers import (StableDiffusionXLControlNetPipeline, StableDiffusionXLImg2ImgPipeline,
                               StableDiffusionXLInpaintPipeline)

        from . import video
        if p.get("mode") == "video":  # Bild → Video (Wan 2.2) – eigenes Modell, Bild-Modell wird dafür entladen
            return video.run(self, job, p)
        if p.get("mode") == "esrgan":  # Hochskalieren mit Real-ESRGAN – braucht das Bild-Modell nicht
            from . import upscaler
            return upscaler.run_job(self, job, p)
        video.unload()  # Video-Modell (bis ~20 GB RAM) vor dem Bild-Modell freigeben
        self._ensure_model(job, p.get("checkpoint"))
        mode = p.get("mode", "txt2img")
        if mode == "load":  # nur Modell laden (Rechtsklick auf die Modell-Anzeige oben)
            job["message"] = "Modell geladen"
            return
        if mode == "train":
            from . import trainer
            return trainer.run(self, job, p)
        job["message"] = "Vorbereitung …"
        if mode == "photochar":  # Foto + Charakter: nur ein Ausschnitt um die Maske wird neu gemalt (Inpaint)
            p = self._photochar_setup(job, p)
            mode = "inpaint"

        steps = int(p.get("steps", 28))
        if not 1 <= steps <= MAX_STEPS:
            raise RuntimeError(f"Schritte müssen zwischen 1 und {MAX_STEPS} liegen (angefragt: {steps}).")
        cfg_scale = float(p.get("cfg", 6.0))
        width, height = snap(p.get("width", 1024)), snap(p.get("height", 1024))
        if mode in ("txt2img", "img2img", "inpaint"):
            self._check_size(width, height, MAX_PIXELS)

        # ControlNet nach einigen Aufträgen ohne ControlNet freigeben (belegt sonst dauerhaft ~2,5 GB)
        cn_cfg = p.get("controlnet") or None
        uses_cn = mode == "txt2img" and bool(cn_cfg and cn_cfg.get("image") and cn_cfg.get("type") in CONTROLNETS)
        if not uses_cn and (self.controlnets or self.depth_estimator is not None):
            self._cn_idle += 1
            if self._cn_idle >= CN_IDLE_JOBS:
                self._release_controlnet(depth=True)

        regions = [r for r in (p.get("regions") or []) if str(r.get("prompt", "")).strip()] if mode == "txt2img" else []
        amap = self._apply_loras(p.get("loras"), n_regions=len(regions), keep=not p.get("lora_preview"))
        ip = p.get("ip") or None
        self._setup_ip_adapter(ip, job)
        ip_images = [decode_image(i) for i in (ip or {}).get("images", [])] if self.ip_variant else []

        batch = max(1, min(int(p.get("batch", 1)), 16))
        base_seed = int(p.get("seed", -1))
        if base_seed < 0:
            base_seed = random.randint(0, MAX_SEED)

        init = p["_init"] if "_init" in p else decode_image(p.get("init_image"))
        mask = p["_mask"] if "_mask" in p else decode_image(p.get("mask"))
        strength = float(p.get("strength", 0.6))

        # ---- Pipeline wählen
        extra: dict = {}
        if mode == "txt2img":
            if uses_cn:
                cn = self._controlnet(cn_cfg["type"], job)
                run = self._derive(StableDiffusionXLControlNetPipeline, controlnet=cn)
                ctrl = self.preprocess_control(decode_image(cn_cfg["image"]), cn_cfg.get("preprocess", "none"))
                ctrl = ctrl.resize((width, height), Image.LANCZOS)
                job["control_preview"] = to_data_url(ctrl.resize((ctrl.width // 4, ctrl.height // 4)))
                extra.update(image=ctrl, controlnet_conditioning_scale=float(cn_cfg.get("scale", 0.7)),
                             control_guidance_start=float(cn_cfg.get("start", 0.0)),
                             control_guidance_end=float(cn_cfg.get("end", 1.0)))
            else:
                run = self.pipe
            extra.update(width=width, height=height)
            effective_steps = steps
        elif mode in ("img2img", "upscale"):
            if init is None:
                raise RuntimeError("Kein Eingabebild angegeben.")
            if mode == "upscale":
                f = max(1.0, float(p.get("upscale_factor", 1.5)))
                width, height = snap(init.width * f), snap(init.height * f)
                if width * height > MAX_PIXELS_HIRES:
                    width, height = self._fit(init.width * f, init.height * f, MAX_PIXELS_HIRES)
                    job.setdefault("warnings", []).append(f"Hochskalieren auf {width}×{height} begrenzt (Grafikspeicher)")
                    job["message"] = job["warnings"][-1]
            if mode == "upscale" and p.get("upscaler"):  # erst KI-Hochskalierer (scharf), dann Details neu malen
                from . import upscaler
                job["message"] = "KI-Hochskalierer …"
                with upscaler._lock:
                    try:
                        init = upscaler.upscale_image(init, p["upscaler"], (width, height),
                                                      lambda: job["cancel"]) or init
                    finally:
                        upscaler._schedule_release()
                if job["cancel"]:
                    return
                job["message"] = "Details neu malen …"
            init = init.resize((width, height), Image.LANCZOS)
            run = self._derive(StableDiffusionXLImg2ImgPipeline)
            extra.update(image=init, strength=strength)
            effective_steps = max(1, int(steps * strength))
        elif mode in ("inpaint", "outpaint"):
            if init is None:
                raise RuntimeError("Kein Eingabebild angegeben.")
            if mode == "outpaint":
                init, mask = self._outpaint_canvas(init, p.get("outpaint") or {})
                width, height = snap(init.width), snap(init.height)
                self._check_size(width, height, MAX_PIXELS)
            if mask is None:
                raise RuntimeError("Keine Maske gezeichnet.")
            init = init.resize((width, height), Image.LANCZOS)
            mask = mask.convert("L").resize((width, height), Image.LANCZOS)
            blur = int(p.get("mask_blur", 8))
            if blur > 0:
                mask = mask.filter(ImageFilter.GaussianBlur(blur))
            run = self._derive(StableDiffusionXLInpaintPipeline)
            extra.update(image=init, mask_image=mask, strength=strength, width=width, height=height)
            if p.get("inpaint_only_masked") and mode == "inpaint":
                extra["padding_mask_crop"] = int(p.get("inpaint_padding", 32))
            effective_steps = max(1, int(steps * strength))
        else:
            raise RuntimeError(f"Unbekannter Modus: {mode}")

        run = self._prepare(run)
        run.scheduler = self._scheduler(p.get("sampler", "Euler a"))
        if self.vpred and "guidance_rescale" in inspect.signature(run.__call__).parameters:
            extra["guidance_rescale"] = float(p.get("guidance_rescale", 0.7))  # gegen Überbelichtung bei V-Pred
        if ip_images:
            extra["ip_adapter_image"] = [ip_images]

        hires = p.get("hires") if mode == "txt2img" else None
        if hires and float(hires.get("scale", 1)) <= 1.0:
            hires = None
        if hires:
            s = float(hires["scale"])
            hsize = (snap(width * s), snap(height * s))
            if hsize[0] * hsize[1] > MAX_PIXELS_HIRES:
                hsize = self._fit(width * s, height * s, MAX_PIXELS_HIRES)
                job.setdefault("warnings", []).append(f"Hires-Fix auf {hsize[0]}×{hsize[1]} begrenzt (Grafikspeicher)")
            hires = dict(hires, size=hsize)
        hires_steps = max(1, min(MAX_STEPS, int(hires.get("steps", 15)))) if hires else 0
        ff = p.get("facefix") or {}
        face_steps = max(1, int(steps * float(ff.get("strength", 0.4)))) if ff.get("on") and mode != "outpaint" else 0
        per_image = effective_steps + hires_steps + face_steps
        job["total"] = per_image * batch

        large = width * height > 1.6e6 or bool(hires) or self.mac_save
        vae = self.pipe.vae
        (vae.enable_tiling if large else vae.disable_tiling)()
        if hasattr(vae, "tile_sample_min_size") and getattr(vae, "config", None) is not None:
            # SDXL-VAE teilt normal erst ab 1024 px – im Mac-Sparmodus schon ab 512 px (das Umwandeln in Pixel
            # ist am Ende der Schritt mit dem größten Speicherbedarf)
            size = 512 if self.mac_save else int(vae.config.sample_size)
            vae.tile_sample_min_size = size
            vae.tile_latent_min_size = int(size / (2 ** (len(vae.config.block_out_channels) - 1)))
        if self.mac_save:
            # Hinweise (Bild wird trotzdem erzeugt): was auf einem Mac mit wenig Speicher viel Auslagern kostet
            tips = []
            if width * height > 1_050_000:
                tips.append("kleiner als 1024×1024")
            if batch > 1:
                tips.append("1 Bild pro Durchgang")
            if hires:
                tips.append("ohne Hires-Fix")
            if self.ip_variant or p.get("controlnet"):
                tips.append("ohne Referenzbild/Pose")
            if tips:
                job.setdefault("warnings", []).append("Mac-Sparmodus: schneller mit " + ", ".join(tips))

        prompt_t, neg_t = p.get("prompt", ""), p.get("negative", "")
        dynamic = bool(re.search(r"\{[^{}]*\|[^{}]*\}", " ".join([prompt_t, neg_t] + [r["prompt"] for r in regions])))
        embeds = None if dynamic else self._embed(prompt_t, neg_t)
        # Erst „💾 Speichern“ legt ein Bild in die Galerie; Comic-Panels haben einen eigenen Ordner
        base = PANEL_DIR if p.get("store") == "comic" else UNSAVED_DIR
        day_dir = base / datetime.now().strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)

        ctl, orig, hooks = None, None, []
        if regions:
            if self.compel is None:
                raise RuntimeError("Bereiche (Regional Prompting) benötigen das Paket 'compel'.")
            ctl = RegionCtl(regions, width, height, cfg_scale > 1, float(p.get("region_base", 0.2)))
            if not dynamic:
                ctl.contexts = self._region_contexts([f"{prompt_t}, {r['prompt']}" for r in regions])
        try:
            if ctl is not None:
                unet = self.pipe.unet
                orig = dict(unet.attn_processors)
                unet.set_attn_processor({k: _regional_processor(v, ctl) if k.endswith("attn2.processor") else v
                                         for k, v in orig.items()})
                # dieselbe Zuordnung wie in den Text-Encodern (_apply_loras): Adapter -> Bereich
                pairs = [(a, r) for a, r in self._lora_state[2].items() if r is not None]
                if pairs:
                    hooks = _regional_lora_hooks(self.pipe.unet, ctl, pairs)
                    job["message"] = f"Bereichs-LoRAs aktiv: {len(pairs)}"
            self._loop(job, p, run, extra, batch, base_seed, steps, cfg_scale, effective_steps, per_image,
                       hires, hires_steps, ip_images, prompt_t, neg_t, dynamic, embeds, regions, ctl, day_dir)
        finally:
            for h in hooks:
                h.remove()
            if orig is not None:
                self.pipe.unet.set_attn_processor(orig)
            try:
                self._te_region(-1)
            except Exception as e:
                print("LoRA-Gewichte nicht zurückgesetzt:", e)
        job["preview"] = None

    def _photochar_setup(self, job: dict, p: dict) -> dict:
        """Volles Foto + Maske dekodieren, Ausschnitt bestimmen und den Auftrag in einen Inpaint-Auftrag für den
        Ausschnitt umschreiben. Das Einsetzen ins volle Foto passiert in _loop (nach dem Gesichts-Fix)."""
        full = decode_image(p.get("init_image"))
        mask = decode_image(p.get("mask"))
        if full is None:
            raise RuntimeError("Kein Foto angegeben.")
        if mask is None:
            raise RuntimeError("Keine Maske angegeben.")
        mask = mask.convert("L")
        if mask.size != full.size:
            mask = mask.resize(full.size, Image.LANCZOS)
        blur = int(p.get("mask_blur", 8))
        plan = photochar_plan(full.size, mask, p.get("padding"), blur)
        box, (gw, gh) = plan["box"], plan["size"]
        alpha = photochar_alpha(mask, box, plan["blur_src"])
        # große Daten-URLs nicht bis zum Aufräumen der Jobliste im Speicher halten
        job["params"] = {k: v for k, v in job["params"].items() if k not in ("init_image", "mask")}
        q = {k: v for k, v in p.items() if k not in ("init_image", "mask", "hires", "variation", "regions", "controlnet")}
        q.update(mode="inpaint", width=gw, height=gh, inpaint_only_masked=False,
                 _init=full.crop(box), _mask=mask.crop(box), _paste=(full, box, alpha))
        job["message"] = f"Foto {full.width}×{full.height} · Ausschnitt {box[2] - box[0]}×{box[3] - box[1]} → {gw}×{gh}"
        return q

    def _embed_pos(self, prompt: str):
        cond, _ = self._compel(prompt)
        return cond.to(self.device)

    def _region_contexts(self, texts: list[str]) -> list:
        """Text jedes Bereichs – in den Text-Encodern wirkt dabei nur die LoRA dieses Bereichs (plus globale)."""
        try:
            out = []
            for i, t in enumerate(texts):
                self._te_region(i)
                out.append(self._embed_pos(t))
            return out
        finally:
            self._te_region(-1)

    def _save_lora_preview(self, img: Image.Image, name: str) -> str:
        from urllib.parse import quote
        from . import lora_info
        lp = find_lora(name)
        if lp is None:
            raise RuntimeError(f"LoRA nicht gefunden: {name}")
        im = img.copy()
        im.thumbnail((640, 860))
        dst = lora_info.preview_path(lp)
        im.save(dst, quality=90)
        meta = lora_info.load_meta(lp)
        meta["preview_generated"] = True
        lora_info.save_meta(lp, meta)
        return f"/lora-preview/{quote(name)}?t={int(time.time())}"

    def _loop(self, job, p, run, extra, batch, base_seed, steps, cfg_scale, effective_steps, per_image,
              hires, hires_steps, ip_images, prompt_t, neg_t, dynamic, embeds, regions, ctl, day_dir):
        import torch
        from diffusers import StableDiffusionXLImg2ImgPipeline
        for i in range(batch):
            if job["cancel"]:
                break
            seed = (base_seed + i) % (MAX_SEED + 1)
            job["current"] = i + 1
            job["message"] = f"Bild {i + 1}/{batch} · Seed {seed}"
            offset = i * per_image
            used_prompt, used_neg = prompt_t, neg_t
            if dynamic:
                used_prompt = resolve_wildcards(prompt_t, random.Random(seed))
                used_neg = resolve_wildcards(neg_t, random.Random(seed ^ 0x5EED))
                embeds = self._embed(used_prompt, used_neg)
                if ctl is not None:
                    ctl.contexts = self._region_contexts(
                        [f"{used_prompt}, {resolve_wildcards(r['prompt'], random.Random(seed + k + 1))}"
                         for k, r in enumerate(regions)])

            def cb(pipe_, step, timestep, kw, _offset=offset):
                job["step"] = min(job["total"], _offset + step + 1)
                if job["cancel"]:
                    pipe_._interrupt = True
                if step % 2 == 0 and "latents" in kw:
                    pv = self._latent_preview(kw["latents"])
                    if pv:
                        job["preview"] = pv
                return kw

            gen = torch.Generator("cpu").manual_seed(seed)
            v_extra = {}
            var = p.get("variation") if p.get("mode", "txt2img") == "txt2img" else None
            if var and var.get("seed") is not None:
                # „Mehr davon“: Startrauschen des Originals leicht mit neuem Rauschen mischen (wie A1111
                # „Variation seed“). Gleicher Sampler-Zufall wie beim Original → gleiche Komposition, andere Details.
                vs = int(var["seed"]) % (MAX_SEED + 1)
                shape = (1, self.pipe.unet.config.in_channels, extra["height"] // 8, extra["width"] // 8)
                base_n = torch.randn(shape, generator=torch.Generator("cpu").manual_seed(vs), device="cpu", dtype=self.dtype)
                new_n = torch.randn(shape, generator=torch.Generator("cpu").manual_seed(seed), device="cpu", dtype=self.dtype)
                v_extra["latents"] = _slerp(float(var.get("strength", 0.2)), base_n, new_n).to(self.device)
                gen = torch.Generator("cpu").manual_seed(vs)
                job["message"] = f"Variante {i + 1}/{batch} von Seed {vs}"
            out = run(**embeds, **extra, **v_extra, num_inference_steps=steps, guidance_scale=cfg_scale, generator=gen,
                      callback_on_step_end=cb, callback_on_step_end_tensor_inputs=["latents"])
            if job["cancel"]:
                break
            img = out.images[0]

            if hires:
                job["message"] = f"Hires-Fix {i + 1}/{batch}"
                s = float(hires["scale"])
                up = img.resize(hires.get("size") or (snap(img.width * s), snap(img.height * s)), Image.LANCZOS)
                den = float(hires.get("denoise", 0.4))
                h_run = self._prepare(self._derive(StableDiffusionXLImg2ImgPipeline))
                h_run.scheduler = self._scheduler(p.get("sampler", "Euler a"))
                h_extra = {"ip_adapter_image": [ip_images]} if ip_images else {}
                if self.vpred:
                    h_extra["guidance_rescale"] = float(p.get("guidance_rescale", 0.7))

                def hcb(pipe_, step, timestep, kw, _offset=offset + effective_steps):
                    job["step"] = min(job["total"], _offset + step + 1)
                    if job["cancel"]:
                        pipe_._interrupt = True
                    return kw

                img = h_run(**embeds, **h_extra, image=up, strength=den,
                            num_inference_steps=max(hires_steps, math.ceil(hires_steps / max(den, 0.05))),
                            guidance_scale=cfg_scale, generator=torch.Generator("cpu").manual_seed(seed),
                            callback_on_step_end=hcb).images[0]
                if job["cancel"]:
                    break

            if per_image > effective_steps + hires_steps:  # Gesichts-Fix aktiv
                img = self._face_fix(job, img, p, used_prompt, used_neg, seed, steps, cfg_scale, regions, ctl,
                                     ip_images, offset + effective_steps + hires_steps, per_image - effective_steps - hires_steps)
                if job["cancel"]:
                    break

            paste = p.get("_paste")
            if paste:  # Foto + Charakter: Ausschnitt ins volle Foto einsetzen
                img = photochar_paste(paste[0], img, paste[1], paste[2])

            if p.get("lora_preview"):
                job["images"].append({"url": self._save_lora_preview(img, p["lora_preview"]), "seed": seed,
                                      "width": img.width, "height": img.height})
                job["step"] = offset + per_image
                continue
            meta = dict(p, seed=seed, width=img.width, height=img.height, checkpoint=self.ckpt_name,
                        prompt=used_prompt, negative=used_neg)
            for k in ("init_image", "mask"):
                meta.pop(k, None)
            for k in [k for k in meta if k.startswith("_")]:  # interne Daten (z. B. Foto + Charakter)
                meta.pop(k)
            if paste:
                meta.update(mode="photochar", photochar_box=list(paste[1]))
                meta.pop("inpaint_only_masked", None)
            if meta.get("ip"):
                meta["ip"] = {k: v for k, v in meta["ip"].items() if k != "images"}
            if meta.get("controlnet"):
                meta["controlnet"] = {k: v for k, v in meta["controlnet"].items() if k != "image"}
            path = self._save(img, meta, day_dir, seed)
            job["images"].append({"url": "/outputs/" + path.relative_to(OUTPUT_DIR).as_posix(),
                                  "seed": seed, "width": img.width, "height": img.height})
            job["step"] = offset + per_image

    # ---------------------------------------------------- Gesichts-Fix (wie ADetailer)
    def _face_detector(self, job):
        if getattr(self, "face_det", None) is None:
            try:
                from ultralytics import YOLO
            except ImportError as e:
                raise RuntimeError("Gesichts-Fix braucht das Paket 'ultralytics' – bitte die Start-Datei mit „install“ starten (Windows: start.bat install) "
                                   "oder 'pip install ultralytics' in der .venv.") from e
            from .config import MODELS_DIR
            path = MODELS_DIR / "adetailer" / "face_yolov8n.pt"
            if not path.exists():
                job["message"] = "Lade Gesichtserkennung (6 MB) …"
                from huggingface_hub import hf_hub_download
                path.parent.mkdir(parents=True, exist_ok=True)
                hf_hub_download("Bingsu/adetailer", "face_yolov8n.pt", local_dir=str(path.parent))
            self.face_det = YOLO(str(path))
        return self.face_det

    def detect_faces(self, img: Image.Image, conf: float = 0.3, job=None) -> list[tuple[float, float, float, float]]:
        det = self._face_detector(job if job is not None else {})
        res = det.predict(img.convert("RGB"), conf=conf, device="cpu", verbose=False)
        boxes = [tuple(float(v) for v in b) for b in res[0].boxes.xyxy.cpu().numpy()] if res else []
        return sorted(boxes, key=lambda b: (b[0], b[1]))

    def _face_fix(self, job, img, p, prompt, neg, seed, steps, cfg_scale, regions, ctl, ip_images, step0, budget):
        """Findet Gesichter, malt jedes in einem vergrößerten Ausschnitt mit wenig Denoise neu und setzt es
        mit weicher Maske wieder ein. Bei Bereichen bekommt jedes Gesicht den Prompt und die LoRAs seines Bereichs."""
        import torch
        from diffusers import StableDiffusionXLInpaintPipeline
        ff = p.get("facefix") or {}
        den = max(0.05, min(1.0, float(ff.get("strength", 0.4))))
        pad = int(ff.get("padding", 32))
        blur = int(ff.get("blur", 4))
        dil = int(ff.get("dilate", 4))
        extra_prompt = str(ff.get("prompt") or "").strip()
        job["message"] = "Gesichts-Fix: suche Gesichter …"
        boxes = self.detect_faces(img, float(ff.get("conf", 0.3)), job)[:int(ff.get("max", 6))]
        job["faces"] = len(boxes)
        if not boxes:
            job["step"] = min(job["total"], step0 + budget)
            return img
        W, H = img.size
        run = self._prepare(self._derive(StableDiffusionXLInpaintPipeline))
        run.scheduler = self._scheduler(p.get("sampler", "Euler a"))
        f_extra = {"ip_adapter_image": [ip_images]} if ip_images else {}
        if self.vpred:
            f_extra["guidance_rescale"] = float(p.get("guidance_rescale", 0.7))
        out = img.copy()
        try:
            for n, (x0, y0, x1, y1) in enumerate(boxes):
                if job["cancel"]:
                    break
                job["message"] = f"Gesichts-Fix {n + 1}/{len(boxes)}"
                # Bereich des Gesichts (Mittelpunkt; bei Überlappung der kleinste)
                ridx = -1
                if regions:
                    cx, cy = (x0 + x1) / 2 / W, (y0 + y1) / 2 / H
                    hits = [(float(r["w"]) * float(r["h"]), k) for k, r in enumerate(regions)
                            if float(r["x"]) <= cx <= float(r["x"]) + float(r["w"])
                            and float(r["y"]) <= cy <= float(r["y"]) + float(r["h"])]
                    if hits:
                        ridx = min(hits)[1]
                fp = prompt
                if ridx >= 0:
                    rp = regions[ridx]["prompt"]
                    if re.search(r"\{[^{}]*\|[^{}]*\}", rp):
                        rp = resolve_wildcards(rp, random.Random(seed + ridx + 1))
                    fp = f"{prompt}, {rp}"
                if extra_prompt:
                    fp = f"{fp}, {extra_prompt}"
                self._te_region(ridx)  # Text-Encoder: nur die LoRAs des Bereichs dieses Gesichts
                try:
                    embeds = self._embed(fp, neg)
                finally:
                    self._te_region(-1)
                if ctl is not None:
                    ctl.face = ridx

                # Maske: Gesichts-Rechteck, vergrößert (dilate) und weichgezeichnet
                mx0, my0 = max(0, int(x0) - dil), max(0, int(y0) - dil)
                mx1, my1 = min(W, int(math.ceil(x1)) + dil), min(H, int(math.ceil(y1)) + dil)
                # Ausschnitt: Maske + Rand, auf das Seitenverhältnis des Bildes erweitert (wie A1111 „nur Maske“)
                cx0, cy0, cx1, cy1 = mx0 - pad, my0 - pad, mx1 + pad, my1 + pad
                cw, ch = cx1 - cx0, cy1 - cy0
                if cw / ch < W / H:
                    grow = ch * W / H - cw
                    cx0, cx1 = cx0 - grow / 2, cx1 + grow / 2
                else:
                    grow = cw * H / W - ch
                    cy0, cy1 = cy0 - grow / 2, cy1 + grow / 2
                cw, ch = cx1 - cx0, cy1 - cy0
                if cx0 < 0:
                    cx0, cx1 = 0, min(W, cw)
                if cx1 > W:
                    cx0, cx1 = max(0, W - cw), W
                if cy0 < 0:
                    cy0, cy1 = 0, min(H, ch)
                if cy1 > H:
                    cy0, cy1 = max(0, H - ch), H
                box = (int(cx0), int(cy0), int(math.ceil(cx1)), int(math.ceil(cy1)))
                bw, bh = box[2] - box[0], box[3] - box[1]
                # Zielauflösung ≈ 1 Megapixel (mind. Originalgröße), Vielfache von 8
                k = max(1.0, math.sqrt(1024 * 1024 / (bw * bh)))
                tw, th = snap(bw * k, 8), snap(bh * k, 8)

                mask = Image.new("L", (W, H), 0)
                mask.paste(255, (mx0, my0, mx1, my1))
                if blur > 0:
                    mask = mask.filter(ImageFilter.GaussianBlur(blur))
                crop = out.crop(box).resize((tw, th), Image.LANCZOS)
                mcrop = mask.crop(box)

                base_step = step0 + budget * n / len(boxes)

                def fcb(pipe_, step, timestep, kw, _b=base_step):
                    job["step"] = min(job["total"], int(_b + (step + 1) * budget / len(boxes) / max(1, int(steps * den))))
                    if job["cancel"]:
                        pipe_._interrupt = True
                    return kw

                res = run(**embeds, **f_extra, image=crop, mask_image=mcrop.resize((tw, th), Image.LANCZOS),
                          strength=den, width=tw, height=th, num_inference_steps=steps, guidance_scale=cfg_scale,
                          generator=torch.Generator("cpu").manual_seed((seed + n) % (MAX_SEED + 1)),
                          callback_on_step_end=fcb).images[0]
                if job["cancel"]:
                    break
                out.paste(res.resize((bw, bh), Image.LANCZOS), box[:2], mcrop)
        finally:
            if ctl is not None:
                ctl.face = None
        job["step"] = min(job["total"], step0 + budget)
        return out

    def _outpaint_canvas(self, img: Image.Image, pad: dict):
        l, r, t, b = (int(pad.get(k, 0)) for k in ("left", "right", "top", "bottom"))
        if l + r + t + b == 0:
            raise RuntimeError("Für Outpainting mindestens eine Seite erweitern.")
        W, H = img.width + l + r, img.height + t + b
        W, H = snap(W), snap(H)
        # Hintergrund: gestrecktes, stark verwischtes Bild als Startpunkt
        canvas = img.resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(40))
        canvas.paste(img, (l, t))
        mask = Image.new("L", (W, H), 255)
        x0, y0 = l + (8 if l else 0), t + (8 if t else 0)
        x1, y1 = l + img.width - (8 if r else 0), t + img.height - (8 if b else 0)
        mask.paste(0, (x0, y0, x1, y1))
        return canvas, mask

    def _save(self, img: Image.Image, meta: dict, folder: Path, seed: int) -> Path:
        loras = ", ".join(f"{Path(l['name']).stem.replace(chr(34), chr(39))}:{l.get('weight', 1)}"
                          for l in meta.get("loras") or [])
        a1111 = (f"{meta.get('prompt', '')}\nNegative prompt: {meta.get('negative', '')}\n"
                 f"Steps: {meta.get('steps')}, Sampler: {meta.get('sampler')}, CFG scale: {meta.get('cfg')}, "
                 f"Seed: {seed}, Size: {img.width}x{img.height}, Model: {Path(meta.get('checkpoint') or '').stem}"
                 + (f", VAE: {getattr(self, 'vae_label', '')}" if getattr(self, 'vae_label', None) else "")
                 + (f', Lora: "{loras}"' if loras else "") + f", Mode: {meta.get('mode')}")
        hr = meta.get("hires") or {}
        if meta.get("mode") == "txt2img" and float(hr.get("scale", 1) or 1) > 1:
            a1111 += (f", Denoising strength: {hr.get('denoise', 0.4)}, Hires upscale: {hr.get('scale')}, "
                      f"Hires steps: {hr.get('steps', 15)}")
        ff = meta.get("facefix") or {}
        if ff.get("on"):
            a1111 += (f", ADetailer model: face_yolov8n.pt, ADetailer confidence: {ff.get('conf', 0.3)}, "
                      f"ADetailer dilate erode: {ff.get('dilate', 4)}, ADetailer mask blur: {ff.get('blur', 4)}, "
                      f"ADetailer denoising strength: {ff.get('strength', 0.4)}, ADetailer inpaint only masked: True, "
                      f"ADetailer inpaint padding: {ff.get('padding', 32)}")
        info = PngImagePlugin.PngInfo()
        info.add_text("parameters", a1111)
        info.add_text("wai_params", json.dumps(meta, ensure_ascii=False))
        name = f"{datetime.now().strftime('%H%M%S')}_{meta.get('mode', 'img')}_{seed}.png"
        path = folder / name
        n = 1
        while path.exists():
            path = folder / f"{path.stem}_{n}.png"
            n += 1
        img.save(path, pnginfo=info)
        return path


ENGINE = Engine()
