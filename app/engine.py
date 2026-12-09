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
import queue
import random
import re
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, PngImagePlugin

from .config import OUTPUT_DIR, PANEL_DIR, UNSAVED_DIR, load_config
from .models import find_checkpoint, find_lora, list_checkpoints

MAX_SEED = 2**32 - 1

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


def resolve_wildcards(text: str, rng: random.Random) -> str:
    """{rote Haare|blaue Haare} -> zufällige Auswahl (pro Bild, abhängig vom Seed)."""
    pat = re.compile(r"\{([^{}]*\|[^{}]*)\}")
    for _ in range(10):
        new = pat.sub(lambda m: rng.choice(m.group(1).split("|")).strip(), text)
        if new == text:
            break
        text = new
    return text


def read_png_info(img_bytes: bytes) -> dict:
    img = Image.open(io.BytesIO(img_bytes))
    info = dict(img.info or {})
    out = {"parameters": info.get("parameters", ""), "params": None}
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
            out = self.inner(attn, hidden_states, encoder_hidden_states, attention_mask, temb, **kw)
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
                    res = res + self.inner(attn, hs, e, None, temb, **kw) * W[i + 1][None, :, None]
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


# ---------------------------------------------------------------- Engine
class Engine:
    def __init__(self):
        self.pipe = None
        self.ckpt_name: str | None = None
        self.device = "cpu"
        self.dtype = None
        self.compel = None
        self.base_sched_config = None
        self.loaded_loras: dict[str, str] = {}
        self.ip_variant: str | None = None
        self.controlnets: dict = {}
        self.depth_estimator = None
        self.low_vram = False
        self.vpred = False
        self.family = None
        self.jobs: dict[str, dict] = {}
        self.order: list[str] = []
        self.q: queue.Queue = queue.Queue()
        self.state = "bereit"
        self._lock = threading.Lock()
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------------------------------------------------- Status
    def info(self) -> dict:
        import importlib.util
        d = {"loaded": self.pipe is not None, "checkpoint": self.ckpt_name, "state": self.state,
             "vpred": self.vpred, "family": self.family,
             "device": self.device, "loras_in_memory": list(self.loaded_loras.values()),
             "ip_adapter": self.ip_variant, "queue": self.q.qsize(), "gpu": None}
        if importlib.util.find_spec("torch"):
            import torch
            if torch.cuda.is_available():
                free, total = torch.cuda.mem_get_info()
                d["gpu"] = {"name": torch.cuda.get_device_name(0),
                            "vram_used_gb": round((total - free) / 1e9, 1), "vram_total_gb": round(total / 1e9, 1)}
        from .sysinfo import memory
        d["ram"] = memory()
        return d

    # ---------------------------------------------------- Jobs
    def submit(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "status": "wartet", "step": 0, "total": 1, "preview": None,
               "images": [], "error": None, "message": "In Warteschlange", "params": params,
               "created": time.time(), "cancel": False, "current": 0, "count": int(params.get("batch", 1))}
        with self._lock:
            self.jobs[job_id] = job
            self.order.append(job_id)
            # alte Jobs aufräumen
            while len(self.order) > 200:
                self.jobs.pop(self.order.pop(0), None)
        self.q.put(job_id)
        return job_id

    def get_job(self, job_id: str) -> dict | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        return {k: v for k, v in job.items() if k not in ("params", "cancel")}

    def cancel(self, job_id: str):
        if job_id in self.jobs:
            self.jobs[job_id]["cancel"] = True

    def cancel_all(self):
        for j in self.jobs.values():
            if j["status"] in ("wartet", "läuft"):
                j["cancel"] = True

    def unload(self):
        self.q.put("__unload__")

    def _worker(self):
        while True:
            job_id = self.q.get()
            if job_id == "__unload__":
                self._free()
                from . import video
                video.unload()
                continue
            job = self.jobs.get(job_id)
            if not job or job["cancel"]:
                if job:
                    job["status"], job["message"] = "abgebrochen", "Abgebrochen"
                continue
            job["status"] = "läuft"
            self.state = "generiert"
            try:
                self._run_job(job)
                if job["status"] == "läuft":
                    job["status"] = "abgebrochen" if job["cancel"] else "fertig"
                    job["message"] = "Abgebrochen" if job["cancel"] else "Fertig"
            except Exception as e:
                traceback.print_exc()
                job["status"], job["error"], job["message"] = "fehler", str(e), f"Fehler: {e}"
            finally:
                self.state = "bereit"
                # Die letzten 200 Aufträge bleiben für die Statusabfrage im Speicher – ohne ihre großen Teile:
                # Eingabebilder (Bild → Bild, Maske, Referenz, Pose, Video-Startbild) und die Zwischenvorschau
                job["preview"] = None
                pp = job.get("params") or {}
                for k in ("image", "init_image", "mask", "pose_image"):
                    pp.pop(k, None)
                for k in ("ip", "controlnet"):
                    if isinstance(pp.get(k), dict):
                        pp[k] = {kk: vv for kk, vv in pp[k].items() if kk not in ("images", "image")}
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass

    # ---------------------------------------------------- Modell
    def _free(self):
        import gc
        self.pipe = self.compel = None
        self.builtin_vae = None
        self.vae_choice = None
        self._empty_cond = None
        self.ckpt_name = None
        self.loaded_loras.clear()
        self.ip_variant = None
        self.controlnets.clear()
        self.depth_estimator = None
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass

    def _ensure_model(self, job: dict, wanted: str | None):
        cfg = load_config()
        name = wanted or cfg.get("checkpoint")
        if not name:
            installed = [c for c in list_checkpoints() if c["arch"] == "SDXL"]
            wai = [c for c in installed if "wai" in c["name"].lower()]
            if not installed:
                raise RuntimeError("Kein Modell gefunden. Im Update-Center WAI herunterladen oder unter "
                                   "Einstellungen einen vorhandenen Modell-Ordner einbinden.")
            name = (wai or installed)[-1]["name"]
        path = find_checkpoint(name)
        if path is None:
            raise RuntimeError(f"Modell '{name}' nicht gefunden.")
        low_vram = bool(cfg.get("low_vram"))
        if self.pipe is not None and self.ckpt_name == name and self.low_vram == low_vram:
            if self._vae_choice(cfg) != getattr(self, "vae_choice", None):
                job["message"] = "Wechsle VAE …"
                self._set_vae(self.pipe, cfg)  # nur den VAE tauschen, Modell bleibt geladen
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
        # VAE aus dem Checkpoint, für „Im Modell enthalten“. Eigene Kopie der Gewichte: Sie zeigen sonst in die
        # eingeblendete Modelldatei – bleibt der VAE (bei fp16-fix) als Reserve im Arbeitsspeicher, hielte er die
        # ganze Datei (~6,5 GB) belegt, obwohl das Modell längst auf der Grafikkarte liegt.
        for t in list(pipe.vae.parameters()) + list(pipe.vae.buffers()):
            if t.device.type == "cpu":
                t.data = t.data.clone()
        self.builtin_vae = pipe.vae
        self._set_vae(pipe, cfg, place=False)
        if self.low_vram:
            pipe.enable_model_cpu_offload()
        else:
            pipe.to(self.device)
        pipe.set_progress_bar_config(disable=True)
        self.pipe = pipe
        self.ckpt_name = name
        self.base_sched_config = dict(pipe.scheduler.config)
        if self.vpred:
            # v-prediction-Modelle (NoobAI V-Pred): Zero-Terminal-SNR, "trailing"-Zeitschritte
            self.base_sched_config.update(prediction_type="v_prediction", rescale_betas_zero_snr=True,
                                          timestep_spacing="trailing")
        try:
            from compel import Compel, ReturnedEmbeddingsType
            self.compel = Compel(
                tokenizer=[pipe.tokenizer, pipe.tokenizer_2],
                text_encoder=[pipe.text_encoder, pipe.text_encoder_2],
                returned_embeddings_type=ReturnedEmbeddingsType.PENULTIMATE_HIDDEN_STATES_NON_NORMALIZED,
                requires_pooled=[False, True],
                truncate_long_prompts=False,
            )
        except Exception as e:
            print("Compel nicht verfügbar – lange Prompts werden gekürzt:", e)
            self.compel = None

    # ---------------------------------------------------- VAE
    @staticmethod
    def _vae_choice(cfg: dict) -> str:
        v = cfg.get("vae") or ""
        return v if v else ("fp16fix" if cfg.get("vae_fp16_fix") else "builtin")

    def _set_vae(self, pipe, cfg: dict, place: bool = True):
        """VAE setzen: im Modell enthalten, SDXL fp16-fix oder eine Datei aus models/vae.
        Normale SDXL-VAEs laufen in fp16 über (schwarze Bilder) – sie dekodieren daher in fp32 (force_upcast)."""
        import torch
        from diffusers import AutoencoderKL
        from .models import find_vae
        choice = self._vae_choice(cfg)
        fp16 = self.dtype == torch.float16
        vae, label = None, choice
        if choice == "fp16fix" and fp16:
            vae = AutoencoderKL.from_pretrained("madebyollin/sdxl-vae-fp16-fix", torch_dtype=self.dtype)
            vae.config.force_upcast = False
            label = "SDXL fp16-fix"
        elif choice not in ("builtin", "fp16fix"):
            path = find_vae(choice)
            if path is None:
                print(f"VAE '{choice}' nicht gefunden – nehme den VAE aus dem Modell")
            else:
                try:
                    # Konfiguration vom (ohnehin zwischengespeicherten) SDXL-VAE, Gewichte aus der Datei
                    vae = AutoencoderKL.from_single_file(str(path), config="madebyollin/sdxl-vae-fp16-fix",
                                                         torch_dtype=self.dtype)
                except Exception:
                    vae = AutoencoderKL.from_single_file(str(path), torch_dtype=self.dtype)
                # fp16-fix-Varianten dürfen in fp16 bleiben, alle anderen dekodieren sicher in fp32
                vae.config.force_upcast = fp16 and "fp16" not in path.name.lower()
                label = path.name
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

    def _apply_loras(self, loras: list[dict]) -> dict:
        names, weights, amap = [], [], {}
        for l in loras or []:
            fname = l.get("name")
            lpath = find_lora(fname) if fname else None
            if lpath is None:
                raise RuntimeError(f"LoRA nicht gefunden: {fname}")
            adapter = "l_" + re.sub(r"[^a-zA-Z0-9_]", "_", Path(fname).with_suffix("").as_posix())[-60:]
            if adapter not in self.loaded_loras:
                try:
                    self.pipe.load_lora_weights(str(lpath.parent), weight_name=lpath.name, adapter_name=adapter)
                except Exception as e:
                    raise RuntimeError(f"LoRA '{fname}' konnte nicht geladen werden (inkompatibel?): {e}") from e
                self.loaded_loras[adapter] = fname
            amap[fname] = adapter
            if adapter not in names:
                names.append(adapter)
                weights.append(float(l.get("weight", 1.0)))
        if names:
            self.pipe.enable_lora()
            self.pipe.set_adapters(names, adapter_weights=weights)
        elif self.loaded_loras:
            self.pipe.disable_lora()
        unused = [a for a in self.loaded_loras if a not in names]
        if len(self.loaded_loras) > 8 and unused:
            self.pipe.delete_adapters(unused)
            for a in unused:
                self.loaded_loras.pop(a, None)
        return amap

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
            self.ip_variant = wanted
            self.pipe.set_ip_adapter_scale(float(ip.get("scale", 0.35)))

    def _controlnet(self, kind: str, job: dict):
        if kind not in self.controlnets:
            from diffusers import ControlNetModel
            job["message"] = f"Lade ControlNet '{CONTROLNETS[kind][0]}' … (erster Start lädt mehrere GB)"
            cn = ControlNetModel.from_pretrained(CONTROLNETS[kind][1], torch_dtype=self.dtype)
            if not self.low_vram:
                cn.to(self.device)
            # nur ein ControlNet im Speicher halten
            self.controlnets = {kind: cn}
        return self.controlnets[kind]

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
            if self.depth_estimator is None:
                from transformers import pipeline as hf_pipeline
                self.depth_estimator = hf_pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf",
                                                   device=0 if self.device == "cuda" else -1)
            return self.depth_estimator(img)["depth"].convert("RGB")
        return img

    def _embed(self, prompt: str, negative: str) -> dict:
        if self.compel is None:
            return {"prompt": prompt, "negative_prompt": negative}
        try:
            cond, pooled = self.compel(a1111_to_compel(prompt))
            ncond, npooled = self.compel(a1111_to_compel(negative))
        except Exception as e:
            print("Compel-Parsing fehlgeschlagen, nutze Rohtext:", e)
            cond, pooled = self.compel(prompt.replace("(", "").replace(")", ""))
            ncond, npooled = self.compel(negative.replace("(", "").replace(")", ""))
        if cond.shape != ncond.shape:
            # compel 2.5 kennt bei SDXL (zwei Text-Encoder) kein eigenes Leer-Embedding ("empty_z") –
            # lange Prompts (> 77 Token) würden sonst abstürzen. Leer-Prompt selbst als Auffüllung berechnen.
            if getattr(self, "_empty_cond", None) is None or self._empty_cond.device != cond.device:
                self._empty_cond, _ = self.compel("")
            cond, ncond = self.compel.pad_conditioning_tensors_to_same_length(
                [cond, ncond], precomputed_padding=self._empty_cond.to(cond.dtype))
        return {"prompt_embeds": cond, "pooled_prompt_embeds": pooled,
                "negative_prompt_embeds": ncond, "negative_pooled_prompt_embeds": npooled}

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
        run_pipe.set_progress_bar_config(disable=True)
        return run_pipe

    # ---------------------------------------------------- Hauptablauf
    def _run_job(self, job: dict):
        import torch
        from diffusers import (StableDiffusionXLControlNetPipeline, StableDiffusionXLImg2ImgPipeline,
                               StableDiffusionXLInpaintPipeline)

        p = job["params"]
        from . import video
        if p.get("mode") == "video":  # Bild → Video (Wan 2.2) – eigenes Modell, Bild-Modell wird dafür entladen
            return video.run(self, job, p)
        video.unload()  # Video-Modell (bis ~20 GB RAM) vor dem Bild-Modell freigeben
        self._ensure_model(job, p.get("checkpoint"))
        mode = p.get("mode", "txt2img")
        if mode == "train":
            from . import trainer
            return trainer.run(self, job, p)
        job["message"] = "Vorbereitung …"

        amap = self._apply_loras(p.get("loras"))
        ip = p.get("ip") or None
        self._setup_ip_adapter(ip, job)
        ip_images = [decode_image(i) for i in (ip or {}).get("images", [])] if self.ip_variant else []

        steps = int(p.get("steps", 28))
        cfg_scale = float(p.get("cfg", 6.0))
        width, height = snap(p.get("width", 1024)), snap(p.get("height", 1024))
        batch = max(1, min(int(p.get("batch", 1)), 16))
        base_seed = int(p.get("seed", -1))
        if base_seed < 0:
            base_seed = random.randint(0, MAX_SEED)

        init = decode_image(p.get("init_image"))
        mask = decode_image(p.get("mask"))
        strength = float(p.get("strength", 0.6))

        # ---- Pipeline wählen
        extra: dict = {}
        if mode == "txt2img":
            cn_cfg = p.get("controlnet") or None
            if cn_cfg and cn_cfg.get("image") and cn_cfg.get("type") in CONTROLNETS:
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
                f = float(p.get("upscale_factor", 1.5))
                width, height = snap(init.width * f), snap(init.height * f)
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
        hires_steps = int(hires.get("steps", 15)) if hires else 0
        ff = p.get("facefix") or {}
        face_steps = max(1, int(steps * float(ff.get("strength", 0.4)))) if ff.get("on") and mode != "outpaint" else 0
        per_image = effective_steps + hires_steps + face_steps
        job["total"] = per_image * batch

        large = width * height > 1.6e6 or bool(hires)
        (self.pipe.vae.enable_tiling if large else self.pipe.vae.disable_tiling)()

        prompt_t, neg_t = p.get("prompt", ""), p.get("negative", "")
        regions = [r for r in (p.get("regions") or []) if str(r.get("prompt", "")).strip()] if mode == "txt2img" else []
        dynamic = bool(re.search(r"\{[^{}]*\|[^{}]*\}", " ".join([prompt_t] + [r["prompt"] for r in regions])))
        embeds = None if dynamic else self._embed(prompt_t, neg_t)
        # Erst „💾 Speichern“ legt ein Bild in die Galerie; Comic-Panels haben einen eigenen Ordner
        base = PANEL_DIR if p.get("store") == "comic" else UNSAVED_DIR
        day_dir = base / datetime.now().strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)

        ctl = None
        if regions:
            if self.compel is None:
                raise RuntimeError("Bereiche (Regional Prompting) benötigen das Paket 'compel'.")
            ctl = RegionCtl(regions, width, height, cfg_scale > 1, float(p.get("region_base", 0.2)))
            if not dynamic:
                ctl.contexts = [self._embed_pos(f"{prompt_t}, {r['prompt']}") for r in regions]
            unet = self.pipe.unet
            orig = dict(unet.attn_processors)
            unet.set_attn_processor({k: _regional_processor(v, ctl) if k.endswith("attn2.processor") else v
                                     for k, v in orig.items()})
        hooks = []
        if ctl is not None:
            pairs = [(amap[l["name"]], int(l["region"])) for l in p.get("loras") or []
                     if l.get("region") is not None and l.get("name") in amap and 0 <= int(l["region"]) < len(regions)]
            if pairs:
                hooks = _regional_lora_hooks(self.pipe.unet, ctl, pairs)
                job["message"] = f"Bereichs-LoRAs aktiv: {len(pairs)}"
        try:
            self._loop(job, p, run, extra, batch, base_seed, steps, cfg_scale, effective_steps, per_image,
                       hires, hires_steps, ip_images, prompt_t, neg_t, dynamic, embeds, regions, ctl, day_dir)
        finally:
            for h in hooks:
                h.remove()
            if ctl is not None:
                self.pipe.unet.set_attn_processor(orig)
        job["preview"] = None

    def _embed_pos(self, prompt: str):
        try:
            cond, _ = self.compel(a1111_to_compel(prompt))
        except Exception:
            cond, _ = self.compel(prompt.replace("(", "").replace(")", ""))
        return cond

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
            used_prompt = prompt_t
            if dynamic:
                used_prompt = resolve_wildcards(prompt_t, random.Random(seed))
                embeds = self._embed(used_prompt, neg_t)
                if ctl is not None:
                    ctl.contexts = [self._embed_pos(f"{used_prompt}, {resolve_wildcards(r['prompt'], random.Random(seed + k + 1))}")
                                    for k, r in enumerate(regions)]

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
                up = img.resize((snap(img.width * s), snap(img.height * s)), Image.LANCZOS)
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
                img = self._face_fix(job, img, p, used_prompt, neg_t, seed, steps, cfg_scale, regions, ctl,
                                     ip_images, offset + effective_steps + hires_steps, per_image - effective_steps - hires_steps)
                if job["cancel"]:
                    break

            if p.get("lora_preview"):
                job["images"].append({"url": self._save_lora_preview(img, p["lora_preview"]), "seed": seed,
                                      "width": img.width, "height": img.height})
                job["step"] = offset + per_image
                continue
            meta = dict(p, seed=seed, width=img.width, height=img.height, checkpoint=self.ckpt_name,
                        prompt=used_prompt)
            for k in ("init_image", "mask"):
                meta.pop(k, None)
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
                raise RuntimeError("Gesichts-Fix braucht das Paket 'ultralytics' – bitte install.bat erneut ausführen "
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
                embeds = self._embed(fp, neg)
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
        loras = ", ".join(f"{Path(l['name']).stem}:{l.get('weight', 1)}" for l in meta.get("loras") or [])
        a1111 = (f"{meta.get('prompt', '')}\nNegative prompt: {meta.get('negative', '')}\n"
                 f"Steps: {meta.get('steps')}, Sampler: {meta.get('sampler')}, CFG scale: {meta.get('cfg')}, "
                 f"Seed: {seed}, Size: {img.width}x{img.height}, Model: {Path(meta.get('checkpoint') or '').stem}"
                 + (f", VAE: {getattr(self, 'vae_label', '')}" if getattr(self, 'vae_label', None) else "")
                 + (f", Lora: {loras}" if loras else "") + f", Mode: {meta.get('mode')}")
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
