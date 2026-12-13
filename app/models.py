"""Lokale Modelle: eigene Ordner + eingebundene Ordner (ComfyUI, Forge, A1111 …),
mit Architektur-Erkennung über den safetensors-Header (ohne die Datei zu laden)."""
from __future__ import annotations

import json
import re
import struct
from functools import lru_cache
from pathlib import Path

from .config import CHECKPOINT_DIR, LORA_DIR, VAE_DIR, load_config

PREVIEW_SUFFIXES = (".preview.jpg", ".preview.png", ".preview.jpeg", ".preview.webp", ".png", ".jpg", ".jpeg", ".webp")


def _dirs(own: Path, key: str) -> list[Path]:
    out = [own]
    for p in load_config().get(key) or []:
        d = Path(p)
        if d.is_dir() and d.resolve() != own.resolve():
            out.append(d)
    return out


def checkpoint_dirs() -> list[Path]:
    return _dirs(CHECKPOINT_DIR, "extra_checkpoint_dirs")


def vae_dirs() -> list[Path]:
    """models/vae plus der „vae“-Ordner neben eingebundenen Checkpoint-Ordnern (z. B. ComfyUI/models/vae)."""
    out = [VAE_DIR]
    for d in checkpoint_dirs()[1:]:
        v = d.parent / "vae"
        if v.is_dir() and v.resolve() not in [x.resolve() for x in out]:
            out.append(v)
    return out


def _vae_latent_channels(path: Path) -> int | None:
    """Kanäle des VAE-Latents aus dem Header: 4 = SD/SDXL, 16 = Flux/SD3 u. a. (passt nicht)."""
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n > 50_000_000:
                return None
            h = json.loads(f.read(n))
    except Exception:
        return None
    for k in ("decoder.conv_in.weight", "first_stage_model.decoder.conv_in.weight", "vae.decoder.conv_in.weight"):
        if k in h:
            return h[k]["shape"][1]
    return None


def list_vaes() -> list[dict]:
    out, seen = [], set()
    for d in vae_dirs():
        for p in sorted(d.glob("*.safetensors"), key=lambda x: x.name.lower()):
            if p.name in seen:
                continue
            ch = _vae_latent_channels(p)
            if ch != 4:
                continue  # kein VAE oder andere Architektur (Flux, SD3, Wan …)
            seen.add(p.name)
            n = p.name.lower()
            out.append({"name": p.name, "external": d != VAE_DIR, "size_mb": round(p.stat().st_size / 1e6),
                        "sd15": bool(re.search(r"sd-?1|v1-5|vae-ft-|kl-f8|orangemix|anything", n))})
    return out


def find_vae(name: str) -> Path | None:
    for d in vae_dirs():
        p = d / name
        if p.is_file():
            return p
    return None


def lora_dirs() -> list[Path]:
    return _dirs(LORA_DIR, "extra_lora_dirs")


def _header(path: str) -> tuple[list[str], dict]:
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if n > 200_000_000:
            raise ValueError("ungültiger Header")
        h = json.loads(f.read(n))
    meta = h.pop("__metadata__", {}) or {}
    return list(h.keys()), meta


def header(path: Path) -> tuple[list[str], dict]:
    """Voller Header (Schlüssel + __metadata__) – bewusst NICHT zwischengespeichert: die Metadaten enthalten
    oft ss_tag_frequency, Vorschaubilder u. Ä. (MB pro Datei). Für Listen/Scans header_summary nutzen."""
    try:
        return _header(str(path))
    except Exception:
        return [], {}


# Schlüssel-Merkmale von LoRA/LyCORIS-Dateien (für den PC-Scan)
LORA_KEY_MARKS = ("lora_", "lora.", ".lora_down", ".lora_up", "lora_a", "lora_b", "hada_", "lokr_", ".oft_", "loha")
# kleine Metadaten-Felder, die für Architektur/Familie gebraucht werden
_SMALL_META = ("ss_base_model_version", "ss_sd_model_name", "ss_base_model", "modelspec.title", "ss_output_name")


@lru_cache(maxsize=4096)
def _summary(path: str, mtime: float) -> dict:
    keys, meta = _header(path)
    low = [k.lower() for k in keys[:4000]]
    return {
        "n_keys": len(keys),
        "lora_like": any(any(m in k for m in LORA_KEY_MARKS) for k in low),
        "lora_arch": _lora_arch_of(keys, meta),
        "ckpt_arch": _ckpt_arch_of(keys),
        "vpred": "v_pred" in keys,
        "meta": {k: str(meta[k])[:300] for k in _SMALL_META if k in meta},
    }


def header_summary(path: Path) -> dict:
    """Kleine, zwischengespeicherte Auswertung des Headers (wenige hundert Byte pro Datei)."""
    try:
        return _summary(str(path), path.stat().st_mtime)
    except Exception:
        return {"n_keys": 0, "lora_like": False, "lora_arch": "unbekannt", "ckpt_arch": "unbekannt",
                "vpred": False, "meta": {}}


@lru_cache(maxsize=512)
def _autov1(path: str, mtime: float) -> str:
    import hashlib
    with open(path, "rb") as f:
        f.seek(0x100000)
        return hashlib.sha256(f.read(0x10000)).hexdigest()[:8].upper()


def autov1(path: Path) -> str:
    """A1111-/Civitai-'AutoV1'-Hash – unterscheidet Versionen gleicher Größe in Millisekunden."""
    try:
        return _autov1(str(path), path.stat().st_mtime)
    except Exception:
        return ""


_SHA_CACHE = CHECKPOINT_DIR.parent / ".hashcache.json"


def sha256_cached(path: Path) -> str:
    """Voller SHA256 (für Checkpoints mit gleichem AutoV1-Hash), zwischengespeichert nach Pfad + Änderungszeit."""
    import hashlib
    try:
        cache = json.loads(_SHA_CACHE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    key = f"{path}|{path.stat().st_mtime}|{path.stat().st_size}"
    if key not in cache:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 24), b""):
                h.update(chunk)
        cache[key] = h.hexdigest().upper()
        _SHA_CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return cache[key]


def checkpoint_info(path: Path) -> dict:
    """Familie (wai / noobai / andere), v-prediction und gespeicherter Datentyp – aus Name und Header."""
    name = path.name.lower()
    vpred = header_summary(path)["vpred"] or "noobai-xl-vpred" in name or "v-pred" in name or "vpred" in name
    fams = _families()
    fam = fams.get(str(path))
    if not fam:
        if "noob" in name or vpred:
            fam = "noobai"
        elif "wai" in name or "illustrious" in name or "illu" in name:
            fam = "wai"
        else:
            fam = "andere"
    try:
        dtype = _dtype(str(path), path.stat().st_mtime)
    except Exception:
        dtype = None
    return {"family": fam, "vpred": vpred, "dtype": dtype}


@lru_cache(maxsize=256)
def _dtype(path: str, mtime: float) -> str | None:
    from collections import Counter
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        h = json.loads(f.read(n))
    c = Counter(v["dtype"] for k, v in h.items() if k.startswith("model.") and isinstance(v, dict))
    return c.most_common(1)[0][0] if c else None


def lora_family(path: Path, base_model: str | None, names: str = "") -> str:
    """Wofür eine LoRA trainiert wurde: wai (Illustrious), noobai, pony, sdxl oder unbekannt."""
    b = (base_model or "").lower()
    n = names.lower()
    if "noob" in n and re.search(r"illu|wai", n):
        return "beide"  # z. B. Version "noobai/illustrious"
    if "noob" in b:
        return "noobai"
    if "illustrious" in b:
        return "wai"
    if "pony" in b:
        return "pony"
    if b.startswith("sdxl"):
        return "sdxl"
    meta = header_summary(path)["meta"]
    src = " ".join(str(meta.get(k, "")) for k in ("ss_sd_model_name", "ss_base_model", "modelspec.title",
                                                   "ss_output_name")).lower()
    if "noob" in src:
        return "noobai"
    if "illustrious" in src or "wai" in src or "illu" in src:
        return "wai"
    if "pony" in src:
        return "pony"
    return "unbekannt"


_FAM_FILE = CHECKPOINT_DIR.parent / ".ckpt_family.json"


def _families() -> dict:
    try:
        return json.loads(_FAM_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def remember_family(path: Path, fam: str):
    """Vom Update-Center per Hash bestätigte Zuordnung merken (Datei kann beliebig heißen)."""
    d = _families()
    if d.get(str(path)) != fam:
        d[str(path)] = fam
        _FAM_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")


def checkpoint_arch(path: Path) -> str:
    try:
        if path.stat().st_size < 1024:
            return "defekt"
    except OSError:
        return "defekt"
    return header_summary(path)["ckpt_arch"]


def _ckpt_arch_of(keys: list[str]) -> str:
    if not keys:
        return "unbekannt"
    if any(k.startswith("conditioner.embedders.1.") for k in keys):
        return "SDXL"
    if any(k.startswith("cond_stage_model.") for k in keys):
        return "SD1.x"
    return "andere"


def lora_arch(path: Path) -> str:
    try:
        if path.stat().st_size < 1024:
            return "defekt"
    except OSError:
        return "defekt"
    return header_summary(path)["lora_arch"]


def _lora_arch_of(keys: list[str], meta: dict) -> str:
    if not keys:
        return "unbekannt"
    base = str(meta.get("ss_base_model_version", "")).lower()
    if base.startswith("sdxl"):
        return "SDXL"
    if base.startswith(("sd_v1", "sd_v2")):
        return "SD1.x"
    if any("lora_te2_" in k or "text_encoder_2." in k or "lora_unet_input_blocks" in k
           or "lora_unet_output_blocks" in k or "lora_unet_middle_block" in k for k in keys):
        return "SDXL"
    if any(k.startswith("diffusion_model.") and ("input_blocks." in k or "output_blocks." in k or "middle_block." in k) for k in keys):
        # Original-UNet-Namen (ComfyUI/OneTrainer): SDXL hat eine Klassen-Einbettung und mehrere Transformer-Blöcke
        return "SDXL" if any(".label_emb." in k or "transformer_blocks.2." in k for k in keys) else "SD1.x"
    if any("double_blocks" in k or "single_blocks" in k or "single_transformer_blocks" in k for k in keys):
        return "andere"  # Flux (auch im Kohya-Format „lora_unet_double_blocks_…“)
    if any(k.startswith(("unet.", "lora_unet_")) for k in keys):
        # SDXL hat bis zu 10 Transformer-Blöcke pro Attention, SD1.x nur einen
        if any("transformer_blocks.2." in k or "transformer_blocks_2_" in k for k in keys):
            return "SDXL"
        return "SD1.x"
    return "andere"  # z. B. Flux, Anima, Z-Image, Wan …


def _scan(dirs: list[Path], recursive_extra: bool = True) -> dict[str, tuple[Path, bool]]:
    """name -> (Pfad, extern). Name = relativer Pfad mit '/' (eigene Ordner haben Vorrang)."""
    found: dict[str, tuple[Path, bool]] = {}
    for i, d in enumerate(dirs):
        it = d.rglob("*.safetensors") if (i > 0 and recursive_extra) else d.glob("*.safetensors")
        for p in it:
            if p.name.endswith(".part"):
                continue
            name = p.relative_to(d).as_posix()
            found.setdefault(name, (p, i > 0))
    return found


def list_checkpoints() -> list[dict]:
    out = []
    for name, (p, ext) in sorted(_scan(checkpoint_dirs()).items(), key=lambda x: x[0].lower()):
        arch = checkpoint_arch(p)
        if ext and arch not in ("SDXL", "unbekannt"):
            continue  # fremde Architekturen aus eingebundenen Ordnern ausblenden
        out.append({"name": name, "path": str(p), "external": ext, "arch": arch, "size": p.stat().st_size})
    return out


def list_loras() -> list[dict]:
    out = []
    for name, (p, ext) in sorted(_scan(lora_dirs()).items(), key=lambda x: x[0].lower()):
        out.append({"name": name, "path": p, "external": ext, "arch": lora_arch(p)})
    return out


def find_checkpoint(name: str) -> Path | None:
    hit = _scan(checkpoint_dirs()).get(name)
    return hit[0] if hit else None


def find_lora(name: str) -> Path | None:
    for d in lora_dirs():
        p = (d / name)
        try:
            p.resolve().relative_to(d.resolve())
        except ValueError:
            continue
        if p.is_file():
            return p
    return None


def lora_sidecar(p: Path) -> dict:
    meta_file = p.with_suffix(".civitai.json")
    if meta_file.exists():
        try:
            return json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def lora_preview(p: Path) -> Path | None:
    stem = p.with_suffix("")
    for suf in PREVIEW_SUFFIXES:
        c = Path(str(stem) + suf)
        if c.exists():
            return c
    return None
