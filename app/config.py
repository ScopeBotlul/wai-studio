"""Pfade, Standard-Einstellungen und persistente Konfiguration."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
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
MARKS_FILE = ROOT / "data" / "merkliste.json"  # gemerkte LoRAs, gemeinsam für PC und Handy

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
    "rule34_user_id": "",    # alt (1.5.83) – jetzt in booru_auth["rule34"]
    "rule34_api_key": "",
    "booru_auth": {},        # Booru-Browser: Zugänge je Seite {site: {user, key | hash}} – nie an die Oberfläche
    "show_nsfw": False,
    "show_console": False,
    "theme": None,           # Farbschema (Einstellungen), wird von web/theme.js verwaltet   # Konsole zur Fehlersuche (Einstellungen)
    "close_to_tray": None,   # Schließen legt das Fenster neben die Uhr (tray.py). None = beim ersten Schließen fragen
    "blur_nsfw": True,
    "include_noobai": False,
    "checkpoint": "",
    "last_model": "",  # für die Anzeige oben, was zuletzt lief: "" = das Bild-Modell, sonst "llm:<Paket>", "video:<Modell>" oder "foto"
    "extra_checkpoint_dirs": [],
    "extra_lora_dirs": [],
    "fav_creators": [],  # Lieblings-Ersteller auf Civitai
    "low_vram": False,
    "mac_save": None,  # Mac-Sparmodus: None = automatisch (bis 16 GB Arbeitsspeicher), True/False = an/aus
    "chat": {},        # Charakter-Chat: {"when": "frei" | "immer"}, wann Figuren sich von selbst melden
    "notify": {},      # Benachrichtigungen – Vorgaben und Prüfung in notify.py
    "mobile": {},      # Handy-Zugang (mobile.py): Passwort-Hash und angemeldete Geräte – nie an die Oberfläche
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

_lock = threading.RLock()


def write_text_atomic(path: Path, text: str):
    """Erst in eine Temp-Datei schreiben, dann ersetzen – ein Absturz hinterlässt nie eine halbe Datei."""
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for _ in range(20):  # Windows: liest gerade jemand die Datei, schlägt das Ersetzen kurz fehl
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    try:
        path.write_text(text, encoding="utf-8")
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path, data, **kw):
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, **kw))


def read_json(path: Path, default=None, backup: bool = True):
    """JSON lesen. Ist die Datei kaputt, wird sie als …<Zeit>.bak beiseitegelegt (statt beim nächsten Speichern
    mit Standardwerten überschrieben zu werden)."""
    for i in range(5):
        try:
            text = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return default
        except OSError:
            if i == 4:
                return default
            time.sleep(0.02)
    try:
        return json.loads(text)
    except ValueError:
        if backup:
            bak = path.with_name(f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
            try:
                os.replace(path, bak)
                print(f"Kaputte Datei gesichert: {bak.name}")
            except OSError:
                pass
        return default


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    data = read_json(CONFIG_FILE, {})
    if isinstance(data, dict):
        cfg.update(data)
    return cfg


def save_config(updates: dict) -> dict:
    with _lock:
        cfg = load_config()
        cfg.update({k: v for k, v in updates.items() if k in DEFAULTS})
        write_json(CONFIG_FILE, cfg, indent=2)
        return cfg


def update(fn) -> dict:
    """Lesen, ändern, speichern unter einer Sperre: fn(cfg) ändert cfg direkt (keine verlorenen Änderungen)."""
    with _lock:
        cfg = load_config()
        fn(cfg)
        write_json(CONFIG_FILE, cfg, indent=2)
        return cfg


def remember_model(key: str):
    """Welches Modell zuletzt benutzt wurde (siehe last_model)."""
    if load_config().get("last_model") != key:
        save_config({"last_model": key})


def app_version() -> str:
    try:
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))["version"]
    except Exception:
        return "0.0.0"
