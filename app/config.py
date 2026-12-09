"""Pfade, Standard-Einstellungen und persistente Konfiguration."""
from __future__ import annotations

import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
CHECKPOINT_DIR = MODELS_DIR / "checkpoints"
LORA_DIR = MODELS_DIR / "loras"
VAE_DIR = MODELS_DIR / "vae"
TAGGER_DIR = MODELS_DIR / "tagger"
OUTPUT_DIR = ROOT / "outputs"
COMIC_DIR = OUTPUT_DIR / "comics"
UNSAVED_DIR = OUTPUT_DIR / "_unsaved"      # frisch generiert, noch nicht in der Galerie
PANEL_DIR = COMIC_DIR / "_panels"         # Bilder von Comic-Panels (gehören zum Comic, nicht in die Galerie)
WEB_DIR = ROOT / "web"
CONFIG_FILE = ROOT / "config.json"
VERSION_FILE = ROOT / "version.json"

for _d in (CHECKPOINT_DIR, LORA_DIR, VAE_DIR, TAGGER_DIR, OUTPUT_DIR, COMIC_DIR, UNSAVED_DIR, PANEL_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Civitai-Modell-ID von "WAI-illustrious-SDXL"
WAI_MODEL_ID = 827184

# Basismodelle, deren LoRAs mit WAI (Illustrious-Basis) funktionieren
COMPATIBLE_BASE_MODELS = ["Illustrious"]
OPTIONAL_BASE_MODELS = ["NoobAI"]  # meist kompatibel, aber nicht garantiert

DEFAULTS = {
    "civitai_base_url": "https://civitai.red",
    "civitai_api_key": "",
    "civitai_username": "",
    "show_nsfw": False,
    "show_console": False,
    "theme": None,           # Farbschema (Einstellungen), wird von web/theme.js verwaltet   # Konsole zur Fehlersuche (Einstellungen)
    "blur_nsfw": True,
    "include_noobai": False,
    "checkpoint": "",
    "extra_checkpoint_dirs": [],
    "extra_lora_dirs": [],
    "fav_creators": [],  # Lieblings-Ersteller auf Civitai
    "low_vram": False,
    "vae_fp16_fix": True,
    # VAE: "" = wie vae_fp16_fix (fp16-fix bzw. im Modell), "builtin", "fp16fix" oder Dateiname aus models/vae
    "vae": "",
    "app_update_url": "",
    "github_repo": "ScopeBotlul/wai-studio",  # Quelle für Programm-Updates im Update-Center
    "default_positive": "masterpiece, best quality, amazing quality",
    "default_negative": "bad quality, worst quality, worst detail, sketch, censor, "
                        "lowres, bad anatomy, bad hands, extra digits, jpeg artifacts, watermark, signature",
    "styles": [
        {"name": "Anime Standard", "positive": "masterpiece, best quality, amazing quality, very aesthetic, absurdres", "negative": ""},
        {"name": "Manga S/W", "positive": "monochrome, greyscale, manga, screentone, lineart", "negative": "color"},
        {"name": "Aquarell", "positive": "watercolor (medium), traditional media, soft colors", "negative": ""},
        {"name": "Cinematisch", "positive": "cinematic lighting, depth of field, dramatic shadows, detailed background", "negative": ""},
        {"name": "Chibi", "positive": "chibi, cute, simple background", "negative": ""},
    ],
}

_lock = threading.Lock()


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(updates: dict) -> dict:
    with _lock:
        cfg = load_config()
        cfg.update({k: v for k, v in updates.items() if k in DEFAULTS})
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        return cfg


def app_version() -> str:
    try:
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))["version"]
    except Exception:
        return "0.0.0"
