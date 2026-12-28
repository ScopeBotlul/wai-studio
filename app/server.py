"""FastAPI-Server: verbindet Web-Oberfläche, Engine, Civitai und Update-Center."""
from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from urllib.parse import quote

from . import (characters, civitai, downloads, gallery, lora_info, lora_scan, models, selfupdate, tags, trainer,
               translate, updates)
from . import pyswitch
from . import marks, mobile, notify
from . import video as video_mod
from . import config as config_mod
from .config import (CHECKPOINT_DIR, COMIC_DIR, LORA_DIR, OUTPUT_DIR, PANEL_DIR, UNSAVED_DIR, WEB_DIR, app_version,
                     load_config, read_json, save_config, write_json)
from .engine import CONTROLNETS, ENGINE, IP_ADAPTERS, SAMPLERS, decode_image, is_chat, read_png_info, to_data_url
from .chat import api as chat_api, chats, packages as chat_packages

app = FastAPI(title="WAI Studio")
app.include_router(chat_api.pc)
app.include_router(chat_api.shared)
chats.start()


# ------------------------------------------------------------------ Schutz vor fremden Webseiten
def _bind_host() -> str:
    """Adresse, an die der Server gebunden ist (run.py --host; WAI_BIND_HOST hat Vorrang)."""
    h = os.environ.get("WAI_BIND_HOST", "")
    for i, a in enumerate(sys.argv):
        if not h and a == "--host" and i + 1 < len(sys.argv):
            h = sys.argv[i + 1]
        elif not h and a.startswith("--host="):
            h = a.split("=", 1)[1]
    return (h or "127.0.0.1").strip("[]").lower()


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class _SameOrigin:
    """Ändernde Anfragen (POST/DELETE …) nur von der eigenen Seite: kommt ein Origin-Header mit, muss er zum
    Host passen. Sonst könnte jede geöffnete Webseite die lokale API ansprechen."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            hdr = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]
                   if k in (b"origin", b"host")}
            origin = hdr.get("origin")
            if origin is not None and origin.split("://", 1)[-1].rstrip("/").lower() != hdr.get("host", "").lower():
                await JSONResponse({"detail": "Anfrage von fremder Seite abgelehnt."}, status_code=403)(
                    scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(_SameOrigin)


class _LoraChanges:
    """Aktionen, die LoRAs ändern können (löschen, Import, Download, Einstellungen, Training …) → fertige LoRA-Liste
    verwerfen. Wie im Browser (api() → LORAS.clear)."""
    _RX = re.compile(r"^/api/(loras|download|downloads|import|config|train|updates|civitai/download)")

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS") and self._RX.match(scope["path"]):
            lora_info.touch()
            try:
                await self.app(scope, receive, send)
            finally:
                lora_info.touch()  # auch nach Ende der Aktion (z. B. Löschen fertig)
            return
        await self.app(scope, receive, send)


app.add_middleware(_LoraChanges)
if _bind_host() in _LOOPBACK:  # DNS-Rebinding: nur Aufrufe über 127.0.0.1/localhost (bei --host 0.0.0.0 o. ä. aus)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "::1", "[::1]"])


# ------------------------------------------------------------------ Fehler als lesbare Meldung

def _open_detached(cmd: list):
    """Externes Programm starten, das WAI-Neustarts überlebt (nicht im Job-Objekt des Servers)."""
    import subprocess
    for flags in (0x08000000 | 0x01000000, 0x08000000):  # CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB
        try:
            subprocess.Popen(cmd, creationflags=flags, close_fds=True)
            return
        except OSError:
            continue
    raise RuntimeError("Programm konnte nicht gestartet werden.")

@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    parts = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path"))
        parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
    return JSONResponse({"detail": "Ungültige Anfrage – " + ("; ".join(parts) or "Daten fehlen")}, status_code=422)


@app.exception_handler(Exception)
async def _any_error(request: Request, exc: Exception):
    return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=500)


def _clean_unsaved(days: float = 3):
    """Nicht gespeicherte Bilder nach ein paar Tagen wegräumen."""
    import shutil
    import time
    limit = time.time() - days * 86400
    if not UNSAVED_DIR.exists():
        return
    for p in [*UNSAVED_DIR.rglob("*.png"), *(UNSAVED_DIR / "videos").rglob("*.*")]:  # Bilder und Videos
        try:
            if p.is_file() and p.stat().st_mtime < limit:
                p.unlink()
        except OSError:
            pass
    for d in sorted((d for d in UNSAVED_DIR.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
        if not any(d.iterdir()):
            shutil.rmtree(d, ignore_errors=True)


_clean_unsaved()

IMPORT_TMP = LORA_DIR.parent / ".import"
for _p in IMPORT_TMP.glob("*.part"):  # Reste abgebrochener Drag-&-Drop-Importe (beim Start läuft keiner)
    try:
        _p.unlink()
    except OSError:
        pass


def _err(e: Exception, code=400):
    raise HTTPException(code, str(e))


def _busy(skip_selfupdate: bool = False) -> str | None:
    """Was gerade läuft und durch Neustart/Umbau abgebrochen würde (None = nichts)."""
    with ENGINE._lock:
        jobs = [j for j in ENGINE.jobs.values()
                if j.get("status") == "läuft" or (j.get("status") == "wartet" and not j.get("cancel") and not is_chat(j))]
    if jobs and all(is_chat(j) for j in jobs):
        return "Der Chat schreibt gerade."
    if jobs:
        modes = {(j.get("params") or {}).get("mode") for j in jobs}
        return ("Ein LoRA-Training läuft noch." if "train" in modes else
                "Ein Video wird noch erzeugt." if "video" in modes else "Es werden noch Bilder erzeugt.")
    if updates.pip_state().get("running") or video_mod._fix.get("running"):
        return "Eine Paket-Installation läuft noch."
    if not skip_selfupdate and selfupdate.state().get("running"):
        return "Das Programm-Update läuft noch."
    if downloads.active() or chat_packages.active() or any(d.get("status") in ("startet", "lädt") for d in list(video_mod._dl.values())):
        return "Es laufen noch Downloads."
    return None


def _refuse_if_busy(skip_selfupdate: bool = False):
    msg = _busy(skip_selfupdate)
    if msg:
        raise HTTPException(409, f"{msg} Bitte warten oder abbrechen.")


def _inside(base: Path, rel: str) -> Path:
    p = (base / rel).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        raise HTTPException(400, "Ungültiger Pfad")
    return p


# ------------------------------------------------------------------ Status & Optionen
@app.get("/api/status")
def status():
    cfg = load_config()
    return {"engine": ENGINE.info(), "version": app_version(),
            "civitai": {"logged_in": bool(cfg.get("civitai_api_key")), "username": cfg.get("civitai_username"),
                        "base_url": cfg.get("civitai_base_url")}}


@app.get("/api/system/memory")
def system_memory():
    """Für den Klick auf die RAM-Anzeige: Speicher, größte Verbraucher und Programme auf der Grafikkarte."""
    from . import sysinfo
    return {"ram": sysinfo.memory(), "processes": sysinfo.top_processes(),
            "gpu": [{"name": n, "gb": round(g, 1)} for n, g in video_mod._gpu_others()]}


@app.get("/api/options")
def options():
    cfg = load_config()
    return {"samplers": SAMPLERS,
            "ip_adapters": {k: v[0] for k, v in IP_ADAPTERS.items()},
            "controlnets": {k: v[0] for k, v in CONTROLNETS.items()},
            "styles": cfg.get("styles", []),
            "default_positive": cfg.get("default_positive"), "default_negative": cfg.get("default_negative")}


@app.get("/api/config")
def get_config():
    cfg = load_config()
    key = cfg.pop("civitai_api_key", "")
    cfg["has_api_key"] = bool(key)
    cfg.pop("rule34_api_key", None)
    cfg["booru_users"] = {k: v.get("user", "") for k, v in _booru_auth(load_config()).items()}
    cfg.pop("booru_auth", None)
    cfg.pop("mobile", None)
    cfg["platform"] = "mac" if sys.platform == "darwin" else "win" if sys.platform == "win32" else "linux"
    cfg["tray"] = os.environ.get("WAI_TRAY") == "1"  # das Fenster kann sich neben die Uhr legen
    return cfg


# Was die Einstellungen frei ändern dürfen. Civitai-Login, Update-Quelle, Ordner, Favoriten, Checkpoint haben
# eigene Endpunkte (mit Prüfung).
_CONFIG_KEYS = {"show_nsfw", "blur_nsfw", "include_noobai", "low_vram", "mac_save", "default_positive", "default_negative",
                "vae", "vae_fp16_fix", "show_console", "theme", "styles", "close_to_tray"}


@app.post("/api/config")
def set_config(body: dict):
    body = {k: v for k, v in body.items() if k in _CONFIG_KEYS}  # Rest (z. B. github_repo) wird ignoriert
    if "mac_save" in body and not isinstance(body["mac_save"], bool):
        body["mac_save"] = None  # automatisch
    if "close_to_tray" in body and not isinstance(body["close_to_tray"], bool):
        body.pop("close_to_tray")
    if "show_console" in body:  # Konsole sofort ein-/ausblenden
        from . import console
        try:
            console.show(bool(body["show_console"]))
        except Exception as e:  # noqa: BLE001
            print("Konsole:", e)
    cfg = save_config(body)
    cfg.pop("civitai_api_key", None)
    cfg.pop("rule34_api_key", None)
    cfg.pop("booru_auth", None)
    cfg.pop("mobile", None)
    return cfg


@app.get("/api/notify")
def get_notify():
    return notify.settings()


@app.post("/api/notify")
def set_notify(body: dict):
    """Benachrichtigungen einstellen – nur die mitgeschickten Werte ändern sich."""
    config_mod.update(lambda cfg: cfg.update(notify=notify.clean({**notify.settings(cfg), **body})))
    return notify.settings()


@app.post("/api/notify/test")
def test_notify():
    """Probe-Meldung mit den gespeicherten Einstellungen (auch wenn WAI Studio vorne ist)."""
    s = notify.settings()
    err = notify.popup("Fertig", "So sieht die Benachrichtigung aus.") if s["popup"] else None
    if s["sound"] != "off":
        threading.Thread(target=notify.play, args=(s["sound"], s["volume"]), daemon=True).start()
    if err:
        raise HTTPException(500, f"Meldung konnte nicht angezeigt werden: {err}")
    return {"ok": True}


# ------------------------------------------------------------------ Handy-Zugang (eigener Server, siehe mobile.py)
@app.get("/api/mobile")
def get_mobile():
    return mobile.info_pc()


@app.post("/api/mobile")
def set_mobile(body: dict):
    try:
        return mobile.configure(body)
    except ValueError as e:
        _err(e)


@app.post("/api/mobile/logout_all")
def mobile_logout_all():
    mobile.logout_all()
    return mobile.info_pc()


@app.get("/api/mobile/qr/{kind}")
def mobile_qr(kind: str):
    """QR-Code mit der Adresse (kind: https | ts | lan) – nur die eigenen Adressen, ohne Passwort."""
    url = mobile.info_pc().get(f"{kind}_url") if kind in ("https", "ts", "lan") else None
    if not url:
        raise HTTPException(404, "Keine Adresse")
    return Response(mobile.qr_png(url), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/config/update-source")
def set_update_source(body: dict):
    """Quelle für Programm-Updates: GitHub-Repo „besitzer/name“ und/oder eigene version.json-URL (https)."""
    upd = {}
    if "github_repo" in body:
        repo = str(body.get("github_repo") or "").strip().strip("/")
        if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise HTTPException(400, "GitHub-Repo bitte als „besitzer/name“ angeben.")
        upd["github_repo"] = repo
    if "app_update_url" in body:
        url = str(body.get("app_update_url") or "").strip()
        if url and not url.lower().startswith("https://"):
            raise HTTPException(400, "Update-URL muss mit https:// beginnen.")
        upd["app_update_url"] = url
    cfg = save_config(upd)
    cfg.pop("civitai_api_key", None)
    return cfg


@app.get("/api/console")
def console_state():
    from . import console
    return {"visible": console.visible(), "log": str(console._LOG or "")}


@app.post("/api/console/openlog")
def console_openlog():
    """Log-Datei im Standard-Editor öffnen."""
    import os
    from . import console
    if not console._LOG or not console._LOG.exists():
        raise HTTPException(404, "Noch keine Log-Datei vorhanden.")
    if hasattr(os, "startfile"):
        _open_detached(["cmd", "/c", "start", "", str(console._LOG)])
    elif sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["open", "-t", str(console._LOG)])
    return {"ok": True}


# ------------------------------------------------------------------ Civitai
@app.post("/api/civitai/login")
def civitai_login(body: dict):
    key = (body.get("api_key") or "").strip()
    base = (body.get("base_url") or "https://civitai.red").strip().rstrip("/")
    if not key:
        raise HTTPException(400, "Bitte API-Key eingeben.")
    try:
        me = civitai.verify_key(key, base)
    except civitai.CivitaiError as e:
        _err(e, 401)
    save_config({"civitai_api_key": key, "civitai_base_url": base, "civitai_username": me["username"]})
    return me


@app.post("/api/civitai/logout")
def civitai_logout():
    save_config({"civitai_api_key": "", "civitai_username": ""})
    return {"ok": True}


@app.get("/api/civitai/loras")
def civitai_loras(query: str = "", sort: str = "Most Downloaded", period: str = "AllTime",
                  cursor: str | None = None, tag: str = "", username: str = "", video: str = "", nsfw: bool | None = None,
                  pay: str = ""):
    try:
        return civitai.search_loras(query, sort, period, cursor, tag=tag, username=username, video=video, nsfw=nsfw, pay=pay)
    except civitai.CivitaiError as e:
        _err(e, 502)


@app.get("/api/civitai/prices")
def civitai_prices(ids: str = "", fresh: bool = False):
    """Buzz-Preise der Versionen zu Modellnummern (mit Komma getrennt, höchstens 100)."""
    try:
        return civitai.prices([int(i) for i in ids.split(",") if i.isdecimal()], fresh)
    except civitai.CivitaiError as e:
        _err(e, 502)


@app.get("/api/civitai/buzz")
def civitai_buzz():
    try:
        return civitai.buzz()
    except civitai.CivitaiError as e:
        _err(e, 502)


# ---------------------------------------------------------------- LoRA-Training
def _tr(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/train/sets")
def train_sets():
    return trainer.list_sets()


@app.get("/api/train/set")
def train_set(name: str):
    s = _tr(trainer.load_set, name)
    s["suggested_steps"] = trainer.suggest_steps(len(s["images"]))
    return s


@app.post("/api/train/set")
def train_set_save(body: dict):
    return _tr(trainer.save_set, body.get("name", ""), body.get("trigger", ""), body.get("kind", "charakter"),
               body.get("settings"))


@app.delete("/api/train/set")
def train_set_delete(name: str):
    _tr(trainer.delete_set, name)
    return {"ok": True}


@app.post("/api/train/images")
def train_images(body: dict):
    return _tr(trainer.add_images, body.get("name", ""), body.get("images") or [], bool(body.get("caption", True)))


@app.post("/api/train/caption")
def train_caption(body: dict):
    if body.get("auto"):
        return _tr(trainer.recaption, body.get("name", ""), body.get("file"))
    _tr(trainer.set_caption, body.get("name", ""), body.get("file", ""), body.get("caption", ""))
    return {"ok": True}


@app.delete("/api/train/image")
def train_image_delete(name: str, file: str):
    _tr(trainer.remove_image, name, file)
    return {"ok": True}


@app.post("/api/train/start")
def train_start(body: dict):
    s = _tr(trainer.load_set, body.get("name", ""))
    if len(s["images"]) < 3:
        raise HTTPException(400, "Mindestens 3 Bilder nötig (besser 15–40).")
    params = {k: body.get(k) for k in ("steps", "rank", "lr", "resolution", "flip", "trigger", "output", "checkpoint")
              if body.get(k) not in (None, "")}
    params.update(mode="train", name=s["name"], batch=1)
    return {"job_id": ENGINE.submit(params)}


@app.get("/api/creators/favs")
def creator_favs():
    return load_config().get("fav_creators", [])


@app.post("/api/creators/favs")
def creator_fav_set(body: dict):
    """Ersteller merken / vergessen. body: {name, on}"""
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Kein Ersteller angegeben")
    def change(cfg):
        favs = [f for f in cfg.get("fav_creators", []) if f.get("name", "").lower() != name.lower()]
        if body.get("on", True):
            favs.append({"name": name, "added": datetime.now().strftime("%Y-%m-%d"),
                         "avatar": body.get("avatar") or ""})
        favs.sort(key=lambda f: f["name"].lower())
        cfg["fav_creators"] = favs
    return config_mod.update(change)["fav_creators"]


@app.get("/api/marks")
def marks_list():
    """Merkliste im LoRA-Browser, zuletzt Gemerktes zuerst."""
    return marks.load()


@app.get("/api/marks/ids")
def marks_ids():
    return sorted(marks.ids())


@app.post("/api/marks")
def marks_set(body: dict):
    """Merken: {on: true, model, video}, entfernen: {on: false, id}"""
    try:
        if body.get("on") is True:
            marks.add(body.get("model"), body.get("video") is True)
        else:
            marks.remove(body.get("id"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/marks/import")
def marks_import(body: dict):
    marks.merge(body.get("items"))
    return {"ok": True}


@app.get("/api/civitai/installed_ids")
def civitai_installed_ids():
    """Installierte Civitai-Versionen (für die Merkliste im LoRA-Browser)."""
    return {"image": sorted(civitai.installed_version_ids()), "video": sorted(video_mod.installed_version_ids())}


@app.get("/api/civitai/model/{model_id}")
def civitai_model(model_id: int, video: str = "", nsfw: bool | None = None):
    cfg = load_config()
    show_nsfw = bool(cfg.get("show_nsfw")) if nsfw is None else nsfw
    try:
        m = civitai.get_model(model_id)
    except civitai.CivitaiError as e:
        _err(e, 502)
    if video:
        n = civitai.normalize_model(m, civitai.video_bases("" if video == "all" else video),
                                    video_mod.installed_version_ids(), show_nsfw)
    else:
        n = civitai.normalize_model(m, civitai.compatible_bases(cfg.get("include_noobai")),
                                    civitai.installed_version_ids(), show_nsfw)
    if not n:
        raise HTTPException(404, "Keine WAI-kompatible Version vorhanden.")
    return n


# ------------------------------------------------------------------ Downloads
@app.post("/api/download")
def download(body: dict):
    if body.get("kind") not in ("lora", "checkpoint", "video_lora"):
        raise HTTPException(400, "kind muss lora, checkpoint oder video_lora sein")
    if not body.get("url") or not body.get("filename"):
        raise HTTPException(400, "url und filename benötigt")
    dl_id = downloads.start(body["url"], body["filename"], body["kind"], body.get("meta"))
    return {"id": dl_id, "file": (downloads.get(dl_id) or {}).get("name")}


@app.get("/api/downloads")
def list_downloads():
    return downloads.list_downloads()


@app.post("/api/downloads/{dl_id}/cancel")
def cancel_download(dl_id: str):
    downloads.cancel(dl_id)
    return {"ok": True}


@app.post("/api/downloads/clear")
def clear_downloads():
    downloads.clear_finished()
    return {"ok": True}


# ------------------------------------------------------------------ Lokale Modelle
_loras_lock = threading.Lock()
_loras_cache: dict = {}   # all → {"key", "etag", "body", "data", "t"}
_LORAS_TTL = 120          # s – fängt Änderungen ab, die keinen Zähler hochsetzen (z. B. Dateien in Unterordnern)


def _loras_key() -> tuple:
    sig: list = [lora_info.GEN]
    for d in models.lora_dirs():  # Dateien hinzugefügt/entfernt/umbenannt → Änderungszeit des Ordners
        try:
            sig.append(d.stat().st_mtime_ns)
        except OSError:
            sig.append(0)
    return tuple(sig)


def _loras_build(all: bool) -> dict:
    key = _loras_key()
    data = _local_loras(all)
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    etag = '"' + hashlib.sha1(body).hexdigest()[:20] + '"'
    c = _loras_cache[all] = {"key": key, "etag": etag, "body": body, "data": data, "t": time.time()}
    return c


_loras_bg: set = set()


def _loras_refresh_bg(all: bool) -> None:
    """Abgelaufene Liste im Hintergrund neu bauen – die Anfrage bekommt sofort die gemerkte (bei Tausenden LoRAs dauert der
    Neubau Sekunden). Ändert sich dabei etwas, holt die Oberfläche die neue Liste beim nächsten Abgleich (ETag)."""
    if all in _loras_bg:
        return
    _loras_bg.add(all)

    def run():
        try:
            with _loras_lock:
                _loras_build(all)
        except Exception:
            pass
        finally:
            _loras_bg.discard(all)
    threading.Thread(target=run, daemon=True).start()


def _loras_cached(all: bool) -> dict:
    c = _loras_cache.get(all)
    if c and c["key"] == _loras_key():  # nichts geändert
        if time.time() - c["t"] > _LORAS_TTL:
            _loras_refresh_bg(all)
        return c
    # nacheinander: kommt die erste Anfrage, während das Vorwärmen beim Start noch läuft, wartet sie darauf
    with _loras_lock:
        c = _loras_cache.get(all)
        if c and c["key"] == _loras_key():
            return c  # hat inzwischen ein anderer gebaut
        return _loras_build(all)


def local_loras(all: bool = False) -> list:
    return _loras_cached(all)["data"]


@app.get("/api/loras")
def local_loras_api(request: Request, all: bool = False):
    """Installierte LoRAs. Fertige Liste wird gemerkt; mit If-None-Match (ETag) kommt bei unveränderter Liste nur
    304 zurück – bei Tausenden LoRAs sonst jedes Mal mehrere MB."""
    c = _loras_cached(all)
    hdr = {"ETag": c["etag"], "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == c["etag"]:
        return Response(status_code=304, headers=hdr)
    return Response(c["body"], media_type="application/json", headers=hdr)


def _dir_index(d: Path, cache: dict) -> dict:
    """Alle Dateien eines Ordners auf einmal (Name klein → DirEntry). Unter Windows bringt scandir Größe und Datum gleich mit –
    statt für jede der Tausenden LoRAs einzeln nach Infos-, Vorschau- und Cache-Dateien zu fragen."""
    k = str(d)
    if k not in cache:
        idx: dict = {}
        try:
            with os.scandir(d) as it:
                for e in it:
                    idx[e.name.lower()] = e
        except OSError:
            pass
        cache[k] = idx
    return cache[k]


def _read_json(e) -> dict | None:
    try:
        return json.loads(Path(e.path).read_text(encoding="utf-8"))
    except Exception:
        return None


def _local_loras(all: bool):
    out = []
    metas = []
    dirs: dict = {}
    mc = _dir_index(lora_info.META_CACHE, dirs)
    for l in models.list_loras():
        if not all and l["arch"] not in ("SDXL", "unbekannt"):
            continue  # z. B. Flux/Anima/SD1.5-LoRAs passen nicht zu WAI
        p = l["path"]
        idx = _dir_index(p.parent, dirs)
        ent = idx.get(p.name.lower())
        try:
            stt = ent.stat() if ent else p.stat()
        except OSError:
            continue  # inzwischen gelöscht
        own = lora_info._is_own(p)
        cache_name = lora_info._cache_file(p, stt.st_size).name.lower()
        side = idx.get((p.stem + ".civitai.json").lower())
        cached = mc.get(cache_name)
        meta = None
        # wie lora_info.load_meta: zuerst die Datei, in die auch gespeichert wird (eigene: daneben, eingebundene: Cache)
        for e in ((side, cached) if own else (cached, side)):
            if e is not None and (meta := _read_json(e)) is not None:
                break
        metas.append((l, meta or {}, idx, stt, cache_name))
    have = {int(m.get("versionId") or 0) for _, m, *_ in metas}
    for l, meta, idx, stt, cache_name in metas:
        p = l["path"]
        prev_e = next((idx[k] for suf in models.PREVIEW_SUFFIXES if (k := (p.stem + suf).lower()) in idx), None)
        if prev_e is None:  # eingebundene Ordner: Vorschau liegt im Cache
            prev_e = mc.get(cache_name[:-len(".json")] + ".preview.jpg")
        upd = meta.get("update")
        if upd and int(upd.get("versionId") or 0) in have:
            upd = None  # neue Version ist schon installiert
        if upd:
            upd = dict(upd, file=_update_filename(upd))
        try:
            prev_t = int(prev_e.stat().st_mtime) if prev_e else None
        except OSError:
            prev_t = None
        # „hinzugefügt“: unter Windows ist st_ctime die Erstellzeit (Download/Kopie), st_mtime bleibt beim Kopieren alt
        out.append({"name": l["name"], "size_mb": round(stt.st_size / 1e6, 1), "external": l["external"],
                    "added": int(max(stt.st_ctime, stt.st_mtime)),
                    "arch": l["arch"], "folder": str(p.parent),
                    "title": meta.get("modelName") or p.stem, "version": meta.get("versionName"),
                    "trainedWords": meta.get("trainedWords", []), "modelId": meta.get("modelId"),
                    "versionId": meta.get("versionId"),
                    "baseModel": meta.get("baseModel") or l["arch"], "activation": meta.get("activation"),
                    "update": upd, "preview_generated": bool(meta.get("preview_generated")),
                    "family": models.lora_family(p, meta.get("baseModel"), f"{meta.get('modelName', '')} {meta.get('versionName', '')}"), "compat": meta.get("compat"),
                    "fav": bool(meta.get("fav")),
                    "preview": (f"/lora-preview/{quote(l['name'])}?v={prev_t}&w={_THUMB_W}" if prev_t is not None else None)})
    return out


_THUMB_W = 320  # Kartenbreite (~180–230 px) bei bis zu doppelter Bildschirmskalierung


def _lora_thumb(prev: Path, w: int) -> Path:
    """Verkleinerte Vorschau für die Karten (statt ~100 KB je Bild nur ~20 KB), einmal erzeugt und dann gespeichert."""
    from PIL import Image
    st = prev.stat()
    key = hashlib.sha1(f"{prev.resolve()}|{st.st_mtime_ns}|{st.st_size}|{w}".encode("utf-8")).hexdigest()[:20]
    dst = lora_info.META_CACHE / "thumbs" / f"{key}.jpg"
    if dst.exists():
        return dst
    with Image.open(prev) as im:
        if im.width <= w * 1.15:
            return prev  # schon klein genug
        im = im.convert("RGB")
        im.thumbnail((w, w * 3))
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(".tmp")
        im.save(tmp, "JPEG", quality=80)
        tmp.replace(dst)
    return dst


def _warm_loras():
    """Beim Start einmal die LoRA-Liste aufbauen: liest Kopfdaten und Infos von der Platte – der erste Aufruf von
    „LoRA hinzufügen“ bzw. „Installiert“ dauert sonst bei vielen LoRAs ein paar Sekunden."""
    time.sleep(1)
    try:
        local_loras(all=True)
    except Exception as e:  # noqa: BLE001
        print("LoRA-Liste vorbereiten fehlgeschlagen:", e)


threading.Thread(target=_warm_loras, daemon=True).start()


# ------------------------------------------------------------------ LoRA-Updates & Vorschau
def _update_filename(u: dict) -> str:
    """Dateiname für die neue Version – die alte Datei wird nie überschrieben."""
    name = u.get("file") or f"lora_{u.get('versionId')}.safetensors"
    if (LORA_DIR / name).exists():
        name = f"{Path(name).stem}_v{u.get('versionId')}.safetensors"
    return name


def _wai_loras():
    return [l["path"] for l in models.list_loras() if l["arch"] in ("SDXL", "unbekannt")]


@app.post("/api/loras/updates")
def lora_updates_check():
    lora_info.check_updates(_wai_loras())
    return lora_info.updates_state()


@app.get("/api/loras/updates")
def lora_updates_state(auto: bool = False):
    st = lora_info.updates_state()
    if auto and not st["running"] and __import__("time").time() - (st.get("last") or 0) > 86400:
        lora_info.check_updates(_wai_loras())  # höchstens einmal pro Tag automatisch
        st = lora_info.updates_state()
    st["updates"] = [l for l in local_loras() if l["update"]]
    return st


@app.post("/api/loras/update")
def lora_update_download(body: dict):
    p = models.find_lora(body.get("name", ""))
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    u = lora_info.load_meta(p).get("update")
    if not u or not u.get("downloadUrl"):
        raise HTTPException(400, "Kein Update bekannt")
    meta = {"modelId": lora_info.load_meta(p).get("modelId"), "modelName": u.get("modelName"),
            "versionId": u["versionId"], "versionName": u.get("versionName"), "baseModel": u.get("baseModel"),
            "modelTags": u.get("modelTags"), "trainedWords": u.get("trainedWords"), "preview": u.get("preview"),
            "creator": u.get("creator")}
    dl_id = downloads.start(u["downloadUrl"], _update_filename(u), "lora", meta)
    return {"id": dl_id, "file": (downloads.get(dl_id) or {}).get("name")}


_PREVIEW_SCENE = {
    "stil": "1girl, solo, upper body, looking at viewer, smile, outdoors, scenery",
    "ort": "scenery, no humans, wide shot",
    "pose": "1girl, solo, full body",
    "kleidung": "1girl, solo, cowboy shot, looking at viewer, simple background",
    "charakter": "solo, cowboy shot, looking at viewer, smile, simple background",
}


@app.post("/api/loras/preview")
def lora_make_preview(body: dict):
    """Erzeugt ein Testbild als Vorschau für eine LoRA ohne Bild."""
    name = body.get("name", "")
    p = models.find_lora(name)
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    # Schutz vor Hunderten gleichzeitigen Vorschau-Aufträgen (ältere Version / mehrere offene Tabs):
    # die belegen den Server und lassen den Grafikspeicher überlaufen
    if ENGINE.waiting("lora_preview") >= 3:
        raise HTTPException(429, "Es werden gerade schon Vorschaubilder erzeugt – bitte warten, bis sie fertig sind (Seite neu laden, falls sie noch alt ist).")
    meta = lora_info.analyze(p)
    a = meta.get("activation") or {}
    v = (a.get("variants") or [None])[0] or {}
    kind = a.get("kind") or "sonstiges"
    act = a.get("trigger", []) + v.get("trigger", [])
    if kind in ("charakter", "kleidung"):
        act += a.get("core", [])[:14] + v.get("tags", [])[:8]
    tagsx = ", ".join(re.sub(r"(?<!\\)([()])", r"\\\1", t) for t in act)
    cfg = load_config()
    scene = _PREVIEW_SCENE.get(kind, "1girl, solo, upper body, looking at viewer")
    prompt = ", ".join(x for x in (cfg.get("default_positive"), tagsx, scene) if x)
    return {"job_id": ENGINE.submit({
        "mode": "txt2img", "prompt": prompt, "negative": cfg.get("default_negative", ""), "sampler": "Euler a",
        "steps": int(body.get("steps", 22)), "cfg": 6, "width": 832, "height": 1216, "seed": int(body.get("seed", -1)),
        "batch": 1, "loras": [{"name": name, "weight": float(body.get("weight", 0.9))}], "lora_preview": name})}


@app.post("/api/loras/set-preview")
def lora_set_preview(body: dict):
    """Ein Beispielbild (Civitai-URL) als Vorschau einer installierten LoRA übernehmen."""
    import io
    import requests
    from PIL import Image
    from .downloads import _still
    p = models.find_lora(body.get("name", ""))
    if not p:
        raise HTTPException(404, "LoRA ist nicht installiert")
    url = str(body.get("url") or "")
    if not re.match(r"^https://[^/]*civitai\.[a-z]+/", url) and not re.match(r"^https://image\.civitai\.com/", url):
        raise HTTPException(400, "Nur Civitai-Bilder")
    try:
        r = requests.get(_still(url), timeout=30, headers={"User-Agent": "WAI-Studio/1.0"})
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as e:
        raise HTTPException(502, f"Bild konnte nicht geladen werden: {str(e).splitlines()[0][:150]}")
    im.thumbnail((640, 860))
    if not lora_info._is_own(p) and models.lora_preview(p):
        raise HTTPException(400, "Eingebundene LoRA hat schon eine eigene Vorschaudatei (Ordner wird nicht verändert)")
    dst = lora_info.preview_path(p)  # eigene LoRAs: name.preview.jpg – hat Vorrang vor allen anderen Vorschaudateien
    im.save(dst, quality=90)
    meta = lora_info.load_meta(p)
    if meta.get("preview_generated"):
        meta["preview_generated"] = False
        lora_info.save_meta(p, meta)
    return {"preview": f"/lora-preview/{quote(body['name'])}?v={int(dst.stat().st_mtime)}"}


@app.get("/lora-preview/{name:path}")
def lora_preview(name: str, v: str | None = None, w: int = 0):
    p = models.find_lora(name)
    if not p:
        raise HTTPException(404)
    prev = models.lora_preview(p) or lora_info.preview_path(p)
    if not prev.exists():
        raise HTTPException(404)
    if w:
        try:
            prev = _lora_thumb(prev, max(96, min(w, 1024)))
        except Exception as e:  # noqa: BLE001 – kaputtes Bild o. Ä.: dann eben das Original
            print("LoRA-Vorschau verkleinern fehlgeschlagen:", name, e)
    # Mit Versionsangabe (Änderungszeit) ändert sich die Adresse bei jeder neuen Vorschau → darf der Browser behalten
    return FileResponse(prev, headers={"Cache-Control": "public, max-age=31536000, immutable"} if v else None)


@app.get("/api/loras/activation")
def lora_activation(name: str, refresh: bool = False):
    """Aktivierungs-Prompt ermitteln (Civitai-Hash, Trainingsdaten, Beispielbilder)."""
    p = models.find_lora(name)
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    meta = lora_info.analyze(p, refresh=refresh)
    meta = lora_info.ensure_hints(p, meta)
    return {"name": name, "title": meta.get("modelName") or p.stem, "modelId": meta.get("modelId"),
            "trainedWords": meta.get("trainedWords", []), "activation": meta["activation"],
            "hints": meta.get("hints") or {}}


@app.get("/api/tags/characters")
def tag_characters():
    return lora_info.character_tags()


@app.post("/api/tags/categories")
def tag_categories(body: dict):
    names = [str(t) for t in (body.get("tags") or []) if str(t).strip()]
    return tags.categories(names)


@app.get("/api/booru/search")
def booru_search(site: str, q: str = "", page: int = 1, sfw: bool = False, fav: bool = False):
    """Booru-Browser: Bilder auf Danbooru & Co. suchen (sexualisierte Minderjährige werden ausgefiltert)."""
    from . import booru
    try:
        return booru.search(site, q, page, sfw, _booru_auth(load_config()), fav)
    except ValueError as e:
        _err(e)


@app.get("/api/booru/suggest")
def booru_suggest(site: str, q: str = ""):
    """Tag-Vorschläge beim Tippen im Booru-Browser (von der gewählten Seite)."""
    from . import booru
    return booru.suggest(site, q)


@app.post("/api/booru/detail")
def booru_detail(body: dict):
    from . import booru
    try:
        return booru.detail(str(body.get("site") or ""), str(body.get("id") or ""), body.get("tags") or [],
                            str(body.get("rating") or ""), str(body.get("sample") or ""))
    except ValueError as e:
        _err(e)


@app.get("/api/booru/fav")
def booru_fav_state(site: str, id: str):
    """Booru-Browser: ist der Beitrag in den Favoriten des eigenen Kontos?"""
    from . import booru
    try:
        return booru.fav_state(site, id, _booru_auth(load_config()))
    except ValueError as e:
        _err(e)


@app.post("/api/booru/fav")
def booru_fav_set(body: dict):
    """Booru-Browser: Beitrag im eigenen Konto der Seite favorisieren bzw. entfernen."""
    from . import booru
    try:
        return booru.set_fav(str(body.get("site") or ""), str(body.get("id") or ""), bool(body.get("on")),
                             _booru_auth(load_config()))
    except ValueError as e:
        _err(e)


@app.get("/api/booru/img")
def booru_img(u: str):
    from . import booru
    try:
        data, ctype = booru.image(u)
    except ValueError as e:
        _err(e, 404)
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "public, max-age=86400"})


def _booru_auth(cfg: dict) -> dict:
    """Gespeicherte Booru-Zugänge; der Rule34-Schlüssel aus 1.5.83 (eigene Felder) zählt mit."""
    a = {k: v for k, v in (cfg.get("booru_auth") or {}).items() if isinstance(v, dict)}
    if "rule34" not in a and cfg.get("rule34_user_id") and cfg.get("rule34_api_key"):
        a["rule34"] = {"user": cfg["rule34_user_id"], "key": cfg["rule34_api_key"]}
    return a


@app.get("/api/booru/auth")
def booru_auth_get():
    """Welche Seiten einen Zugang haben (nur Benutzername, nie Schlüssel/Passwort)."""
    return {k: {"user": v.get("user", "")} for k, v in _booru_auth(load_config()).items()}


@app.post("/api/booru/auth")
def booru_auth_set(body: dict):
    """Zugang prüfen und speichern; remove=true entfernt ihn."""
    from . import booru
    from .config import update as update_config
    site = str(body.get("site") or "")
    if site not in booru.AUTH_SITES:
        _err(ValueError("Diese Seite braucht keinen Zugang."))
    stored = None
    if not body.get("remove"):
        try:
            stored = booru.make_auth(site, str(body.get("user") or ""), str(body.get("key") or ""), str(body.get("password") or ""))
        except ValueError as e:
            _err(e)

    def change(cfg):
        a = _booru_auth(cfg)
        if stored:
            a[site] = stored
        else:
            a.pop(site, None)
        cfg["booru_auth"] = a
        if site == "rule34":  # alte Einzelfelder nicht mehr nötig
            cfg["rule34_user_id"] = cfg["rule34_api_key"] = ""
    update_config(change)
    return booru_auth_get()


@app.post("/api/tags/import")
def tag_import(body: dict):
    """Tags von Danbooru & Co. (Link/Nummer) oder aus einer kopierten Liste – noch ohne Übernahme."""
    from . import booru
    try:
        return booru.load(str(body.get("source") or ""))
    except ValueError as e:
        _err(e)


@app.get("/api/tags/search")
def tag_search(q: str = "", limit: int = 14, loras: str = ""):
    return tags.search(q, min(40, max(1, limit)), loras.split("|"))


# ------------------------------------------------------------------ Deutsch -> Tags
@app.post("/api/translate")
def translate_text(body: dict):
    text = (body.get("text") or "").strip()
    if not text:
        return {"items": [], "tags": [], "german": {}}
    translate.ensure_dict()
    try:
        return translate.translate_prompt(text[:2000])
    except Exception as e:
        _err(e, 500)


@app.post("/api/translate/text")
def translate_free(body: dict):
    """Übersetzer Deutsch ↔ Englisch (freier Text)."""
    text = str(body.get("text") or "")[:5000]
    direction = "en-de" if body.get("dir") == "en-de" else "de-en"
    if not text.strip():
        return {"text": ""}
    try:
        return {"text": translate.translate_text(text, direction)}
    except Exception as e:
        _err(e, 500)


@app.get("/api/translate/status")
def translate_status():
    return translate.status()


@app.post("/api/translate/german")
def translate_german(body: dict):
    """Deutsche Bedeutung zu Tags (für die Anzeige unter den Prompt-Feldern)."""
    tags = [str(t) for t in (body.get("tags") or [])[:400]]
    try:
        return translate.german_many(tags, mt=bool(body.get("mt")))
    except Exception as e:  # z. B. Übersetzungsmodell nicht ladbar → wenigstens das Wörterbuch
        print("Deutsche Anzeige:", e)
        return translate.german_many(tags, mt=False)


# ------------------------------------------------------------------ Charakter-Bibliothek
@app.get("/api/characters")
def chars_list():
    return characters.list_all()


@app.get("/api/characters/{cid}")
def chars_get(cid: str):
    try:
        return characters.get(cid)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Charakter nicht gefunden")


@app.post("/api/characters")
def chars_save(body: dict):
    try:
        return characters.save(body)
    except Exception as e:
        _err(e)


@app.delete("/api/characters/{cid}")
def chars_delete(cid: str):
    try:
        characters.delete(cid)
    except ValueError as e:
        _err(e)
    return {"ok": True}


@app.get("/char-thumb/{cid}")
def chars_thumb(cid: str):
    try:
        p = characters.thumb_path(cid)
    except ValueError:
        raise HTTPException(404)
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/loras/scan")
def lora_scan_status():
    return lora_scan.status()


@app.post("/api/loras/scan")
def lora_scan_start(body: dict | None = None):
    if (body or {}).get("cancel"):
        lora_scan.cancel()
        return lora_scan.status()
    return lora_scan.start()


@app.post("/api/loras/scan/add")
def lora_scan_add(body: dict):
    try:
        return lora_scan.add(body.get("folders") or [], body.get("mode", "link"), body.get("kind", "lora"))
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/loras/compat")
def lora_compat_set(body: dict):
    """Manuelle Markierung: beide / wai / noobai (leer = automatisch)."""
    p = models.find_lora(body.get("name", ""))
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    c = body.get("compat") or None
    if c not in (None, "beide", "wai", "noobai"):
        raise HTTPException(400, "Ungültige Markierung")
    meta = lora_info.load_meta(p)
    if c:
        meta["compat"] = c
    else:
        meta.pop("compat", None)
    lora_info.save_meta(p, meta)
    return {"ok": True, "compat": c}


@app.post("/api/loras/fav")
def lora_fav_set(body: dict):
    """LoRA als Favorit markieren (steht in den LoRA-Metadaten, bleibt also auch nach Neuinstallation von WAI erhalten)."""
    p = models.find_lora(body.get("name", ""))
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    on = bool(body.get("on"))
    meta = lora_info.load_meta(p)
    if on:
        meta["fav"] = True
    else:
        meta.pop("fav", None)
    lora_info.save_meta(p, meta)
    return {"ok": True, "fav": on}


@app.post("/api/loras/activation")
def lora_activation_set(body: dict):
    p = models.find_lora(body.get("name", ""))
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    meta = lora_info.set_activation(p, body.get("trigger") or [], body.get("core") or [])
    return {"activation": meta["activation"]}


@app.post("/api/loras/analyze_all")
def lora_analyze_all():
    paths = [l["path"] for l in models.list_loras() if l["arch"] in ("SDXL", "unbekannt")]
    lora_info.analyze_all(paths)
    return lora_info.bulk_state()


@app.get("/api/loras/analyze_all")
def lora_analyze_state():
    return lora_info.bulk_state()


@app.delete("/api/loras/{name:path}")
def delete_lora(name: str):
    p = models.find_lora(name)
    if not p:
        raise HTTPException(404, "LoRA nicht gefunden")
    if LORA_DIR.resolve() not in p.resolve().parents:
        raise HTTPException(400, "LoRAs aus eingebundenen Ordnern werden hier nicht gelöscht.")
    for f in (p, p.with_suffix(".civitai.json"), p.with_suffix(".preview.jpg")):
        f.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/checkpoints")
def checkpoints():
    cur = models.chosen_checkpoint(load_config())
    out = []
    for c in models.list_checkpoints():
        info = models.checkpoint_info(Path(c["path"])) if c["arch"] == "SDXL" else {"family": "andere", "vpred": False}
        out.append({"name": c["name"], "size_gb": round(c["size"] / 1e9, 2), "active": c["name"] == cur,
                    "external": c["external"], "arch": c["arch"], "path": c["path"],
                    "family": info["family"], "vpred": info["vpred"]})
    return out


@app.get("/api/vaes")
def vaes():
    """VAE-Dateien (models/vae + vae-Ordner neben eingebundenen Checkpoints) und die aktuelle Wahl."""
    from .config import VAE_DIR
    cfg = load_config()
    cur = cfg.get("vae") or ("fp16fix" if cfg.get("vae_fp16_fix") else "builtin")
    return {"items": models.list_vaes(), "current": cur, "dir": str(VAE_DIR),
            "active": getattr(ENGINE, "vae_label", None) if getattr(ENGINE, "pipe", None) is not None else None}


@app.post("/api/checkpoints/select")
def select_checkpoint(body: dict):
    name = body.get("name")
    if not name or not models.find_checkpoint(name):
        raise HTTPException(404, "Checkpoint nicht gefunden")
    save_config({"checkpoint": name, "last_model": ""})
    return {"ok": True}


@app.delete("/api/checkpoints/{name:path}")
def delete_checkpoint(name: str):
    if ENGINE.ckpt_name == name:
        raise HTTPException(400, "Checkpoint ist gerade geladen – erst 'Modell entladen'.")
    p = models.find_checkpoint(name)
    if not p or CHECKPOINT_DIR.resolve() not in p.resolve().parents:
        raise HTTPException(400, "Nur Checkpoints im Programmordner können gelöscht werden.")
    p.unlink(missing_ok=True)
    return {"ok": True}


# ------------------------------------------------------------------ Eingebundene Modell-Ordner
_LAYOUTS = [  # (Checkpoints, LoRAs) relativ zum models-Ordner
    ("checkpoints", "loras"),            # ComfyUI
    ("Stable-diffusion", "Lora"),        # A1111 / Forge / reForge
]


def _detect_from(root: Path) -> list[dict]:
    """Erkennt ComfyUI-/A1111-/Forge-Installationen in bzw. unter root."""
    found, cands = [], []
    for pat in ("", "*", "*/*", "*/*/*", "*/*/*/*"):
        base = root.glob(pat + "/models" if pat else "models")
        cands.extend(base)
    if root.name.lower() == "models":
        cands.append(root)
    seen = set()
    from .config import MODELS_DIR
    for m in cands:
        if any(part.startswith(".") for part in m.parts) or m.resolve() == MODELS_DIR.resolve():
            continue  # versteckte Ordner und eigenes Programm überspringen
        for ck, lo in _LAYOUTS:
            c, l = m / ck, m / lo
            has = lambda d: d.is_dir() and next(d.rglob("*.safetensors"), None) is not None
            if has(c) or has(l):
                key = str(m.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                found.append({"models": str(m), "checkpoints": str(c) if c.is_dir() else None,
                              "loras": str(l) if l.is_dir() else None})
    return found


@app.get("/api/folders")
def folders():
    cfg = load_config()
    return {"checkpoints": cfg.get("extra_checkpoint_dirs", []), "loras": cfg.get("extra_lora_dirs", []),
            "own": {"checkpoints": str(CHECKPOINT_DIR), "loras": str(LORA_DIR)}}


@app.post("/api/folders/add")
def folders_add(body: dict):
    path = Path((body.get("path") or "").strip().strip('"'))
    kind = body.get("kind", "auto")
    if not path.is_dir():
        raise HTTPException(400, f"Ordner nicht gefunden: {path}")
    new_ck, new_lo = [], []
    if kind == "auto":
        hits = _detect_from(path)  # dauert evtl. – vor dem Sperren der Einstellungen
        if not hits:
            raise HTTPException(400, "Keine ComfyUI-/Forge-/A1111-Struktur erkannt. Wähle 'Checkpoints' oder 'LoRAs' als Typ.")
        new_ck = [h["checkpoints"] for h in hits if h["checkpoints"]]
        new_lo = [h["loras"] for h in hits if h["loras"]]
    elif kind == "checkpoints":
        new_ck = [str(path)]
    elif kind == "loras":
        new_lo = [str(path)]
    added = []

    def change(cfg):
        for key, new in (("extra_checkpoint_dirs", new_ck), ("extra_lora_dirs", new_lo)):
            cur = list(cfg.get(key, []))
            for d in new:
                if d not in cur:
                    cur.append(d); added.append(d)
            cfg[key] = cur
    config_mod.update(change)
    return {"added": added}


@app.post("/api/folders/remove")
def folders_remove(body: dict):
    p = body.get("path")

    def change(cfg):
        for key in ("extra_checkpoint_dirs", "extra_lora_dirs"):
            cfg[key] = [x for x in cfg.get(key, []) if x != p]
    config_mod.update(change)
    return {"ok": True}


@app.post("/api/folders/detect")
def folders_detect():
    """Sucht auf allen Laufwerken nach gängigen Installationen (begrenzte Tiefe)."""
    import string
    hits = []
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:/")
        if root.exists():
            try:
                hits.extend(_detect_from(root))
            except OSError:
                pass
    hits.extend(_detect_from(Path.home()))
    uniq = {h["models"].lower(): h for h in hits}
    return list(uniq.values())


# ------------------------------------------------------------------ Generierung
@app.post("/api/generate")
def generate(body: dict):
    body = {k: v for k, v in body.items() if not k.startswith("_") and (k != "store" or v == "comic")}  # interne Angaben setzt nur das Programm
    if body.get("mode") == "chat":
        raise HTTPException(400, "Unbekannter Modus")
    return {"job_id": ENGINE.submit(body)}


@app.get("/api/jobs")
def jobs_list(active: bool = False):
    """Aufträge (active=1: nur wartende und laufende) – z. B. für Warnungen vor Neustart/Update."""
    with ENGINE._lock:
        jobs = [j for j in ENGINE.jobs.values() if not is_chat(j)]
    out = []
    for j in jobs:
        if active and j.get("status") not in ("wartet", "läuft"):
            continue
        pp = j.get("params") or {}
        out.append({"id": j.get("id"), "status": j.get("status"), "mode": pp.get("mode", "txt2img"),
                    "name": pp.get("name"), "created": j.get("created")})
    return out


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = None if ENGINE.chat_job(job_id) else ENGINE.get_job(job_id)
    if not j:
        raise HTTPException(404, "Job unbekannt")
    return j


def _unsaved_path(url: str) -> Path:
    rel = url.split("/outputs/", 1)[-1].split("?")[0]
    p = (OUTPUT_DIR / rel).resolve()
    if UNSAVED_DIR.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404, "Bild nicht (mehr) vorhanden")
    return p


@app.post("/api/images/keep")
def keep_image(body: dict):
    """„💾 Speichern“: Bild aus dem Zwischenordner in die Galerie (to=gallery) oder zum Comic (to=comic)."""
    import shutil
    url = body.get("url", "")
    to = body.get("to", "gallery")
    if "/_unsaved/" not in url:
        return {"url": url, "saved": True}  # liegt schon in der Galerie
    src = _unsaved_path(url)
    base = PANEL_DIR if to == "comic" else OUTPUT_DIR
    dst_dir = base / src.parent.name
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    n = 1
    while dst.exists():
        dst = dst_dir / f"{src.stem}_{n}{src.suffix}"
        n += 1
    (shutil.copy2 if to == "comic" else shutil.move)(src, dst)
    thumb = src.with_suffix(".jpg")  # Vorschaubild eines hochskalierten Videos mitnehmen
    if src.suffix.lower() == ".mp4" and thumb.exists() and to != "comic":
        shutil.move(thumb, dst.with_suffix(".jpg"))
    gallery.invalidate()
    return {"url": "/outputs/" + dst.relative_to(OUTPUT_DIR).as_posix(), "saved": to != "comic"}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    if ENGINE.chat_job(job_id):
        raise HTTPException(404, "Job unbekannt")
    ENGINE.cancel(job_id)
    return {"ok": True}


@app.post("/api/jobs/cancel_all")
def cancel_all():
    ENGINE.cancel_all()
    return {"ok": True}


@app.post("/api/model/load")
def model_load(body: dict | None = None):
    """Modell schon jetzt in den Grafikspeicher laden (über die Warteschlange – nie parallel zu einem Auftrag): das aktive Bild-Modell,
    mit {"last": true} das zuletzt benutzte Sprach- oder Video-Modell."""
    p = {"mode": "load", "batch": 1}
    if body and body.get("last"):
        from .chat import packages
        key = str(load_config().get("last_model") or "")
        kind, _, mid = key.partition(":")
        if not (kind == "llm" and mid in packages.PACKAGES and packages.installed("runtime") and packages.installed(mid) or kind == "video" and mid in video_mod.MODELS and video_mod.installed(mid)):
            raise HTTPException(400, "Dieses Modell ist nicht (mehr) installiert.")
        p["other"] = key
    return {"job_id": ENGINE.submit(p)}


@app.post("/api/model/unload")
def model_unload():
    """Nur das Bild-Modell entladen (Grafikspeicher frei) – wartet, bis laufende Aufträge fertig sind."""
    ENGINE.unload()
    return {"ok": True}


@app.post("/api/unload")
def unload():
    ENGINE.unload()
    from . import cutout, erase, scene, tagger
    tagger.release()
    cutout.release()
    scene.release()
    erase.release()
    from . import upscaler
    upscaler.release()
    return {"ok": True}


@app.post("/api/control-preview")
def control_preview(body: dict):
    img = decode_image(body.get("image"))
    if img is None:
        raise HTTPException(400, "Kein Bild")
    img.thumbnail((768, 768))
    try:
        return {"image": to_data_url(ENGINE.preprocess_control(img, body.get("preprocess", "none")))}
    except Exception as e:
        _err(e, 500)


@app.post("/api/tag")
def tag(body: dict):
    from .tagger import tag_image
    img = decode_image(body.get("image"))
    if img is None:
        raise HTTPException(400, "Kein Bild")
    try:
        return tag_image(img, float(body.get("threshold", 0.35)), prompt=body.get("prompt"))
    except ImportError:
        raise HTTPException(500, "onnxruntime ist nicht installiert (pip install onnxruntime-gpu, auf dem Mac onnxruntime).")
    except Exception as e:
        _err(e, 500)


# ------------------------------------------------------------------ Foto + Charakter
UPLOAD_MAX_BYTES = 60_000_000  # dekodiert
UPLOAD_MAX_SIDE = 8192


def _decode_upload(data: str):
    """Daten-URL → Bild (wie decode_image), mit Größengrenzen für große Fotos."""
    import io
    from PIL import Image
    if not data:
        raise HTTPException(400, "Kein Bild")
    raw = data.split(",", 1)[1] if "," in data[:100] else data
    if len(raw) * 3 // 4 > UPLOAD_MAX_BYTES:
        raise HTTPException(413, f"Bild ist zu groß (höchstens {UPLOAD_MAX_BYTES // 1_000_000} MB).")
    try:
        with Image.open(io.BytesIO(base64.b64decode(raw))) as probe:
            w, h = probe.size
    except Exception:  # auch Image.DecompressionBombError bei riesigen Bildern
        raise HTTPException(400, "Die Datei ist kein lesbares Bild (oder viel zu groß).")
    if max(w, h) > UPLOAD_MAX_SIDE:
        raise HTTPException(413, f"Bild ist zu groß ({w}×{h}, höchstens {UPLOAD_MAX_SIDE} Pixel pro Seite).")
    try:
        return decode_image(data)
    except Exception as e:
        raise HTTPException(400, f"Bild konnte nicht gelesen werden: {e}")


@app.post("/api/cutout")
def cutout_image(body: dict):
    """Figur freistellen → RGBA-PNG (zugeschnitten) + Lage im Quellbild."""
    import io
    from . import cutout
    img = _decode_upload(body.get("image", ""))
    try:
        rgba, (x, y, w, h) = cutout.cutout(img)
    except ImportError:
        raise HTTPException(500, "onnxruntime ist nicht installiert (pip install onnxruntime-gpu, auf dem Mac onnxruntime).")
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        _err(e, 500)
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")
    return {"image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), "x": x, "y": y, "w": w, "h": h}


@app.get("/api/upscale/status")
def upscale_status():
    """Hochskalier-Modelle (Real-ESRGAN): vorhanden / Download läuft."""
    from . import upscaler
    return upscaler.status()


@app.get("/api/cutout/status")
def cutout_status():
    """Freistell-Modell vorhanden / wird gerade heruntergeladen (erster Aufruf lädt ca. 176 MB)."""
    from . import cutout
    return cutout.status()


@app.post("/api/scene/analyze")
def scene_analyze(body: dict):
    """Objekte im Foto (Stuhl, Sofa, Person, …) mit Vorschlag für Ankerpunkt und Figurhöhe."""
    from . import scene
    img = _decode_upload(body.get("image", ""))
    try:
        return scene.analyze(img)
    except Exception as e:
        _err(e, 500)


@app.post("/api/erase")
def erase_objects(body: dict):
    """Markierte Bereiche entfernen (LaMa): Maske weiß = weg, gleiche Größe wie das Bild → PNG in voller Größe."""
    import io
    from PIL import Image
    from . import erase
    img = _decode_upload(body.get("image", ""))
    data = body.get("mask") or ""
    if not data:
        raise HTTPException(400, "Keine Maske")
    raw = data.split(",", 1)[1] if "," in data[:100] else data
    if len(raw) * 3 // 4 > UPLOAD_MAX_BYTES:
        raise HTTPException(413, "Maske ist zu groß.")
    try:  # nicht über decode_image: das würde Transparenz auf Weiß setzen (= alles entfernen)
        mask = Image.open(io.BytesIO(base64.b64decode(raw)))
        if mask.size != img.size:
            raise HTTPException(400, f"Maske ({mask.width}×{mask.height}) und Bild ({img.width}×{img.height}) "
                                     "müssen gleich groß sein.")
        mask.load()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Die Maske ist kein lesbares Bild.")
    try:
        out = erase.erase(img, mask)
    except ImportError:
        raise HTTPException(500, "onnxruntime ist nicht installiert (pip install onnxruntime-gpu, auf dem Mac onnxruntime).")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        _err(e, 500)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return {"image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}


@app.get("/api/erase/status")
def erase_status():
    """Modell zum Entfernen vorhanden / wird gerade heruntergeladen (erster Aufruf lädt ca. 208 MB)."""
    from . import erase
    return erase.status()


@app.get("/api/helpers")
def helpers_list():
    """Hilfsmodelle (Freistellen, Szene-Erkennung, Objekte entfernen) für das Update-Center."""
    from . import helpers
    return helpers.list_all()


@app.post("/api/helpers/{hid}/download")
def helpers_download(hid: str):
    from . import helpers
    if hid not in helpers.IDS:
        raise HTTPException(404, "Unbekanntes Hilfsmodell")
    return helpers.download(hid)


@app.delete("/api/helpers/{hid}")
def helpers_delete(hid: str):
    from . import helpers
    if hid not in helpers.IDS:
        raise HTTPException(404, "Unbekanntes Hilfsmodell")
    try:
        return helpers.delete(hid)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/images/upload")
def upload_image(body: dict):
    """Fertig zusammengesetztes Bild (z. B. Foto + Charakter ohne Generierung) wie ein Ergebnis ablegen:
    erst in den Zwischenordner, in die Galerie dann über /api/images/keep."""
    img = _decode_upload(body.get("image", ""))
    params = body.get("params") or {}
    if not isinstance(params, dict):
        raise HTTPException(400, "params muss ein Objekt sein")
    # große Daten (Bilder als Daten-URL) nicht in die PNG-Metadaten schreiben
    meta = {k: v for k, v in params.items() if not (isinstance(v, str) and v.startswith("data:"))
            and k not in ("init_image", "mask") and not k.startswith("_")}
    meta.update(mode="photochar", seed=0, width=img.width, height=img.height)
    meta.setdefault("prompt", "")
    meta.setdefault("negative", "")
    meta.setdefault("checkpoint", ENGINE.ckpt_name or "")
    base = PANEL_DIR if params.get("store") == "comic" else UNSAVED_DIR
    day_dir = base / datetime.now().strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    try:
        path = ENGINE._save(img, meta, day_dir, 0)
    except Exception as e:
        _err(e, 500)
    return {"url": "/outputs/" + path.relative_to(OUTPUT_DIR).as_posix(), "width": img.width, "height": img.height,
            "seed": 0}


@app.post("/api/pnginfo")
def pnginfo(body: dict):
    data = body.get("image", "")
    if "," in data[:100]:
        data = data.split(",", 1)[1]
    try:
        return read_png_info(base64.b64decode(data), full=bool(body.get("full")))
    except Exception as e:
        _err(e)


# ------------------------------------------------------------------ Galerie
@app.get("/api/gallery")
def gallery_list(offset: int = 0, limit: int = 60, folder: str = "", q: str = "", fav: bool = False,
                 collection: str = "", lora: str = "", date_from: str = "", date_to: str = "", sort: str = "new",
                 mode: str = ""):
    try:
        return gallery.query(folder, q, fav, collection, lora, date_from, date_to, sort, offset, limit, mode)
    except ValueError as e:
        _err(e)


@app.post("/api/gallery/favorite")
def gallery_favorite(body: dict):
    gallery.set_favorite(list(body.get("paths") or []), bool(body.get("on", True)))
    return {"ok": True}


@app.post("/api/gallery/collection")
def gallery_collection(body: dict):
    try:
        st = gallery.edit_collection(body.get("name", ""), body.get("add") or [], body.get("remove") or [],
                                     bool(body.get("delete")), body.get("rename") or "", body.get("cover"))
    except ValueError as e:
        _err(e)
    return {k: len(v) for k, v in st["collections"].items()}


THUMB_DIR = OUTPUT_DIR / ".thumbs"
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
_MEDIA_EXT = _IMAGE_EXT | {".gif", ".mp4", ".webm"}


def _rel_out(p: Path) -> str:
    return p.relative_to(OUTPUT_DIR.resolve()).as_posix()


def _thumb_paths(rel: str) -> tuple[Path, list[Path]]:
    """Vorschau-Datei (Hash des relativen Pfads – eindeutig, auch bei „a/b_c“ vs. „a_b/c“) + alte Namen."""
    dst = THUMB_DIR / (hashlib.sha1(rel.encode("utf-8")).hexdigest()[:24] + ".jpg")
    legacy = THUMB_DIR / rel.replace("/", "_").rsplit(".", 1)[0]
    return dst, [legacy.with_name(legacy.name + "_s.jpg"), legacy.with_name(legacy.name + ".jpg")]


@app.get("/thumb/{path:path}")
def thumb(path: str):
    """Verkleinerte, zwischengespeicherte Vorschau (JPEG) für die Galerie."""
    from PIL import Image, UnidentifiedImageError
    src = _inside(OUTPUT_DIR, path)
    if not src.is_file() or src.suffix.lower() not in _IMAGE_EXT:
        raise HTTPException(404)
    dst, legacy = _thumb_paths(_rel_out(src))
    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
        THUMB_DIR.mkdir(exist_ok=True)
        for old in legacy:  # Vorschauen alter Versionen (Name aus dem Pfad)
            old.unlink(missing_ok=True)
        try:
            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((560, 560))
        except (UnidentifiedImageError, OSError):
            raise HTTPException(404, "Kein lesbares Bild")
        tmp = dst.with_name(f"{dst.stem}.{uuid.uuid4().hex[:8]}.tmp")
        im.save(tmp, "JPEG", quality=85)
        try:
            os.replace(tmp, dst)
        except OSError:  # wird gerade von einer anderen Anfrage ausgeliefert/ersetzt
            tmp.unlink(missing_ok=True)
            if not dst.exists():
                raise
    return FileResponse(dst, headers={"Cache-Control": "max-age=86400"})


@app.get("/api/gallery/info")
def gallery_info(path: str, full: bool = False):
    p = _inside(OUTPUT_DIR, path)
    if not p.exists():
        raise HTTPException(404)
    info = read_png_info(p.read_bytes(), full=full)
    if full:
        info.setdefault("meta", {})["name"] = p.name
    # Comic-Seite („<Projekt>_seiteN.png“): zusammengesetzt, ohne eigene Generierungsdaten –
    # die stecken in den Panels des Projekts
    m = re.fullmatch(r"(.+)_seite(\d+)\.png", p.name)
    if m and p.parent == COMIC_DIR and (COMIC_DIR / f"{m.group(1)}.comic.json").exists():
        info["comic"] = {"project": m.group(1), "page": int(m.group(2))}
    return info


@app.get("/api/gallery/nsfw")
def gallery_nsfw(folder: str = ""):
    """18+-Bilder (Prompt-Tags + Bewertung durch den Bild-Tagger); prüft neue Bilder im Hintergrund."""
    return gallery.nsfw_status(folder)


@app.post("/api/gallery/reveal")
def gallery_reveal(body: dict):
    """Bilddatei im Explorer (Windows) bzw. Dateimanager zeigen."""
    import subprocess
    import sys
    p = _inside(OUTPUT_DIR, body.get("path", ""))
    if not p.exists():
        raise HTTPException(404, "Datei nicht gefunden")
    if sys.platform == "win32":
        _open_detached(["explorer", "/select,", str(p)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p.parent)])
    return {"ok": True}


def _to_recycle_bin(p: Path) -> bool:
    """Datei in den Papierkorb verschieben (Windows bzw. Mac-Papierkorb; True bei Erfolg)."""
    if sys.platform == "darwin":
        try:  # pyobjc kommt auf dem Mac mit pywebview
            from Foundation import NSURL, NSFileManager
            ok = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
                NSURL.fileURLWithPath_(str(p)), None, None)[0]
            return bool(ok) and not p.exists()
        except Exception:  # noqa: BLE001
            return False
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(p) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    try:
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    except Exception:  # noqa: BLE001
        return False
    return rc == 0 and not op.fAnyOperationsAborted and not p.exists()


@app.delete("/api/gallery")
def gallery_delete(path: str):
    """Bild/Video aus der Galerie löschen – landet im Papierkorb."""
    if not path.strip():
        raise HTTPException(400, "Kein Pfad angegeben")
    p = _inside(OUTPUT_DIR, path)
    rel = _rel_out(p)
    if p.suffix.lower() not in _MEDIA_EXT or any(x.startswith((".", "_")) for x in rel.split("/")[:-1]) \
            or p.name.startswith("."):
        raise HTTPException(400, "Nur Bilder und Videos der Galerie können gelöscht werden.")
    if p.is_file() and not _to_recycle_bin(p):
        p.unlink(missing_ok=True)
    dst, legacy = _thumb_paths(rel)
    for t in (dst, *legacy):
        t.unlink(missing_ok=True)
    gallery.forget(rel)
    return {"ok": True}


# ------------------------------------------------------------------ Comic
def _slug(name: str) -> str:
    return re.sub(r"[^\w\- ]", "_", name or "comic").strip()[:80] or "comic"


@app.post("/api/comic/save")
def comic_save(body: dict):
    name = base = _slug(body.get("name"))
    project = body.get("project")
    if project is not None:
        # Comics werden über ihren Namen erkannt: gleicher Dateiname, aber anderer Comic (z. B. „A?“ und „A!“)
        # → eigener Name statt Überschreiben
        title = project.get("name") if isinstance(project, dict) else None
        n = 2
        while (COMIC_DIR / f"{name}.comic.json").exists():
            old = read_json(COMIC_DIR / f"{name}.comic.json", None, backup=False)
            if not isinstance(old, dict) or title is None or old.get("name") in (None, title):
                break
            name, n = f"{base}_{n}", n + 1
        write_json(COMIC_DIR / f"{name}.comic.json", project)
    pages = body.get("pages") or []
    urls = []
    for i, img in enumerate(pages):
        data = img.split(",", 1)[1] if "," in img[:100] else img
        p = COMIC_DIR / f"{name}_seite{i + 1}.png"
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(base64.b64decode(data))
        os.replace(tmp, p)
        urls.append("/outputs/" + p.relative_to(OUTPUT_DIR).as_posix())
    if pages:  # Seiten, die es im Comic nicht mehr gibt, wegräumen
        for old in COMIC_DIR.glob(f"{glob.escape(name)}_seite*.png"):
            m = re.fullmatch(re.escape(name) + r"_seite(\d+)\.png", old.name)
            if m and int(m.group(1)) > len(pages):
                old.unlink(missing_ok=True)
                gallery.forget(_rel_out(old.resolve()))
        gallery.invalidate()
    return {"ok": True, "pages": urls, "project": name}


@app.get("/api/comic/projects")
def comic_projects():
    return [p.name[:-len(".comic.json")] for p in sorted(COMIC_DIR.glob("*.comic.json"),
                                                         key=lambda p: p.stat().st_mtime, reverse=True)]


@app.get("/api/comic/projects/{name}")
def comic_project(name: str):
    p = _inside(COMIC_DIR, f"{_slug(name)}.comic.json")
    if not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ Update-Center
@app.get("/api/updates/checkpoint")
def upd_checkpoint(family: str = "wai"):
    if family not in civitai.FAMILY_MODELS:
        raise HTTPException(400, "Unbekannte Modellfamilie")
    try:
        return updates.checkpoint_status(family)
    except civitai.CivitaiError as e:
        _err(e, 502)


@app.post("/api/updates/checkpoint/download")
def upd_checkpoint_download(body: dict):
    vid = int(body.get("versionId", 0))
    fam = body.get("family", "wai")
    if fam not in civitai.FAMILY_MODELS:
        raise HTTPException(400, "Unbekannte Modellfamilie")
    v = next((v for v in civitai.model_versions(fam) if v["id"] == vid), None)
    if not v:
        raise HTTPException(404, "Version nicht gefunden")
    models.remember_family(CHECKPOINT_DIR / v["file"], fam)
    return {"id": downloads.start(v["downloadUrl"], v["file"], "checkpoint")}


@app.get("/api/updates/packages")
def upd_packages():
    return updates.package_status()


@app.post("/api/updates/pip")
def upd_pip(body: dict):
    if not updates.pip_upgrade(body.get("package", "")):
        raise HTTPException(400, "Update nicht möglich (läuft bereits oder Paket gesperrt).")
    return {"ok": True}


@app.get("/api/updates/python")
def upd_python():
    return updates.python_info()


@app.post("/api/updates/requirements")
def upd_requirements():
    if not updates.pip_requirements():
        raise HTTPException(400, "Es läuft bereits eine Paket-Installation.")
    return {"ok": True}


@app.get("/api/pyswitch")
def pyswitch_state():
    if sys.platform != "win32":
        return {"running": False, "ready": False, "log": "", "found": None, "error": "Nur unter Windows."}
    s = pyswitch.state()
    if not s["running"] and not s["ready"] and not s["log"]:
        f = pyswitch.find_python()
        s["found"] = f"{'.'.join(map(str, f[1]))}" if f else None
    return s


@app.post("/api/pyswitch/start")
def pyswitch_start():
    if sys.platform != "win32":
        raise HTTPException(400, "Der automatische Python-Wechsel gibt es nur unter Windows.")
    return pyswitch.start()


@app.post("/api/pyswitch/switch")
def pyswitch_switch():
    _refuse_if_busy()
    try:
        pyswitch.switch()
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/updates/pip")
def upd_pip_state():
    return updates.pip_state()


@app.get("/api/updates/app")
def upd_app():
    if selfupdate.repo():
        return selfupdate.check()
    return updates.app_status()  # alte Variante: eigene version.json-URL


@app.post("/api/updates/app/install")
def upd_app_install():
    if pyswitch.state()["running"]:
        raise HTTPException(400, "Der Python-Wechsel läuft gerade – bitte erst danach updaten "
                                 "(ein Neustart würde die Installation abbrechen).")
    _refuse_if_busy(skip_selfupdate=True)  # läuft das Update schon, liefert install() nur den Stand
    try:
        return selfupdate.install()
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/updates/app/state")
def upd_app_state():
    return selfupdate.state()


@app.post("/api/restart")
def restart_app(force: bool = False):
    if not force:  # ?force=1: trotzdem neu starten (laufende Aufträge/Downloads gehen verloren)
        _refuse_if_busy()
    pyswitch.stop()  # sonst läuft pip verwaist weiter und sperrt Dateien in .venv-new
    selfupdate.restart()
    return {"ok": True}


# ------------------------------------------------------------------ Statische Dateien
# ------------------------------------------------------------------ Bild → Video (Wan 2.2)
@app.get("/api/video/models")
def video_models():
    return video_mod.status()


@app.post("/api/video/models/{mid}/download")
def video_model_download(mid: str):
    try:
        video_mod.download(mid)
    except ValueError as e:
        _err(e)
    return {"ok": True}


@app.post("/api/video/models/{mid}/cancel")
def video_model_cancel(mid: str):
    video_mod.cancel_download(mid)
    return {"ok": True}


@app.delete("/api/video/models/{mid}")
def video_model_delete(mid: str):
    if mid not in video_mod.MODELS:
        raise HTTPException(404)
    with ENGINE._lock:
        busy = any((j.get("params") or {}).get("mode") == "video" and
                   (j.get("status") == "läuft" or (j.get("status") == "wartet" and not j.get("cancel")))
                   for j in ENGINE.jobs.values())
    if busy or video_mod.is_busy():
        raise HTTPException(409, "Gerade läuft ein Video-Auftrag – bitte warten oder abbrechen.")
    ENGINE.unload()
    try:
        video_mod.delete(mid)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.get("/api/video/loras")
def video_loras():
    return video_mod.list_loras()


@app.delete("/api/video/loras/{name:path}")
def video_lora_delete(name: str):
    video_mod.delete_lora(name)
    return {"ok": True}


@app.get("/video-lora-preview/{name}")
def video_lora_preview(name: str):
    p = _inside(video_mod.VIDEO_LORA_DIR, name)
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.post("/api/video/generate")
def video_generate(body: dict):
    if not body.get("image"):
        raise HTTPException(400, "Kein Startbild")
    params = {k: body.get(k) for k in ("image", "prompt", "negative", "model", "loras", "seconds", "steps", "cfg",
                                       "fast", "seed", "gif", "quality")}
    params.update(mode="video", batch=1)
    return {"job_id": ENGINE.submit(params)}


# ------------------------------------------------------------------ LoRA/Checkpoint per Drag & Drop installieren
def _is_video_lora(keys: list[str]) -> bool:
    """Wan-Video-LoRAs: Transformer-Blöcke mit self_attn/cross_attn/ffn (Bild-LoRAs für SDXL haben UNet-Namen)."""
    return any(re.search(r"blocks[._]\d+[._](self_attn|cross_attn|ffn)", k) for k in keys)


def _video_lora_meta(dest: Path):
    """Video-LoRA: Civitai-Infos per Prüfsumme (Name, Basis-Modell 14B/5B, Trigger, Vorschau) wie beim Download."""
    from . import downloads, lora_info
    try:
        v = lora_info._civitai_get(f"model-versions/by-hash/{lora_info.sha256(dest)}")
    except Exception:  # noqa: BLE001
        v = None
    if not v or not v.get("id"):
        return
    img = next((i for i in v.get("images", []) if (i.get("nsfwLevel") or 1) <= 1), None) or (v.get("images") or [None])[0]
    meta = {"modelId": v.get("modelId"), "modelName": (v.get("model") or {}).get("name"), "versionId": v["id"],
            "versionName": v.get("name"), "baseModel": v.get("baseModel"), "trainedWords": v.get("trainedWords") or [],
            "preview": re.sub(r"/width=\d+/", "/width=450/", img["url"]) if img else None}
    downloads._write_lora_meta(dest, meta, analyze=False)


def _import_place(tmp: Path, fname: str, size: int) -> dict:
    """Importierte Datei prüfen und in den passenden Ordner legen (läuft im Thread-Pool, nicht im Event-Loop)."""
    keys, _ = models.header(tmp)
    if not keys:
        raise HTTPException(400, f"„{fname}“ ist keine gültige safetensors-Datei.")
    if _is_video_lora(keys):
        kind, dest_dir = "video_lora", video_mod.VIDEO_LORA_DIR
    elif models.checkpoint_arch(tmp) == "SDXL" or size > 3_000_000_000:
        if models.checkpoint_arch(tmp) != "SDXL":
            raise HTTPException(400, f"„{fname}“ ist ein Checkpoint, aber kein SDXL-Modell – passt nicht zu WAI.")
        kind, dest_dir = "checkpoint", CHECKPOINT_DIR
    else:
        arch = models.lora_arch(tmp)
        if arch != "SDXL":
            raise HTTPException(400, f"„{fname}“ passt nicht zu WAI (Architektur: {arch}). "
                                     "Nur SDXL/Illustrious-LoRAs und Wan-2.2-Video-LoRAs werden unterstützt.")
        kind, dest_dir = "lora", LORA_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / fname
    if dest.exists():
        if dest.stat().st_size == size:
            tmp.unlink(missing_ok=True)
            return {"kind": kind, "name": fname, "existed": True, "dest": dest}
        dest = dest_dir / f"{dest.stem}_{int(time.time())}.safetensors"
    tmp.replace(dest)
    return {"kind": kind, "name": dest.name, "existed": False, "dest": dest}


@app.post("/api/import/model")
async def import_model(request: Request, name: str):
    """Eine .safetensors-Datei aus dem Explorer: erkennt Bild-LoRA (SDXL), Video-LoRA (Wan) oder SDXL-Checkpoint
    und legt sie in den passenden Ordner. Passt sie nicht zu WAI, wird sie verworfen."""
    from starlette.concurrency import run_in_threadpool
    fname = Path(name).name
    if not fname.lower().endswith(".safetensors"):
        raise HTTPException(400, "Nur .safetensors-Dateien (LoRAs oder Checkpoints).")
    IMPORT_TMP.mkdir(parents=True, exist_ok=True)
    tmp = IMPORT_TMP / f"{uuid.uuid4().hex}.part"  # eindeutig: zwei gleichnamige Importe stören sich nicht
    size = 0
    try:
        f = await run_in_threadpool(open, tmp, "wb")
        try:
            buf, n = [], 0
            async for chunk in request.stream():  # in ~8-MB-Blöcken im Thread schreiben, Event-Loop bleibt frei
                buf.append(chunk)
                size += len(chunk)
                n += len(chunk)
                if n >= 8 << 20:
                    await run_in_threadpool(f.write, b"".join(buf))
                    buf, n = [], 0
            if buf:
                await run_in_threadpool(f.write, b"".join(buf))
        finally:
            await run_in_threadpool(f.close)
        res = await run_in_threadpool(_import_place, tmp, fname, size)
    except HTTPException:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        _err(e)
    dest = res.pop("dest")
    if res["existed"]:
        return res
    # Infos von Civitai (Name, Vorschau, Aktivierungswörter) – wie bei einem Download über den Browser
    try:
        if res["kind"] == "lora":
            from . import lora_info
            await run_in_threadpool(lora_info.analyze, dest, True)
        elif res["kind"] == "video_lora":
            await run_in_threadpool(_video_lora_meta, dest)
    except Exception as e:  # noqa: BLE001
        print("Analyse nach Import fehlgeschlagen:", e)
    return res


@app.post("/api/video/deps/fix")
def video_deps_fix():
    return video_mod.fix_deps()


@app.get("/api/video/list")
def video_list():
    return video_mod.list_videos()


@app.post("/api/video/gif")
def video_gif(body: dict):
    p = _inside(OUTPUT_DIR, body.get("path", ""))
    if not p.exists() or p.suffix.lower() != ".mp4":
        raise HTTPException(404)
    return {"gif": video_mod._url(video_mod.make_gif(p, int(body.get("width", 400)), int(body.get("fps", 12))))}


@app.post("/api/video/lastframe")
def video_lastframe(body: dict):
    """Letztes Bild eines Videos als neues Startbild."""
    try:
        return {"image": video_mod.last_frame(body.get("path", ""))}
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


@app.post("/api/video/keep")
def video_keep(body: dict):
    """„💾 Speichern“ für ein frisch erzeugtes Video."""
    try:
        return video_mod.keep(body.get("path", ""))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


@app.delete("/api/video")
def video_delete(path: str):
    p = _inside(OUTPUT_DIR, path)
    if p.suffix.lower() != ".mp4":
        raise HTTPException(400)
    for ext in (".mp4", ".jpg", ".json", ".gif"):
        p.with_suffix(ext).unlink(missing_ok=True)
    return {"ok": True}


@app.middleware("http")
async def _no_stale_ui(request: Request, call_next):
    """Programmdateien (HTML/JS/CSS) immer beim Server nachfragen lassen – sonst nimmt der Browser beim Neuladen
    teils noch die alte Version aus dem Zwischenspeicher und neue Funktionen fehlen. Dank ETag kostet das kaum etwas."""
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".js", ".css", ".html")):
        resp.headers["Cache-Control"] = "no-cache"
    elif p.startswith("/api/chat"):  # Gelöschte Chats sollen auch im Zwischenspeicher des Browsers nicht liegen bleiben
        resp.headers["Cache-Control"] = "no-store"
    return resp


app.mount("/train-img", StaticFiles(directory=trainer.TRAIN_DIR), name="train-img")
app.mount("/outputs", StaticFiles(directory=OUTPUT_DIR), name="outputs")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
mobile.start()
