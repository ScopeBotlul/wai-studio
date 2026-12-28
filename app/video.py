"""Bild → Video mit Wan 2.2 (diffusers). Modelle werden im Update-Center einzeln heruntergeladen.

Speicher-Strategie für 16 GB Grafik- / 32 GB Arbeitsspeicher:
- Die großen Video-Transformer liegen komprimiert (GGUF) im RAM und werden schichtweise auf die GPU geholt
  (Modell-Offloading); das Bild-Modell (SDXL) wird vorher entladen.
- Der Text-Encoder (UMT5-XXL, 11 GB) wird nur kurz direkt auf die GPU geladen, rechnet den Prompt aus und
  wird sofort wieder entfernt – er muss nie gleichzeitig mit den Transformern im Arbeitsspeicher liegen.
"""
from __future__ import annotations

import gc
import json
import math
import random
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

from .config import MODELS_DIR, OUTPUT_DIR, UNSAVED_DIR, load_config, remember_model

VIDEO_DIR = MODELS_DIR / "video"
VIDEO_LORA_DIR = MODELS_DIR / "video_loras"
VIDEO_OUT = OUTPUT_DIR / "videos"
VIDEO_UNSAVED = UNSAVED_DIR / "videos"   # frisch erzeugt, noch nicht gespeichert
for _d in (VIDEO_DIR, VIDEO_LORA_DIR):
    _d.mkdir(parents=True, exist_ok=True)

BASE14 = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"
COMMON_GB = 11.4  # Text-Encoder UMT5-XXL, von beiden Modellen genutzt
BASE5 = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"

# Gemeinsame Teile (Text-Encoder UMT5-XXL + Tokenizer) – von beiden Modellen genutzt
COMMON = {
    "dir": "wan22-common",
    "files": [(BASE14, f) for f in (
        "text_encoder/config.json", "text_encoder/model.safetensors.index.json",
        "text_encoder/model-00001-of-00003.safetensors", "text_encoder/model-00002-of-00003.safetensors",
        "text_encoder/model-00003-of-00003.safetensors",
        "tokenizer/special_tokens_map.json", "tokenizer/spiece.model", "tokenizer/tokenizer.json",
        "tokenizer/tokenizer_config.json")],
}

MODELS = {
    "wan22-14b": {
        "name": "Wan 2.2 Bild → Video 14B",
        "desc": "Beste Qualität und Bewegung; passt zu fast allen Video-LoRAs auf Civitai (Basis „Wan Video 2.2 I2V-A14B“). "
                "Komprimiert (GGUF Q4_K_M) mit 4-Schritt-Beschleunigung. Ca. 2–5 Min. pro 5-Sekunden-Clip (480p).",
        "dir": "wan22-i2v-14b",
        "files": [
            (BASE14, "model_index.json"), (BASE14, "scheduler/scheduler_config.json"),
            (BASE14, "transformer/config.json"), (BASE14, "transformer_2/config.json"),
            (BASE14, "vae/config.json"), (BASE14, "vae/diffusion_pytorch_model.safetensors"),
            ("QuantStack/Wan2.2-I2V-A14B-GGUF", "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf", "high.gguf"),
            ("QuantStack/Wan2.2-I2V-A14B-GGUF", "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf", "low.gguf"),
            ("lightx2v/Wan2.2-Distill-Loras", "wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors",
             "lightning_high.safetensors"),
            ("lightx2v/Wan2.2-Distill-Loras", "wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors",
             "lightning_low.safetensors"),
        ],
        "civitai_bases": ["Wan Video 2.2 I2V-A14B", "Wan Video 14B i2v 480p", "Wan Video 14B i2v 720p"],
        "size_gb": 21.2, "two_experts": True, "fps": 16, "frames": 81, "area": 480 * 832, "mod": 16,
        "fast_steps": 4, "steps": 20, "cfg": 3.5, "shift": 5.0,
    },
    "wan22-5b": {
        "name": "Wan 2.2 Bild → Video 5B (Turbo)",
        "desc": "Klein und schnell (Turbo, 4 Schritte), 720p mit 24 Bildern/s. Sichtbar schwächere Bewegung als 14B "
                "und nur wenige LoRAs (Basis „Wan Video 2.2 TI2V-5B“). Gut für schnelle Versuche.",
        "dir": "wan22-ti2v-5b",
        "files": [
            (BASE5, "model_index.json"), (BASE5, "scheduler/scheduler_config.json"),
            (BASE5, "transformer/config.json"),
            (BASE5, "vae/config.json"), (BASE5, "vae/diffusion_pytorch_model.safetensors"),
            ("hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF", "Wan2_2-TI2V-5B-Turbo-Q8_0.gguf", "turbo.gguf"),
        ],
        "civitai_bases": ["Wan Video 2.2 TI2V-5B"],
        "size_gb": 8.2, "two_experts": False, "fps": 24, "frames": 121, "area": 704 * 1280, "mod": 32,
        "fast_steps": 4, "steps": 4, "cfg": 1.0, "shift": 5.0, "turbo": True,
    },
}


# ---------------------------------------------------------------- Download / Status
_dl: dict[str, dict] = {}
_sizes: dict[tuple, int] = {}


def _local(spec: dict, f: tuple) -> Path:
    return VIDEO_DIR / spec["dir"] / (f[2] if len(f) > 2 else f[1])


def _resolve(f: tuple) -> tuple:
    """Platzhalter (Dateiname None) auflösen: bevorzugt Q8_0, sonst Q6_K/Q5_K_M aus dem Repository."""
    if f[1] is not None:
        return f
    from huggingface_hub import HfApi
    names = [s.rfilename for s in HfApi().model_info(f[0]).siblings if s.rfilename.endswith(".gguf")]
    for q in ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M"):
        hit = next((n for n in names if q in n), None)
        if hit:
            return (f[0], hit, *f[2:])
    raise RuntimeError(f"Keine passende GGUF-Datei in {f[0]}")


def _size(repo: str, path: str) -> int:
    key = (repo, path)
    if key not in _sizes:
        from huggingface_hub import HfApi
        info = HfApi().model_info(repo, files_metadata=True)
        for s in info.siblings:
            _sizes[(repo, s.rfilename)] = s.size or 0
    return _sizes.get(key, 0)


def _all_files(mid: str) -> list[tuple[dict, tuple]]:
    spec = MODELS[mid]
    return [(COMMON, f) for f in COMMON["files"]] + [(spec, f) for f in spec["files"]]


def installed(mid: str) -> bool:
    return all(_local(s, f).exists() for s, f in _all_files(mid))


def disk_size(mid: str) -> int:
    d = VIDEO_DIR / MODELS[mid]["dir"]
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file()) if d.exists() else 0


# ---------------------------------------------------------------- Python-Pakete
# Mindestversionen, mit denen Wan 2.2 getestet ist. Ältere Installationen haben z. B. diffusers 0.32 – das kennt
# Wan 2.2 (zwei Modellhälften, GGUF) noch nicht. Das Selbst-Update installiert nur Fehlendes, deshalb hier prüfen.
DEPS = [("diffusers", "0.43"), ("gguf", "0.10"), ("ftfy", None), ("imageio", None), ("imageio-ffmpeg", None)]
_fix = {"running": False, "done": False, "ok": None, "log": ""}


def _ver(s: str) -> tuple:
    import re
    return tuple(int(x) for x in re.findall(r"\d+", s.split("+")[0])[:3])


def deps() -> list[str]:
    """Probleme mit den für Videos nötigen Paketen (leer = alles in Ordnung)."""
    import sys
    from importlib import metadata
    if sys.version_info < (3, 11):  # diffusers 0.43+ gibt es erst ab Python 3.11 – Paket-Knopf hilft hier nicht
        return [f"Python {sys.version_info.major}.{sys.version_info.minor} ist zu alt – Videos brauchen Python 3.11 oder 3.12"]
    out = []
    for name, need in DEPS:
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            out.append(f"{name} fehlt")
            continue
        if need and _ver(have) < _ver(need):
            out.append(f"{name} {have} ist zu alt (nötig: {need} oder neuer)")
    return out


def fix_deps() -> dict:
    """Fehlende/alte Pakete im Hintergrund per pip installieren. Danach ist ein Neustart nötig."""
    if _fix["running"]:
        return dict(_fix)
    import subprocess
    import sys

    def work():
        args = [f"{n}>={v}" if v else n for n, v in DEPS]
        _fix.update(running=True, done=False, ok=None, log="Installiere " + ", ".join(args) + " …")
        print("[Video] pip install -U", *args)
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", *args], capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = r.returncode == 0
            _fix.update(ok=ok, log=("Fertig – bitte WAI Studio neu starten." if ok else
                                    "Installation fehlgeschlagen:\n" + (r.stdout[-1200:] + r.stderr[-1500:]).strip()))
            print("[Video] pip:", "ok" if ok else r.stderr[-2000:])
        except Exception as e:  # noqa: BLE001
            _fix.update(ok=False, log=f"Installation fehlgeschlagen: {e}")
        finally:
            _fix.update(running=False, done=True)
    threading.Thread(target=work, daemon=True).start()
    return {**_fix, "running": True}


def status() -> dict:
    out = []
    for mid, spec in MODELS.items():
        d = _dl.get(mid) or {}
        common_ok = all(_local(COMMON, f).exists() for f in COMMON["files"])
        out.append({"id": mid, "name": spec["name"], "desc": spec["desc"], "installed": installed(mid),
                    "need_gb": round(spec["size_gb"] + (0 if common_ok else COMMON_GB), 1),
                    "size_gb": round(disk_size(mid) / 1e9, 1), "download": {k: v for k, v in d.items() if k != "cancel"}})
    common = VIDEO_DIR / COMMON["dir"]
    import sys
    from . import gpu
    return {"deps": deps(), "python_old": sys.version_info < (3, 11), "no_gpu": gpu.IS_MAC or not gpu.cuda_ok(), "fix": dict(_fix), "models": out, "common_gb": round(sum(p.stat().st_size for p in common.rglob("*") if p.is_file()) / 1e9, 1)
            if common.exists() else 0, "loras": list_loras()}


def download(mid: str):
    if mid not in MODELS:
        raise ValueError("Unbekanntes Video-Modell")
    if _dl.get(mid, {}).get("status") in ("lädt", "startet"):
        return
    _dl[mid] = {"status": "startet", "done": 0, "total": 0, "speed": 0, "file": "", "error": None, "cancel": False}
    threading.Thread(target=_download, args=(mid,), daemon=True).start()


def cancel_download(mid: str):
    if mid in _dl:
        _dl[mid]["cancel"] = True


def _fetch(repo: str, path: str, dest: Path, size: int, st: dict, base: int, url: str | None = None, check=None):
    """Eine Datei direkt von Hugging Face laden: in <Ziel>.part, fortsetzbar (Range), Abbruch wirkt sofort.
    url: andere feste Adresse (dann ohne Hugging-Face-Anmeldung), check(part): Prüfung vor dem Umbenennen."""
    import requests
    from huggingface_hub import hf_hub_url
    from huggingface_hub.utils import build_hf_headers
    part = dest.with_name(dest.name + ".part")
    direct, url = bool(url), url or hf_hub_url(repo, path)
    attempt = 0
    while True:
        done = part.stat().st_size if part.exists() else 0
        if size and done >= size:
            break
        h = {"Accept-Encoding": "identity"} if direct else build_hf_headers()
        if done:
            h["Range"] = f"bytes={done}-"
        try:
            with requests.get(url, headers=h, stream=True, timeout=(20, 60), allow_redirects=True) as r:
                if r.status_code == 416 and done:  # schon vollständig (Größe wird unten geprüft)
                    break
                r.raise_for_status()
                mode = "ab" if r.status_code == 206 else "wb"   # 200: Server ignoriert Range → neu beginnen
                if mode == "wb":
                    done = 0
                hist = [(time.time(), done)]
                with open(part, mode) as fh:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        if st["cancel"]:
                            raise InterruptedError
                        fh.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        st["done"] = base + done
                        hist = [x for x in hist if now - x[0] < 8] + [(now, done)]
                        if now > hist[0][0]:
                            st["speed"] = max(0, (done - hist[0][1]) / (now - hist[0][0]))
            if not size or done >= size:
                break
            raise requests.ConnectionError("Verbindung unterbrochen")
        except requests.RequestException as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            attempt += 1
            if code in (401, 403, 404) or attempt >= 8:
                raise RuntimeError(f"Download von {Path(path).name} fehlgeschlagen: {e}") from e
            st["speed"] = 0
            for _ in range(min(30, 2 * attempt)):  # kurz warten, Abbruch weiter möglich
                if st["cancel"]:
                    raise InterruptedError
                time.sleep(1)
    if size and part.stat().st_size != size:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{Path(path).name}: Datei unvollständig – bitte erneut starten.")
    if check:
        check(part)
    part.replace(dest)


def _download(mid: str):
    from . import notify
    t0 = time.time()
    st = _dl[mid]
    try:
        files = [(s, _resolve(f)) for s, f in _all_files(mid)]
        todo = [(s, f) for s, f in files if not _local(s, f).exists()]
        st["total"] = sum(_size(f[0], f[1]) for _, f in todo)
        done_before = 0
        st["status"] = "lädt"
        for s, f in todo:
            if st["cancel"]:
                raise InterruptedError
            dest = _local(s, f)
            dest.parent.mkdir(parents=True, exist_ok=True)
            st["file"] = Path(f[1]).name
            size = _size(f[0], f[1])
            _fetch(f[0], f[1], dest, size, st, done_before)
            done_before += size
            st["done"] = done_before
        st.update(status="fertig", speed=0, file="")
        import shutil
        shutil.rmtree(VIDEO_DIR / ".tmp", ignore_errors=True)  # Reste älterer Versionen (hf_hub_download)
        notify.download_done(MODELS[mid]["name"], t0)
    except InterruptedError:  # .part bleibt liegen – erneut starten setzt fort
        st.update(status="abgebrochen", speed=0)
    except Exception as e:  # noqa: BLE001
        st.update(status="fehler", error=str(e), speed=0)
        notify.download_done(MODELS[mid]["name"], t0, str(e))


def is_busy() -> bool:
    """Läuft gerade ein Video-Auftrag (Modell in Benutzung)?"""
    return _busy["job"] is not None


def delete(mid: str):
    import shutil
    if is_busy():
        raise RuntimeError("Gerade läuft ein Video-Auftrag – bitte warten oder abbrechen und dann löschen.")
    if _dl.get(mid, {}).get("status") in ("lädt", "startet"):
        raise RuntimeError("Das Modell wird gerade heruntergeladen – erst den Download abbrechen.")
    unload()
    shutil.rmtree(VIDEO_DIR / MODELS[mid]["dir"], ignore_errors=True)
    if not any(installed(m) for m in MODELS) and not any(d.get("status") in ("lädt", "startet") for d in _dl.values()):
        # gemeinsamer Text-Encoder wird nicht mehr gebraucht
        shutil.rmtree(VIDEO_DIR / COMMON["dir"], ignore_errors=True)
        shutil.rmtree(EMB_DIR, ignore_errors=True)


# ---------------------------------------------------------------- Video-LoRAs
_prev_tried: set = set()


def _fetch_prev(url: str, target: Path):
    from .downloads import fetch_preview
    fetch_preview(url, target)


def list_loras() -> list[dict]:
    """Video-LoRAs in models/video_loras. High/Low-Paare (Wan 2.2 14B) werden zu einem Eintrag zusammengefasst."""
    groups: dict[str, dict] = {}
    for p in sorted(VIDEO_LORA_DIR.glob("*.safetensors")):
        part, key = _pair_part(p.stem)
        meta = _meta(p)
        g = groups.setdefault(key, {"name": key, "files": {}, "title": meta.get("modelName") or key,
                                    "base": meta.get("baseModel", ""), "preview": None,
                                    "trainedWords": meta.get("trainedWords") or [], "modelId": meta.get("modelId")})
        g["files"][part] = p.name
        stt = p.stat()
        g["added"] = max(g.get("added", 0), int(max(stt.st_ctime, stt.st_mtime)))
        prev = Path(str(p.with_suffix("")) + ".preview.jpg")
        if prev.exists() and not g["preview"]:
            g["preview"] = f"/video-lora-preview/{prev.name}"
        elif not prev.exists() and meta.get("preview") and p.name not in _prev_tried:
            _prev_tried.add(p.name)  # fehlende Vorschau einmal im Hintergrund nachladen (ältere Downloads)
            threading.Thread(target=_fetch_prev, args=(meta["preview"], prev), daemon=True).start()
    out = []
    for g in groups.values():
        g["model"] = "wan22-5b" if "TI2V-5B" in g["base"] else "wan22-14b"
        out.append(g)
    return out


def _pair_part(stem: str) -> tuple[str, str]:
    import re
    s = stem
    sep = r"[_\-. ]"
    m = None
    # erst eindeutige Namen (high/low, HN/LN), dann einzelne Buchstaben wie „NSFW-22-H-e8“
    for pat in (rf"(?:^|{sep})(high|low)(?:{sep}?noise)?(?:{sep}|$)", rf"(?:^|{sep})(hn|ln)(?:{sep}|$)",
                rf"(?:^|{sep})(h|l)(?:{sep}|$)"):
        m = re.search(pat, s, re.I)
        if m:
            break
    if not m:
        return "both", s
    tag = m.group(1).lower()
    part = "high" if tag in ("high", "hn", "h") else "low"
    key = (s[:m.start()] + "_" + s[m.end():]).strip("_-. ") or s
    return part, re.sub(r"[_\-. ]{2,}", "_", key)


def _meta(p: Path) -> dict:
    j = Path(str(p.with_suffix("")) + ".civitai.json")
    try:
        return json.loads(j.read_text(encoding="utf-8"))
    except Exception:
        return {}


def delete_lora(name: str):
    for g in list_loras():
        if g["name"] == name:
            for f in g["files"].values():
                stem = VIDEO_LORA_DIR / Path(f).stem
                for ext in (".safetensors", ".civitai.json", ".preview.jpg"):
                    Path(str(stem) + ext).unlink(missing_ok=True)


def installed_version_ids() -> set[int]:
    ids = set()
    for j in VIDEO_LORA_DIR.glob("*.civitai.json"):
        try:
            ids.add(int(json.loads(j.read_text(encoding="utf-8")).get("versionId", 0)))
        except Exception:
            pass
    return ids


# ---------------------------------------------------------------- Pipeline
_pipe = None
_pipe_id: str | None = None
_loras_loaded: dict[str, str] = {}   # Adapter-Name -> Datei
_emb_cache: dict = {}


_lowmem = {"on": False}  # sparsamer Modus (blockweise Auslagerung) für das geladene Modell aktiv?
_busy: dict = {"job": None}  # ID des laufenden Video-Auftrags
EMB_DIR = VIDEO_DIR / ".prompt_cache"  # kodierte Prompts (je ~4–8 MB) – spart den 11-GB-Text-Encoder bei Wiederholungen
EMB_MAX = 24


class _Cancelled(Exception):
    pass


def _check(job: dict):
    if job["cancel"]:
        raise _Cancelled()


def unload():
    global _pipe, _pipe_id
    if _pipe is None:
        return
    _pipe = _pipe_id = None
    _lowmem["on"] = False
    _loras_loaded.clear()
    _emb_cache.clear()
    gc.collect()
    from . import gpu
    gpu.empty_cache()


def _load(mid: str, job: dict):
    global _pipe, _pipe_id
    if _pipe is not None and _pipe_id == mid:
        return _pipe
    unload()
    import torch
    from diffusers import (AutoencoderKLWan, GGUFQuantizationConfig, UniPCMultistepScheduler,
                           WanImageToVideoPipeline, WanTransformer3DModel)
    spec = MODELS[mid]
    d = VIDEO_DIR / spec["dir"]
    q = GGUFQuantizationConfig(compute_dtype=torch.bfloat16)
    job["message"] = f"Lade {spec['name']} … (beim ersten Mal ca. 1–2 Min.)"

    def tr(file, sub):
        return WanTransformer3DModel.from_single_file(str(d / file), quantization_config=q, config=str(d),
                                                      subfolder=sub, torch_dtype=torch.bfloat16)
    if spec["two_experts"]:
        t1, t2 = tr("high.gguf", "transformer"), tr("low.gguf", "transformer_2")
    else:
        t1, t2 = tr("turbo.gguf", "transformer"), None
    vae = AutoencoderKLWan.from_pretrained(str(d), subfolder="vae", torch_dtype=torch.float32)
    sched = UniPCMultistepScheduler.from_pretrained(str(d), subfolder="scheduler")
    kw = dict(tokenizer=None, text_encoder=None, vae=vae, scheduler=sched, transformer=t1,
              image_encoder=None, image_processor=None)
    if spec["two_experts"]:
        kw.update(transformer_2=t2, boundary_ratio=0.9)
    else:
        kw.update(expand_timesteps=True)
    pipe = WanImageToVideoPipeline(**kw)
    pipe.enable_model_cpu_offload()
    pipe.set_progress_bar_config(disable=True)
    _pipe, _pipe_id = pipe, mid
    return pipe


def _commit_free_gb() -> float:
    """Freier „Commit“-Speicher unter Windows (RAM + Auslagerungsdatei) – daran scheitern große Modelle zuerst."""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong),
                        ("ap", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                        ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ave", ctypes.c_ulonglong)]
        m = MS()
        m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.apf / 1e9
    except Exception:  # noqa: BLE001
        return 999.0


def _out_of_memory(e: BaseException) -> bool:
    """Windows-Fehler 1455 („Auslagerungsdatei zu klein“) bzw. kein Speicher mehr."""
    return isinstance(e, MemoryError) or getattr(e, "winerror", None) == 1455 or "1455" in str(e)


def _memory_error() -> RuntimeError:
    return RuntimeError(f"Arbeitsspeicher voll (nur noch {_commit_free_gb():.0f} GB frei inkl. Auslagerungsdatei). "
                        "Andere speicherhungrige Programme schließen (z. B. ComfyUI, Spiele, viele Browser-Tabs) "
                        "und es noch einmal versuchen. Dauerhaft hilft eine größere Auslagerungsdatei "
                        "(Windows: „Erweiterte Systemeinstellungen“ → Leistung → Virtueller Arbeitsspeicher).")


def _cuda_oom(e: BaseException) -> bool:
    try:
        import torch
        if isinstance(e, getattr(torch, "OutOfMemoryError", torch.cuda.OutOfMemoryError)):
            return True
    except Exception:  # noqa: BLE001
        pass
    return "CUDA out of memory" in str(e)


def _vram_error() -> RuntimeError:
    return RuntimeError("Grafikspeicher voll. Ein kürzeres Video oder Standard-Qualität (480p) wählen und andere Programme "
                        "schließen, die die Grafikkarte nutzen (z. B. ComfyUI, Spiele, Browser mit Videos).")


def _emb_file(prompt: str, negative: str | None) -> Path:
    import hashlib
    h = hashlib.sha1(json.dumps([COMMON["dir"], prompt, negative], ensure_ascii=False).encode("utf-8")).hexdigest()
    return EMB_DIR / f"{h[:24]}.pt"


def _emb_load(prompt: str, negative: str | None):
    f = _emb_file(prompt, negative)
    if not f.exists():
        return None
    try:
        import torch
        d = torch.load(str(f), map_location="cpu", weights_only=True)
        f.touch()  # zuletzt benutzt → wird beim Aufräumen zuletzt gelöscht
        return d["pe"], d.get("ne")
    except Exception:  # noqa: BLE001 – kaputte Datei: neu berechnen
        f.unlink(missing_ok=True)
        return None


def _emb_store(prompt: str, negative: str | None, pe, ne):
    try:
        import torch
        EMB_DIR.mkdir(parents=True, exist_ok=True)
        f = _emb_file(prompt, negative)
        tmp = f.with_suffix(".tmp")
        torch.save({"pe": pe.contiguous(), **({"ne": ne.contiguous()} if ne is not None else {})}, str(tmp))
        tmp.replace(f)
        old = sorted(EMB_DIR.glob("*.pt"), key=lambda p: p.stat().st_mtime, reverse=True)[EMB_MAX:]
        for p in old:
            p.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001 – Cache ist optional
        print("[Video] Prompt-Cache nicht gespeichert:", e)


def _encode(mid: str, prompt: str, negative: str, cfg: bool, job: dict):
    """Prompt mit UMT5 auf der GPU kodieren, Encoder danach sofort wieder freigeben (Ergebnis wird gemerkt).
    Läuft vor dem Laden der großen Transformer; sind die schon geladen und ist der Speicher knapp, werden sie kurz entladen."""
    key = (prompt, negative if cfg else None)
    if key in _emb_cache:
        return _emb_cache[key]
    hit = _emb_load(*key)
    if hit is not None and (hit[1] is not None or not cfg):
        _emb_cache[key] = hit
        return hit
    import types

    import torch
    from diffusers import WanImageToVideoPipeline
    from transformers import AutoTokenizer, UMT5EncoderModel

    def make_room():
        job["message"] = "Speicher knapp – entlade Video-Modell kurz für den Text-Encoder …"
        keep = dict(_emb_cache)
        unload()
        _emb_cache.update(keep)
    # Der Encoder (11 GB) braucht beim Laden etwa so viel freien „Commit“-Speicher (RAM + Auslagerungsdatei)
    if _pipe is not None and _commit_free_gb() < 24:
        make_room()
    job["message"] = "Verarbeite Prompt (Text-Encoder) …"
    c = VIDEO_DIR / COMMON["dir"]
    tok = AutoTokenizer.from_pretrained(str(c / "tokenizer"))
    oom = (OSError, MemoryError, getattr(torch, "OutOfMemoryError", torch.cuda.OutOfMemoryError))
    try:
        te = UMT5EncoderModel.from_pretrained(str(c / "text_encoder"), torch_dtype=torch.bfloat16, device_map="cuda")
    except oom as e:
        if not (_out_of_memory(e) or _cuda_oom(e)):
            raise
        gc.collect()
        torch.cuda.empty_cache()
        if _pipe is None:
            raise (_vram_error() if _cuda_oom(e) else _memory_error()) from e
        make_room()  # zweiter Versuch ohne Video-Modell im Speicher
        gc.collect()
        try:
            te = UMT5EncoderModel.from_pretrained(str(c / "text_encoder"), torch_dtype=torch.bfloat16, device_map="cuda")
        except oom as e2:
            gc.collect()
            torch.cuda.empty_cache()
            if _cuda_oom(e2):
                raise _vram_error() from e2
            if _out_of_memory(e2):
                raise _memory_error() from e2
            raise
    try:
        ns = types.SimpleNamespace(tokenizer=tok, text_encoder=te, _execution_device=torch.device("cuda"))
        enc = lambda t: WanImageToVideoPipeline._get_t5_prompt_embeds(  # noqa: E731 – gleiche Kodierung wie die Pipeline
            ns, prompt=t, num_videos_per_prompt=1, max_sequence_length=512, device=torch.device("cuda"),
            dtype=torch.bfloat16).to("cpu")
        with torch.no_grad():
            pe = enc(prompt)
            ne = enc(negative) if cfg else None
    finally:
        del te
        gc.collect()
        torch.cuda.empty_cache()
    if len(_emb_cache) > 8:
        _emb_cache.clear()
    _emb_cache[key] = (pe, ne)
    _emb_store(*key, pe, ne)
    return pe, ne


def _apply_loras(mid: str, fast: bool, loras: list[dict], job: dict):
    """Lightning (4 Schritte) + eigene Video-LoRAs; bei 14B jeweils High-/Low-Noise-Teil in den passenden Experten."""
    pipe, spec = _pipe, MODELS[mid]
    d = VIDEO_DIR / spec["dir"]
    want_hi, want_lo = [], []   # (adapter, datei, gewicht)
    if fast and spec["two_experts"]:
        want_hi.append(("lightning_hi", d / "lightning_high.safetensors", 1.0))
        want_lo.append(("lightning_lo", d / "lightning_low.safetensors", 1.0))
    groups = {g["name"]: g for g in list_loras()}
    for l in loras or []:
        g = groups.get(l.get("name"))
        if not g:
            raise RuntimeError(f"Video-LoRA nicht gefunden: {l.get('name')}")
        w = float(l.get("weight", 1.0))
        safe = "v_" + "".join(ch if ch.isalnum() else "_" for ch in g["name"])[-50:]
        hi = g["files"].get("high") or g["files"].get("both")
        lo = g["files"].get("low") or g["files"].get("both")
        if hi:
            want_hi.append((safe + "_hi", VIDEO_LORA_DIR / hi, w))
        if lo and spec["two_experts"]:
            want_lo.append((safe + "_lo", VIDEO_LORA_DIR / lo, w))
    # Nicht mehr gewählte eigene LoRAs ganz entfernen (sonst sammeln sie sich im Speicher an); Lightning bleibt
    wanted = {n for n, _, _ in want_hi + want_lo}
    _drop_adapters(pipe, [n for n in _loras_loaded if n not in wanted and not n.startswith("lightning")])
    for name, path, _ in want_hi + want_lo:
        if name not in _loras_loaded:
            _check(job)
            job["message"] = f"Lade LoRA {path.name} …"
            try:
                from safetensors.torch import load_file
                sd = load_file(str(path))
                if spec["two_experts"]:  # Teile für Wan 2.1 (Bild-Encoder-Anbindung) hat Wan 2.2 nicht → weglassen
                    sd = {k: v for k, v in sd.items()
                          if not any(x in k for x in ("image_embedder", "add_k_proj", "add_v_proj", "img_emb", "k_img", "v_img"))}
                pipe.load_lora_weights(sd, adapter_name=name, load_into_transformer_2=name.endswith("_lo"))
            except Exception as e:  # noqa: BLE001
                _drop_adapters(pipe, [name], loaded=False)  # halb geladene Reste weg, sonst scheitert der nächste Versuch
                if _out_of_memory(e) or _cuda_oom(e):
                    raise
                raise RuntimeError(f"Video-LoRA „{path.name}“ ließ sich nicht laden (passt sie zu {spec['name']}?): {e}") from e
            finally:
                sd = None
            _loras_loaded[name] = str(path)

    def setad(model, want):
        if model is None:
            return
        names = [n for n, _, _ in want]
        try:
            if names:
                model.enable_adapters()
                model.set_adapters(names, [w for _, _, w in want])
            elif _loras_loaded:
                model.disable_adapters()
        except Exception:  # noqa: BLE001 – Modell ohne geladene Adapter
            pass
    setad(pipe.transformer, want_hi)
    setad(getattr(pipe, "transformer_2", None), want_lo)


def _drop_adapters(pipe, names: list[str], loaded: bool = True):
    """Adapter aus dem passenden Experten löschen (…_lo steckt in transformer_2, alles andere in transformer)."""
    for name in names:
        model = getattr(pipe, "transformer_2", None) if name.endswith("_lo") else pipe.transformer
        try:
            if model is not None and name in (getattr(model, "peft_config", None) or {}):
                model.delete_adapters(name)
        except Exception as e:  # noqa: BLE001
            if loaded:
                print(f"[Video] LoRA-Adapter {name} ließ sich nicht entfernen:", e)
                continue  # bleibt geladen (nur deaktiviert)
        _loras_loaded.pop(name, None)
    if names:
        gc.collect()


_others_cache: dict = {"t": 0.0, "v": []}


def _gpu_others() -> list[tuple[str, float]]:
    """Andere Programme, die Grafikspeicher belegen (Windows-Leistungsindikatoren), größte zuerst.
    Die Abfrage dauert bis zu 30 s – das Ergebnis gilt deshalb 60 s."""
    if time.time() - _others_cache["t"] < 60:
        return _others_cache["v"]
    v = _gpu_others_query()
    _others_cache.update(t=time.time(), v=v)
    return v


def _gpu_others_query() -> list[tuple[str, float]]:
    import os
    import subprocess
    import sys
    if os.name != "nt":
        return []
    ps = (r"(Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | "
          r"ForEach-Object { if ($_.InstanceName -match 'pid_(\d+)_') { $p = Get-Process -Id $matches[1] -ErrorAction SilentlyContinue; "
          r"if ($p) { '{0}|{1}|{2}' -f $p.Id, $p.ProcessName, [int64]$_.CookedValue } } }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=30, creationflags=0x08000000).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    try:
        import torch
        total = torch.cuda.mem_get_info()[1]
    except Exception:  # noqa: BLE001
        total = 64e9
    usage: dict[str, float] = {}
    chat = sys.modules.get(__package__ + ".chat.llm")
    chat_pid = chat.LLM.pid() if chat else None
    for line in out.splitlines():
        try:
            pid, name, b = line.strip().split("|")
            b = float(b)
        except ValueError:
            continue
        if int(pid) == os.getpid() or b > total:  # eigener Prozess; unsinnige Werte (kommen bei manchen Programmen vor)
            continue
        name = "Sprachmodell (Chat)" if int(pid) == chat_pid else {"dwm": "Windows-Desktop"}.get(name, name)
        usage[name] = usage.get(name, 0) + b / 1e9
    return sorted(((n, g) for n, g in usage.items() if g >= 0.3), key=lambda x: -x[1])


def _fit_memory(pipe, spec: dict, w: int, h: int, frames: int, forwards: int, job: dict):
    """Passt ein Experte samt Zwischenergebnissen nicht in den freien Grafikspeicher, lagert Windows den Rest in den
    Arbeitsspeicher aus – die Grafikkarte wartet dann fast nur noch (10× langsamer und mehr). Dann (und im Schnellmodus
    immer) auf blockweise Auslagerung umschalten: Es liegt immer nur ein Block auf der Grafikkarte."""
    import torch
    models = [m for m in (pipe.transformer, getattr(pipe, "transformer_2", None)) if m is not None]
    c = pipe.transformer.config
    tokens = ((frames - 1) // 4 + 1) * (h // spec["mod"]) * (w // spec["mod"])
    # gemessen (RTX 4080, 14B): 2 s / 480p → ~3,9 GB, 5 s → ~9 GB Zwischenspeicher inkl. Verschnitt
    act = tokens * c.num_attention_heads * c.attention_head_dim * 2 * 28 / 1e9
    free_torch, total = torch.cuda.mem_get_info()
    spare = torch.cuda.memory_reserved() - torch.cuda.memory_allocated()
    weights = 0.0 if _lowmem["on"] else \
        max(sum(t.numel() * t.element_size() for t in list(m.parameters()) + list(m.buffers())) for m in models) / 1e9
    # Unter Windows zählt mem_get_info den Speicher anderer Programme (Discord, Desktop, Browser …) nur teilweise mit –
    # die langsame genaue Abfrage nur, wenn es nicht eindeutig reicht
    crit = act + 1.5 if (_lowmem["on"] or forwards <= 8) else weights + act + 0.5  # Schnellmodus → immer sparsam
    others = _gpu_others() if (free_torch + spare) / 1e9 < crit + 3 else []
    free = min(free_torch, total - sum(g for _, g in others) * 1e9 - 0.3e9)
    free = (free + spare) / 1e9
    hogs = ", ".join(f"{n} {g:.1f} GB" for n, g in others[:4])
    if act + 1.5 > free:  # reicht selbst im sparsamen Modus nicht → Windows lagert aus, es wird sehr langsam
        msg = (f"Sehr wenig Grafikspeicher frei ({free:.1f} GB, gebraucht ca. {act + 1.5:.1f} GB) – das Video wird sehr langsam."
               + (f" Belegt von: {hogs}." if hogs else "") + " Andere Programme schließen oder ein kürzeres Video wählen.")
        print("[Video]", msg)
        job["warning"] = msg
    if _lowmem["on"]:
        return
    need = weights + act + 0.5
    print(f"[Video] Grafikspeicher: frei {free:.1f} GB, gebraucht ca. {need:.1f} GB (Modell {weights:.1f} + Rechnen {act:.1f})"
          + (f"; andere Programme: {hogs}" if hogs else ""))
    # Im Schnellmodus (wenige Durchläufe) ist der sparsame Modus sogar schneller, weil das Umladen der ganzen
    # Experten (je ~10 GB) bei jedem Wechsel wegfällt (gemessen: 1 s-Clip 24 s statt 42 s). Normal lohnt nur bei vielen Schritten.
    if free >= need and forwards > 8:
        return
    print("[Video] → sparsamer Modus (Modell blockweise auf die Grafikkarte)")
    job["message"] = "Sparsamer Modus (Modell blockweise auf die Grafikkarte) …"
    pipe.remove_all_hooks()
    for m in models:
        m.to("cpu")
        m.enable_group_offload(onload_device=torch.device("cuda"), offload_device=torch.device("cpu"),
                               offload_type="block_level", num_blocks_per_group=1)
    pipe.vae.to("cuda")
    torch.cuda.empty_cache()
    _lowmem["on"] = True


def _cancel_hooks(pipe, job: dict) -> list:
    """Abbrechen sofort statt erst am Ende eines Schritts (der bei knappem Speicher Minuten dauern kann):
    vor jedem Transformer-Block und jedem VAE-Dekodierschritt nachsehen, ob abgebrochen wurde."""
    def check(*_):
        if job["cancel"]:
            raise _Cancelled()
    mods = [b for m in (pipe.transformer, getattr(pipe, "transformer_2", None)) if m is not None for b in m.blocks]
    mods.append(pipe.vae.decoder)
    return [m.register_forward_pre_hook(check) for m in mods]


def _size_for(img: Image.Image, spec: dict) -> tuple[int, int]:
    """Zielgröße mit dem Seitenverhältnis des Bildes, Fläche wie das Modell (480p bzw. 720p)."""
    ar = img.height / img.width
    m = spec["mod"]
    h = round(math.sqrt(spec["area"] * ar) / m) * m
    w = round(math.sqrt(spec["area"] / ar) / m) * m
    return max(m, w), max(m, h)


def preload(engine, job: dict, mid: str):
    """Nur laden (Rechtsklick auf die Modell-Anzeige oben)."""
    from . import gpu
    if not gpu.cuda_ok() or deps() or not installed(mid):
        raise RuntimeError("Das Video-Modell lässt sich gerade nicht laden. Unter „Bild → Video“ steht, was fehlt.")
    if engine.pipe is not None:
        engine._free()
    _busy["job"] = job.get("id") or "?"
    try:
        _load(mid, job)
    except Exception as e:
        ram, vram = _out_of_memory(e), _cuda_oom(e)
        _cleanup(full=True)
        if ram or vram:
            raise (_vram_error() if vram else _memory_error()) from e
        raise
    finally:
        _busy["job"] = None


def run(engine, job: dict, p: dict):
    """Video-Job (aus dem Engine-Worker): Bild-Modell entladen, Video erzeugen, als MP4 (+ optional GIF) speichern."""
    import sys
    from . import gpu
    if not gpu.cuda_ok():
        raise RuntimeError("Bild → Video braucht eine NVIDIA-Grafikkarte (Wan 2.2). Auf dem Mac (Apple-Chip) "
                           "wäre es viel zu langsam und bräuchte zu viel Speicher – dort ist es abgeschaltet.")
    bad = deps()
    if _fix["done"] and _fix["ok"]:
        raise RuntimeError("Die Video-Pakete wurden gerade aktualisiert – bitte WAI Studio einmal neu starten.")
    if bad:
        raise RuntimeError("Für Videos fehlen Python-Pakete oder sind zu alt: " + "; ".join(bad)
                           + (". Anleitung: Update-Center → „Python & Pakete“." if sys.version_info < (3, 11) else
                              ". Im Bereich „Bild → Video“ auf „Pakete installieren“ klicken und danach neu starten."))
    import torch
    from .engine import MAX_SEED, decode_image
    mid = p.get("model") or "wan22-14b"
    if mid not in MODELS:
        raise RuntimeError("Unbekanntes Video-Modell")
    if not installed(mid):
        raise RuntimeError(f"{MODELS[mid]['name']} ist nicht installiert – im Update-Center unter „Video-Modelle“ herunterladen.")
    spec = MODELS[mid]
    img = decode_image(p.get("image"))
    if img is None:
        raise RuntimeError("Kein Startbild angegeben.")
    if engine.pipe is not None:
        job["message"] = "Entlade Bild-Modell (Platz für das Video-Modell) …"
        engine._free()
    remember_model("video:" + mid)
    fast = bool(p.get("fast", True)) or spec.get("turbo")
    steps = int(p.get("steps") or (spec["fast_steps"] if fast else spec["steps"]))
    cfg_scale = 1.0 if fast else float(p.get("cfg") or spec["cfg"])
    seconds = float(p.get("seconds", 5))
    frames = int(round(seconds * spec["fps"] / 4)) * 4 + 1   # Wan: 4n+1 Bilder
    frames = max(17, min(frames, 4 * 40 + 1 if mid == "wan22-14b" else 4 * 50 + 1))
    seed = int(p.get("seed", -1))
    if seed < 0:
        seed = random.randint(0, MAX_SEED)
    w, h = _size_for(img, spec)
    if p.get("quality") == "hoch" and mid == "wan22-14b":
        w, h = _size_for(img, dict(spec, area=720 * 1280))
    img = img.convert("RGB").resize((w, h), Image.LANCZOS)

    job["total"] = steps
    neg = p.get("negative") or ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
                                "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，"
                                "手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")
    _busy["job"] = job.get("id") or "?"
    pipe = kw = out = pe = ne = None
    try:
        _check(job)
        pe, ne = _encode(mid, p.get("prompt", ""), neg, cfg_scale > 1, job)  # vor dem großen Modell (Speicher)
        _check(job)
        pipe = _load(mid, job)
        _check(job)
        _apply_loras(mid, fast, p.get("loras") or [], job)
        _check(job)
        pipe.scheduler = pipe.scheduler.__class__.from_config(pipe.scheduler.config, flow_shift=float(spec["shift"]))
        pipe.vae.enable_tiling() if hasattr(pipe.vae, "enable_tiling") else None

        _fit_memory(pipe, spec, w, h, frames, steps * (2 if cfg_scale > 1 else 1), job)
        _check(job)
        t0 = time.time()

        def cb(pipe_, i, t, kw):
            job["step"] = i + 1
            el = time.time() - t0
            left = steps - (i + 1)
            if left:  # Restzeit aus dem Schnitt der bisherigen Schritte (+ Zusammensetzen am Ende, ca. 1 Schritt)
                rest = el / (i + 1) * (left + 1)
                eta = f" · noch ca. {rest / 60:.0f} Min." if rest >= 90 else f" · noch ca. {max(5, round(rest / 5) * 5):.0f} s"
            else:
                eta = " · setze Video zusammen …"
            job["message"] = f"Video: Schritt {i + 1}/{steps} · {el:.0f} s{eta}" + (" · sparsamer Modus" if _lowmem["on"] else "")
            if job["cancel"]:
                pipe_._interrupt = True
            return kw
        job["message"] = f"Erzeuge Video ({w}×{h}, {frames} Bilder) …"
        # Embeddings liegen im Cache auf der CPU – die Pipeline erwartet sie auf der Grafikkarte
        kw = dict(image=img, prompt_embeds=pe.to("cuda"), negative_prompt_embeds=ne.to("cuda") if ne is not None else None,
                  height=h, width=w, num_frames=frames, num_inference_steps=steps, guidance_scale=cfg_scale,
                  generator=torch.Generator("cpu").manual_seed(seed), callback_on_step_end=cb, output_type="pil")
        if spec["two_experts"]:
            kw["guidance_scale_2"] = cfg_scale
        hooks = _cancel_hooks(pipe, job)
        try:
            out = pipe(**kw)
        finally:
            for hk in hooks:
                hk.remove()
        _check(job)  # per Callback unterbrochen
        frames_out = out.frames[0]
        out = kw = None
        job["message"] = "Speichere Video …"
        res = save(frames_out, spec["fps"], dict(p, image=None, seed=seed, width=w, height=h, frames=len(frames_out),
                                                   model=mid, steps=steps, cfg=cfg_scale, fast=fast),
                   gif=bool(p.get("gif")))
        res["seconds"] = round(time.time() - t0)
        job["videos"] = [res]
        job["images"] = [{"url": res["thumb"], "seed": seed, "width": w, "height": h}]
    except _Cancelled:
        pipe = kw = out = None
        _cleanup()
    except Exception as e:
        import traceback
        ram, vram = _out_of_memory(e), _cuda_oom(e)
        traceback.clear_frames(e.__traceback__)  # Zwischenergebnisse in der Fehlerspur freigeben (Grafikspeicher)
        pipe = kw = out = None
        _cleanup(full=ram)  # Arbeitsspeicher voll → Video-Modell ganz entladen
        if vram:
            raise _vram_error() from e
        if ram:
            raise _memory_error() from e
        raise
    finally:
        _busy["job"] = None


def _cleanup(full: bool = False):
    """Nach Abbruch/Fehler: Experten von der Grafikkarte nehmen, ggf. alles entladen, Speicher freigeben."""
    if _pipe is not None and not _lowmem["on"]:
        try:
            _pipe.maybe_free_model_hooks()
        except Exception:  # noqa: BLE001
            pass
    if full:
        unload()
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def save(frames: list, fps: int, meta: dict, gif: bool = False) -> dict:
    import imageio.v2 as imageio
    import numpy as np
    # erst in den Zwischenordner – gespeichert wird wie bei Bildern erst mit „💾 Speichern“ (keep)
    day = VIDEO_UNSAVED / datetime.now().strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    stem = day / f"{datetime.now().strftime('%H%M%S')}_{meta.get('seed', 0)}"
    mp4 = stem.with_suffix(".mp4")
    wr = imageio.get_writer(str(mp4), fps=fps, codec="libx264", quality=8, macro_block_size=16,
                            pixelformat="yuv420p", ffmpeg_params=["-movflags", "+faststart"])
    try:
        for f in frames:
            wr.append_data(np.asarray(f.convert("RGB")))
    except BaseException:
        try:
            wr.close()
        finally:
            mp4.unlink(missing_ok=True)  # halbfertige Datei nicht in der Liste zeigen
        raise
    wr.close()
    thumb = stem.with_suffix(".jpg")
    frames[0].convert("RGB").save(thumb, quality=88)
    stem.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    if gif:
        make_gif(mp4)
    return _entry(mp4, meta)


VIDEO_EXTS = (".mp4", ".jpg", ".json", ".gif")


def _entry(v: Path, meta: dict | None = None) -> dict:
    if meta is None:
        try:
            meta = json.loads(v.with_suffix(".json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            meta = {}
    return {"url": _url(v), "thumb": _url(v.with_suffix(".jpg")) if v.with_suffix(".jpg").exists() else None,
            "gif": _url(v.with_suffix(".gif")) if v.with_suffix(".gif").exists() else None,
            "path": v.relative_to(OUTPUT_DIR).as_posix(), "seed": meta.get("seed"), "prompt": meta.get("prompt", ""),
            "model": meta.get("model"), "saved": VIDEO_UNSAVED not in v.parents,
            "time": datetime.fromtimestamp(v.stat().st_mtime).strftime("%d.%m.%Y %H:%M")}


def last_frame(path: str) -> str:
    """Letztes Bild eines Videos als PNG-Data-URL – als Startbild für den nächsten Clip (Videos aneinanderhängen)."""
    import base64
    import io

    import imageio.v2 as imageio
    src = (OUTPUT_DIR / path).resolve()
    if OUTPUT_DIR.resolve() not in src.parents or src.suffix.lower() != ".mp4" or not src.is_file():
        raise FileNotFoundError("Video nicht (mehr) vorhanden")
    rd = imageio.get_reader(str(src))
    try:
        frame = None
        for frame in rd:  # bis zum Ende lesen (count_frames ist bei manchen Dateien ungenau)
            pass
    finally:
        rd.close()
    if frame is None:
        raise FileNotFoundError("Video enthält keine Bilder")
    buf = io.BytesIO()
    Image.fromarray(frame).convert("RGB").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def keep(path: str) -> dict:
    """„💾 Speichern“: Video (mit Vorschaubild, Einstellungen, GIF) aus dem Zwischenordner zu den gespeicherten Videos."""
    src = (OUTPUT_DIR / path).resolve()
    if VIDEO_UNSAVED.resolve() not in src.parents or src.suffix.lower() != ".mp4" or not src.is_file():
        raise FileNotFoundError("Video nicht (mehr) vorhanden")
    dst_dir = VIDEO_OUT / src.parent.name
    dst_dir.mkdir(parents=True, exist_ok=True)
    stem, n = src.stem, 1
    while (dst_dir / f"{stem}.mp4").exists():
        stem, n = f"{src.stem}_{n}", n + 1
    for ext in VIDEO_EXTS:
        if src.with_suffix(ext).exists():
            src.with_suffix(ext).replace(dst_dir / f"{stem}{ext}")
    return _entry(dst_dir / f"{stem}.mp4")


def make_gif(mp4: Path, width: int = 400, fps: int = 12) -> Path:
    """GIF aus einem Video (kleiner, mit eigener Farbpalette für gute Qualität)."""
    import imageio.v2 as imageio
    gif = mp4.with_suffix(".gif")
    if gif.exists():
        return gif
    rd = imageio.get_reader(str(mp4))
    src_fps = rd.get_meta_data().get("fps", 16)
    step = max(1.0, src_fps / fps)  # gleichmäßig auf ca. 12 Bilder/s ausdünnen
    frames, nxt = [], 0.0
    for i, fr in enumerate(rd):
        if i < nxt:
            continue
        nxt += step
        im = Image.fromarray(fr)
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        frames.append(im)
    rd.close()
    pal = frames[len(frames) // 2].convert("P", palette=Image.ADAPTIVE, colors=256)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]  # ohne Dithering: viel kleiner, Anime-Flächen bleiben sauber
    q[0].save(gif, save_all=True, append_images=q[1:], duration=round(1000 * step / src_fps), loop=0, optimize=True)
    return gif


def _url(p: Path) -> str:
    return "/outputs/" + p.relative_to(OUTPUT_DIR).as_posix()


def list_videos(limit: int = 60) -> list[dict]:
    """Gespeicherte und (noch) nicht gespeicherte Videos, neueste zuerst."""
    vids = [v for d in (VIDEO_OUT, VIDEO_UNSAVED) if d.exists() for v in d.rglob("*.mp4")]
    vids = sorted(vids, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return [_entry(v) for v in vids]
