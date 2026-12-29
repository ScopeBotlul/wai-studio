"""WAI Studio auf dem Handy: eigener, kleiner Webserver mit Passwort (Oberfläche: web/mobile).

Der normale Server bleibt nur auf diesem PC erreichbar. Hier läuft ein zweiter mit eigener, kurzer Liste von
Funktionen: generieren (auch mit einem Foto als Vorlage), Fortschritt, Galerie und Alben, LoRAs auswählen. LoRA-Browser, Löschen und Chat gehen nur, wenn sie am PC
einzeln freigeschaltet sind (Standard: aus). Einstellungen, Ordner und gespeicherte Zugänge gibt es auf diesem Weg gar nicht.

Erreichbar ist er über Tailscale (verschlüsselt, auch von unterwegs) und auf Wunsch zusätzlich im Heimnetz.
Meldungen aufs Handy und der Installieren-Knopf auf Android brauchen HTTPS: dafür richtet „tailscale serve“ eine
Adresse mit Zertifikat ein – nur für die eigenen Tailscale-Geräte, nicht fürs Internet."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from PIL import Image, ImageOps

from . import config as config_mod
from . import webpush
from .chat import phone as chat_phone
from .config import OUTPUT_DIR, WEB_DIR, app_version, load_config
from .engine import ENGINE, SAMPLERS, decode_image, is_chat, to_data_url

PORT = 7870
MIN_PASSWORD = 8
SESSION_DAYS = 180
MAX_SESSIONS = 10
MAX_BODY = 64 * 1024   # die Handy-Seite schickt nur kurze Texte …
MAX_PHOTO = 8 * 1024 * 1024  # … und Fotos, die sie vorher verkleinert
MAX_WAITING = 8        # wartende Aufträge vom Handy
COOKIE = "wai_mobile"


# ------------------------------------------------------------------ Einstellungen & Passwort
def _cfg() -> dict:
    c = load_config().get("mobile")
    return c if isinstance(c, dict) else {}


def _save(**kw):
    def fn(cfg):
        m = cfg.get("mobile")
        cfg["mobile"] = {**(m if isinstance(m, dict) else {}), **kw}
    config_mod.update(fn)


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1)


def set_password(password: str):
    """Neues Passwort: nur als Hash gespeichert, alle Geräte müssen sich neu anmelden."""
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Das Passwort braucht mindestens {MIN_PASSWORD} Zeichen.")
    if len(password) > 200:
        raise ValueError("Das Passwort ist zu lang.")
    salt = secrets.token_bytes(16)
    _save(pw=f"{salt.hex()}${_hash(password, salt).hex()}")
    logout_all()


def _password_ok(password: str) -> bool:
    try:
        salt, want = (bytes.fromhex(x) for x in str(_cfg().get("pw") or "").split("$"))
    except ValueError:
        return False
    return bool(want) and hmac.compare_digest(_hash(password[:200], salt), want)


# ------------------------------------------------------------------ Angemeldete Geräte
# Gespeichert wird nur der Hash des Tokens – wer config.json liest, kann sich damit nicht anmelden.
_s_lock = threading.Lock()
_sessions: dict[str, float] | None = None


def _load_sessions() -> dict[str, float]:
    global _sessions
    if _sessions is None:
        raw = _cfg().get("sessions")
        _sessions = {str(k): float(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    return _sessions


def _save_sessions(s: dict):
    """Sitzungen speichern – abgemeldete Geräte bekommen auch keine Meldungen mehr."""
    _save(sessions=dict(s), push={k: v for k, v in _subs().items() if k in s})


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def _new_session() -> str:
    token = secrets.token_urlsafe(32)
    with _s_lock:
        s = _load_sessions()
        s[_token_key(token)] = time.time()
        for k in sorted(s, key=s.get)[:-MAX_SESSIONS]:  # älteste Geräte zuerst abmelden
            del s[k]
        _save_sessions(s)
    return token


def _session_ok(token: str) -> bool:
    if not token:
        return False
    with _s_lock:
        t = _load_sessions().get(_token_key(token))
    return t is not None and time.time() - t < SESSION_DAYS * 86400


def _end_session(token: str):
    with _s_lock:
        s = _load_sessions()
        if s.pop(_token_key(token), None) is not None:
            _save_sessions(s)


def logout_all():
    global _sessions
    with _s_lock:
        _sessions = {}
        _save_sessions({})


# ------------------------------------------------------------------ Schutz vor Durchprobieren
class _Throttle:
    """Nach 5 falschen Passwörtern 15 Minuten Pause für dieses Gerät, nach 30 insgesamt für alle Neuanmeldungen.
    Schon angemeldete Geräte merken davon nichts."""
    WINDOW, PER_CLIENT, TOTAL = 900, 5, 30

    def __init__(self):
        self._fails: list[tuple[float, str]] = []
        self.lock = threading.Lock()  # auch: nie zwei Passwort-Prüfungen gleichzeitig (Rechenzeit)

    def wait(self, client: str) -> int:
        now = time.time()
        self._fails = [f for f in self._fails if now - f[0] < self.WINDOW]
        mine = [t for t, c in self._fails if c == client]
        if len(mine) >= self.PER_CLIENT:
            return int(mine[-self.PER_CLIENT] + self.WINDOW - now) + 1
        if len(self._fails) >= self.TOTAL:
            return int(self._fails[-self.TOTAL][0] + self.WINDOW - now) + 1
        return 0

    def fail(self, client: str):
        self._fails.append((time.time(), client))

    def ok(self, client: str):
        self._fails = [f for f in self._fails if f[1] != client]


_throttle = _Throttle()


# ------------------------------------------------------------------ Webserver fürs Handy
api = FastAPI(title="WAI Studio Handy", docs_url=None, redoc_url=None, openapi_url=None)
_PAGE = {"/": "mobile/index.html", "/app.js": "mobile/app.js", "/style.css": "mobile/style.css",
         "/emoji.js": "emoji.js", "/chat.js": "mobile/chat.js", "/chat.css": "mobile/chat.css",
         "/theme.js": "theme.js", "/prompt.js": "prompt.js",  # dieselben Dateien wie am PC
         "/manifest.json": "mobile/manifest.json", "/sw.js": "mobile/sw.js", "/icon.png": "icon-512.png",
         "/icon-192.png": "mobile/icon-192.png", "/icon-mask.png": "mobile/icon-mask.png", "/touch.png": "mobile/touch.png"}
_PUBLIC = {*_PAGE, "/api/login"}  # alles andere nur angemeldet


def _cookie(header: str) -> str:
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return ""


class _Gate:
    """Vor jeder Anfrage: angemeldet? von der eigenen Seite? nicht zu groß? Neue Adressen sind damit automatisch
    geschützt – frei ist nur, was in _PUBLIC steht."""
    HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"),
               (b"content-security-policy", b"default-src 'self'; img-src 'self' data: blob: https://*.civitai.com; style-src 'self' 'unsafe-inline'; "
                                            b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'")]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        h = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}

        ours = [*self.HEADERS, *([(b"cache-control", b"no-store")] if scope["path"].startswith("/api/chat") else [])]

        async def send_safe(msg):
            if msg["type"] == "http.response.start":
                msg = {**msg, "headers": [*(x for x in msg.get("headers", []) if x[0].lower() not in dict(ours)), *ours]}
            await send(msg)

        err = self._refuse(scope, h)
        if err:
            return await JSONResponse({"detail": err[1]}, status_code=err[0])(scope, receive, send_safe)
        await self.app(scope, receive, send_safe)

    @staticmethod
    def _refuse(scope, h) -> tuple[int, str] | None:
        if scope["method"] not in ("GET", "HEAD"):
            origin = h.get("origin")
            if origin is not None and origin.split("://", 1)[-1].lower() != h.get("host", "").lower():
                return 403, "Anfrage von fremder Seite abgelehnt."
            if not h.get("content-length", "").isdigit():
                return 411, "Länge fehlt."
            if int(h["content-length"]) > (MAX_PHOTO if scope["path"] == "/api/photo" else MAX_BODY):
                return 413, "Anfrage zu groß."
        if scope["path"] not in _PUBLIC and not _session_ok(_cookie(h.get("cookie", ""))):
            return 401, "Bitte anmelden."
        return None


def _page(file: str):
    return lambda: FileResponse(WEB_DIR / file, headers={"Cache-Control": "no-cache"})


for _url, _file in _PAGE.items():
    api.add_api_route(_url, _page(_file), methods=["GET"])


@api.exception_handler(RequestValidationError)
async def _odd_request(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Damit kann WAI Studio nichts anfangen."}, status_code=400)


@api.exception_handler(Exception)
async def _any_error(request: Request, exc: Exception):
    return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=500)


def _client(request: Request) -> tuple[str, bool]:
    """(Absender, über HTTPS?). Hinter „tailscale serve“ kommt alles von diesem PC – das echte Gerät steht dann in den
    Kopfzeilen, die Tailscale selbst setzt. Von anderen Absendern zählen diese Kopfzeilen nicht."""
    host = request.client.host if request.client else "?"
    if host == "127.0.0.1":
        return request.headers.get("x-forwarded-for", host)[:60], request.headers.get("x-forwarded-proto") == "https"
    return host, False


def device(request: Request) -> str:
    """Kennung des angemeldeten Geräts (nur der Hash seines Tokens)."""
    return _token_key(request.cookies.get(COOKIE, ""))


@api.post("/api/login")
def login(body: dict, request: Request):
    client, https = _client(request)
    with _throttle.lock:
        wait = _throttle.wait(client)
        if wait:
            raise HTTPException(429, f"Zu viele falsche Versuche. Bitte in {max(1, round(wait / 60))} Minuten nochmal probieren.")
        if not _password_ok(str(body.get("password") or "")):
            _throttle.fail(client)
            print(f"Handy-Zugang: falsches Passwort von {client}")
            raise HTTPException(401, "Falsches Passwort.")
        _throttle.ok(client)
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, _new_session(), max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
                 secure=https, path="/")
    return r


@api.post("/api/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE, "")
    _end_session(token)
    _drop_photos(_token_key(token))
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/")
    return r


# ------------------------------------------------------------------ Funktionen fürs Handy
def _srv():
    from . import server  # erst bei der Anfrage: server.py lädt dieses Modul
    return server


_MODES = {"video": "Video", "train": "LoRA-Training", "load": "Modell laden", "upscale": "Hochskalieren",
          "esrgan": "Hochskalieren"}


@api.get("/api/state")
def state():
    cfg = load_config()
    with ENGINE._lock:
        jobs = [j for j in ENGINE.jobs.values() if j.get("status") in ("wartet", "läuft") and not j.get("cancel")
                and not is_chat(j)]
    return {"version": app_version(), "model": Path(ENGINE.ckpt_name or cfg.get("checkpoint") or "").stem,
            "samplers": SAMPLERS, "styles": [s.get("name", "") for s in cfg.get("styles") or []],
            "feat": 2,  # 1: Alben, Teilen, Foto, 2: Buzz-Preise; fehlt die Angabe, läuft am PC noch eine ältere Version und die Seite blendet das aus
            "negative": cfg.get("default_negative") or "", "https": _net["https_url"], "can": _allowed(),
            "theme": cfg.get("theme") if isinstance(cfg.get("theme"), dict) else {}, "nsfw": bool(cfg.get("show_nsfw")),
            "jobs": [{"id": j["id"], "status": j["status"], "step": j["step"], "total": j["total"], "message": j["message"],
                      "remote": bool((j.get("params") or {}).get("_remote")),
                      "kind": "LoRA-Vorschau" if (j.get("params") or {}).get("lora_preview")
                      else _MODES.get((j.get("params") or {}).get("mode"), "Bild")} for j in jobs]}


def _num(v, lo, hi, default, typ=float):
    try:
        v = typ(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(hi, max(lo, v)) if v == v else default


def build_params(body: dict, cfg: dict) -> dict:
    """Auftrag aus den Angaben vom Handy – jeder Wert geprüft, Unbekanntes fällt weg (wie collectParams in app.js)."""
    from . import models
    user = str(body.get("prompt") or "").strip()[:8000]
    neg = str(body.get("negative") or "").strip()[:8000]
    quality = body.get("quality") is not False
    styles = cfg.get("styles") or []
    si = body.get("style")
    style = styles[si] if isinstance(si, int) and not isinstance(si, bool) and 0 <= si < len(styles) else None
    loras = []
    for l in (body.get("loras") or [])[:10]:
        name = str(l.get("name") or "") if isinstance(l, dict) else ""
        if not models.find_lora(name):
            raise HTTPException(400, f"LoRA nicht gefunden: {name}")
        ins = [str(t)[:200] for t in (l.get("inserted") or [])[:80]]
        var = _num(l.get("variant"), -1, 999, -1, int)
        loras.append({"name": name, "weight": _num(l.get("weight"), -2, 3, 0.8), **({"inserted": ins} if ins else {}),
                      **({"variant": var} if var >= 0 else {}), **{k: True for k in ("withBody", "withOutfit") if l.get(k) is True}})
    if not user and not loras:
        raise HTTPException(400, "Bitte einen Prompt eingeben.")
    w, h = (_num(body.get(k), 512, 1536, d, int) // 64 * 64 for k, d in (("width", 832), ("height", 1216)))
    if w * h > 1_700_000:
        raise HTTPException(400, "Bildgröße ist zu groß.")
    hr = body.get("hires")
    hires = {"scale": _num(hr.get("scale"), 1.1, 2.5, 1.5), "denoise": _num(hr.get("denoise"), 0.1, 0.8, 0.4),
             "steps": _num(hr.get("steps"), 5, 50, 15, int)} if isinstance(hr, dict) else None
    f = body.get("fields")  # Prompt in Feldern: so stehen lassen, wenn man das Bild am PC oder Handy übernimmt
    fields = {k: str(v)[:8000] for k, v in list(f.items())[:20] if re.fullmatch("[a-z]{1,20}", k)} if isinstance(f, dict) else None
    pos = [cfg.get("default_positive") if quality else "", (style or {}).get("positive"), user]
    return {"mode": "txt2img", "prompt": ", ".join(x for x in pos if x),
            "negative": ", ".join(x for x in (neg, (style or {}).get("negative")) if x),
            "sampler": body.get("sampler") if body.get("sampler") in SAMPLERS else SAMPLERS[0],
            "steps": _num(body.get("steps"), 1, 60, 28, int), "cfg": _num(body.get("cfg"), 1, 20, 6.0),
            "width": w, "height": h, "seed": _num(body.get("seed"), -1, 2 ** 32 - 1, -1, int),
            "batch": _num(body.get("batch"), 1, 4, 1, int), "loras": loras,
            **({"hires": hires} if hires else {}),
            "ui": {"prompt": user, "negative": neg, "quality": quality, "style": str(si) if style else "",
                   **({"pstate": {"mode": "struct", "fields": fields, "text": ""}} if fields else {})},
            "_remote": True}  # vom Handy: keine Benachrichtigung am PC (steht nicht in den Bild-Infos)


# ------------------------------------------------------------------ Foto als Vorlage (Bild → Bild)
# Nur im Arbeitsspeicher und nur für das Gerät, das es geschickt hat: höchstens drei pro Gerät, zwanzig insgesamt.
_p_lock = threading.Lock()
_photos: dict[str, dict] = {}


def _drop_photos(device: str):
    with _p_lock:
        for k in [k for k, v in _photos.items() if v["dev"] == device]:
            del _photos[k]


def _add_photo(data: bytes, device: str) -> dict:
    """Foto prüfen und auf rund 1 Megapixel bringen (Seiten durch 64 teilbar, wie „Größe anpassen“ am PC). Es wird neu
    gespeichert, Angaben der Kamera wie der Aufnahmeort sind danach weg."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 50_000_000:
                raise HTTPException(413, "Das Bild ist zu groß.")
        img = decode_image(base64.b64encode(data).decode())
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 – kaputte Bilddatei: Pillow meldet das auf viele Arten
        raise HTTPException(400, "Das ist kein Bild, das WAI Studio öffnen kann.")
    s = min((1024 * 1024 / (img.width * img.height)) ** 0.5, 1.5)
    w, h = (min(1536, max(512, round(v * s / 64) * 64)) for v in img.size)
    img = ImageOps.fit(img, (w, h), Image.LANCZOS)  # Rand abschneiden statt verzerren
    pid = secrets.token_urlsafe(12)
    with _p_lock:
        _photos[pid] = {"dev": device, "img": to_data_url(img, quality=95), "w": w, "h": h}
        mine = [k for k, v in _photos.items() if v["dev"] == device]
        for k in [*mine[:-3], *list(_photos)[:-20]]:
            _photos.pop(k, None)
    return {"id": pid, "w": w, "h": h}


@api.post("/api/photo")
async def photo(request: Request):
    data = await request.body()
    return await run_in_threadpool(_add_photo, data, _token_key(request.cookies.get(COOKIE, "")))


def _use_photo(p: dict, ref: dict, device: str):
    """Auftrag auf Bild → Bild umstellen. Hires-Fix gibt es dort nicht (wie am PC)."""
    with _p_lock:
        ph = _photos.get(str(ref.get("id") or ""))
    if not ph or ph["dev"] != device:
        raise HTTPException(410, "Das Foto ist nicht mehr da. Bitte nochmal auswählen.")
    p.pop("hires", None)
    p.update(mode="img2img", init_image=ph["img"], width=ph["w"], height=ph["h"], strength=_num(ref.get("strength"), 0.05, 1, 0.55))


@api.post("/api/generate")
def generate(body: dict, request: Request):
    p = build_params(body, load_config())
    device = _token_key(request.cookies.get(COOKIE, ""))
    if isinstance(body.get("photo"), dict):
        _use_photo(p, body["photo"], device)
    p["_remote"] = device  # dieses Gerät bekommt die Meldung, wenn es fertig ist
    if ENGINE.waiting("_remote") >= MAX_WAITING:
        raise HTTPException(429, "Es warten schon genug Aufträge – bitte erst abwarten.")
    return {"job_id": ENGINE.submit(p)}


@api.get("/api/jobs/{job_id}")
def job(job_id: str, pv: str = ""):
    """Stand eines Auftrags. pv = Kennung der Zwischenvorschau, die das Handy schon hat (spart mobile Daten)."""
    j = None if ENGINE.chat_job(job_id) else ENGINE.get_job(job_id)
    if not j:
        raise HTTPException(404, "Auftrag unbekannt")
    _seen[job_id] = time.time()
    while len(_seen) > 100:
        _seen.pop(next(iter(_seen)), None)
    out = {k: j.get(k) for k in ("id", "status", "step", "total", "message", "error", "images", "queue_pos")}
    if j.get("preview"):
        out["pv"] = f"{zlib.crc32(j['preview'].encode()):08x}"
        if out["pv"] != pv:
            out["preview"] = j["preview"]
    return out


@api.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str):
    if ENGINE.chat_job(job_id):
        raise HTTPException(404, "Auftrag unbekannt")
    ENGINE.cancel(job_id)
    return {"ok": True}


@api.post("/api/keep")
def keep(body: dict):
    return _srv().keep_image({"url": str(body.get("url") or ""), "to": "gallery"})


@api.get("/api/gallery")
def gallery(offset: int = 0, limit: int = 60, q: str = "", fav: bool = False, album: str = ""):
    r = _srv().gallery_list(offset=max(0, offset), limit=max(1, min(limit, 90)), q=q, fav=fav, collection=album)
    return {"total": r["total"], "albums": [{"name": a["name"], "n": a["n"]} for a in r["albums"]],
            "items": [{k: i[k] for k in ("path", "fav", "nsfw", "w", "h", "day", "time")} for i in r["items"]]}


@api.get("/api/gallery/new")
def gallery_new(top: str = "", q: str = "", fav: bool = False, album: str = ""):
    """Was ist seit dem obersten Bild am Handy (top) dazugekommen? Meist eine winzige Antwort ohne Bilder.
    items = None: top ist nicht mehr da oder zu viel Neues → Liste neu laden."""
    r = gallery(0, 60, q, fav, album)
    n = next((i for i, x in enumerate(r["items"]) if x["path"] == top), None if top else len(r["items"]))
    return {"total": r["total"], "items": None if n is None else r["items"][:n]}


@api.post("/api/gallery/favorite")
def favorite(body: dict):
    path = str(body.get("path") or "")
    _image(path)  # nur vorhandene Bilder
    _srv().gallery_favorite({"paths": [path], "on": body.get("on") is True})
    return {"ok": True}


def _image(rel: str) -> Path:
    """Bild unter outputs: nur Bilddateien, keine versteckten Ordner; aus „_…“-Ordnern nur ungespeicherte Bilder."""
    srv = _srv()
    p = srv._inside(OUTPUT_DIR, rel)
    parts = p.relative_to(OUTPUT_DIR.resolve()).parts
    if p.suffix.lower() not in srv._IMAGE_EXT or any(x.startswith(".") for x in parts) \
            or any(x.startswith("_") and x != "_unsaved" for x in parts[:-1]) or not p.is_file():
        raise HTTPException(404, "Bild nicht (mehr) vorhanden")
    return p


@api.post("/api/albums")
def albums(body: dict):
    """Alben und welche der genannten Bilder (paths) darin liegen („in“: ihre Nummern). Mit name kommen die Bilder vorher
    in dieses Album (on) oder heraus, mit new darf es ein neues sein. Umbenennen und Löschen geht nur am PC."""
    from . import gallery as gal
    root, paths = OUTPUT_DIR.resolve(), body.get("paths")
    rels = []
    for x in paths[:300] if isinstance(paths, list) else []:
        try:
            rels.append(_image(str(x)).relative_to(root).as_posix())
        except (HTTPException, OSError):
            rels.append(None)  # inzwischen gelöscht
    if body.get("name") is not None:
        name, some = gal.clean_name(str(body["name"])[:200]), [r for r in rels if r and not r.startswith("_")]
        if not some:
            raise HTTPException(404, "Bild nicht in der Galerie")
        if body.get("new") is not True and not any(k == name or k.startswith(name + "/") for k in gal.state()["collections"]):
            raise HTTPException(404, "Album nicht (mehr) vorhanden")
        _srv().gallery_collection({"name": name, "add" if body.get("on") is True else "remove": some})
    cols = gal.state()["collections"]
    out = []
    for a in _srv().gallery_list(limit=0)["albums"]:
        have = set(cols.get(a["name"], ()))
        out.append({"name": a["name"], "n": a["n"], "cover": (a["cover"] or "").removeprefix("/thumb/"), "nsfw": a["cover_nsfw"],
                    "in": [i for i, r in enumerate(rels) if r in have]})
    return {"albums": out}


def _plain_png(data: bytes) -> bytes:
    """PNG ohne Textangaben (Prompt, Einstellungen); die Bilddaten bleiben unverändert."""
    out, i = [data[:8]], 8
    while i + 12 <= len(data):
        end = i + 12 + int.from_bytes(data[i:i + 4], "big")
        if data[i + 4:i + 8] not in (b"tEXt", b"zTXt", b"iTXt", b"eXIf"):
            out.append(data[i:end])
        i = end
    return b"".join(out)


@api.get("/api/share/{path:path}")
def share(path: str, info: bool = False):
    """Bilddatei zum Teilen. In den Bildern stecken unsichtbar Prompt und Einstellungen; die gehen nur mit info mit."""
    p, head = _image(path), {"Cache-Control": "private, no-store"}
    if info:
        return FileResponse(p, headers=head)
    data = p.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return Response(_plain_png(data), media_type="image/png", headers=head)
    buf = io.BytesIO()
    decode_image(base64.b64encode(data).decode()).save(buf, "JPEG", quality=95)
    return Response(buf.getvalue(), media_type="image/jpeg", headers=head)


@api.get("/api/gallery/info")
def info(path: str):
    """Einstellungen eines Bildes – zum Ansehen und Übernehmen."""
    r = _srv().gallery_info(_image(path).relative_to(OUTPUT_DIR.resolve()).as_posix())
    p = r.get("params") or (r.get("a1111") or {}).get("params") or {}
    ui = p.get("ui") if isinstance(p.get("ui"), dict) else {}
    out = {k: p.get(k) for k in ("prompt", "negative", "seed", "steps", "cfg", "sampler", "width", "height", "mode", "hires", "strength")}
    out["model"] = Path(str(p.get("checkpoint") or "")).stem
    out["loras"] = [{k: l.get(k) for k in ("name", "weight", "inserted", "variant", "withBody", "withOutfit")}
                    for l in p.get("loras") or [] if isinstance(l, dict)]
    out["ui"] = {k: ui.get(k) for k in ("prompt", "negative", "quality", "style")} if ui.get("prompt") is not None else None
    st = ui.get("pstate")
    if out["ui"] and isinstance(st, dict) and st.get("mode") == "struct" and isinstance(st.get("fields"), dict):
        out["ui"]["fields"] = st["fields"]
    return out


@api.get("/thumb/{path:path}")
def thumb(path: str):
    r = _srv().thumb(_image(path).relative_to(OUTPUT_DIR.resolve()).as_posix())
    r.headers["Cache-Control"] = "private, max-age=86400"
    return r


@api.get("/outputs/{path:path}")
def output(path: str):
    return FileResponse(_image(path), headers={"Cache-Control": "private, max-age=86400"})


@api.get("/api/loras")
def loras():
    """Installierte, passende LoRAs – nur, was die Auswahl am Handy zeigt (keine Ordnerpfade).
    fav = None: aus einem eingebundenen Ordner, lässt sich wie am PC nicht favorisieren."""
    return [{"name": l["name"], "title": l["title"], "fav": None if l["external"] else l["fav"], "added": l["added"], "preview": l["preview"],
             "kind": (l.get("activation") or {}).get("kind") or "", "vid": l.get("versionId"), "mb": l["size_mb"],
             "family": l.get("compat") or l.get("family") or "",
             "words": ", ".join([*l.get("trainedWords", []), *(l.get("activation") or {}).get("trigger", [])])[:300]}
            for l in _srv().local_loras(all=False)]


@api.post("/api/loras/favorite")
def lora_favorite(body: dict):
    return {"fav": _srv().lora_fav_set({"name": _own_lora(body), "on": body.get("on") is True})["fav"]}


def _own_lora(body: dict) -> str:
    """Name einer LoRA aus der Auswahl – keine anderen Dateien, nichts aus eingebundenen Ordnern."""
    name = str(body.get("name") or "")
    if not any(l["name"] == name and not l["external"] for l in _srv().local_loras(all=False)):
        raise HTTPException(404, "LoRA nicht gefunden")
    return name


# ------------------------------------------------------------------ LoRA-Browser und Löschen
# Am PC einzeln freigeschaltet. Geprüft wird bei jeder Anfrage, die Oberfläche blendet nur passend aus.
ALLOW = ("browser", "del_loras", "del_images", "chat")


def _allowed() -> dict:
    a = _cfg().get("allow")
    return {k: isinstance(a, dict) and a.get(k) is True for k in ALLOW}


def _need(key: str):
    def check():
        if not _allowed()[key]:
            raise HTTPException(403, "Am PC ausgeschaltet (Einstellungen → Handy).")
    return [Depends(check)]


api.include_router(chat_phone.router, dependencies=_need("chat"))  # nur die Wege aus „shared“ (chat/api.py)


_CATS = {"charakter": "character", "stil": "style", "kleidung": "clothing", "pose": "poses", "sonstiges": "concept", "ort": "background"}
_SORTS = ("Relevance", "Most Downloaded", "Highest Rated", "Newest")
_PERIODS = ("AllTime", "Year", "Month", "Week", "Day")
_models: dict[tuple[int, bool], dict] = {}  # zuletzt gezeigte Modelle (Nummer, 18+): die Detailansicht fragt Civitai dann nicht nochmal


def _adult(v) -> bool:
    """Umschalter „Normal / 18+“ am Handy. Ohne Angabe gilt die Einstellung vom PC."""
    return v if isinstance(v, bool) else bool(load_config().get("show_nsfw"))


def _still(img: dict, key: str = "url") -> dict:
    """Bild für die Handy-Seite. Videos als Standbild, das spart mobile Daten."""
    from . import downloads
    return {"url": downloads._still(img[key]), "n": (img["nsfwLevel"] or 1) > 1}


def _plain(text: str) -> str:
    """Beschreibung von Civitai ohne HTML."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    s = re.sub(r"(?i)<li\b[^>]*>", "• ", re.sub(r"(?i)<(br|/p|/h\d|/li|/div)\b[^>]*>", "\n", s))
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    return re.sub(r"\s*\n\s*\n\s*", "\n\n", s).strip()[:4000]


def _model(mid, adult: bool) -> dict:
    """Modell von Civitai (nur WAI-taugliche Versionen), mit aktuellem „installiert“."""
    from . import civitai, marks
    mid = _num(mid, 0, 2 ** 53, 0, int)
    m = _models.get((mid, adult))
    if not m:
        try:
            m = _srv().civitai_model(mid, nsfw=adult)
        except HTTPException:  # dort gelöscht oder gerade nicht erreichbar: gemerkter Stand
            m = marks.get(mid)
            if not m or m.get("_video"):
                raise
            m = _shown(m, adult)
    have = civitai.installed_version_ids()
    return {**m, "versions": [{**v, "installed": v["id"] in have} for v in m["versions"]]}


def _stats(m: dict) -> dict:
    return {"id": m["id"], "name": m["name"], "creator": m["creator"], "downs": m["stats"]["downloadCount"], "likes": m["stats"]["thumbsUpCount"]}


def _shown(m: dict, adult: bool) -> dict:
    """Gemerkte LoRA, bei „Normal“ ohne 18+-Bilder (gemerkt wurde sie vielleicht unter „18+“)."""
    if adult:
        return m
    return {**m, "versions": [{**v, "images": [i for i in v["images"] if (i["nsfwLevel"] or 1) <= 1]} for v in m["versions"]]}


def _card(m: dict, installed: bool, marked: bool) -> dict:
    img = next((i for v in m["versions"] for i in v["images"]), None)
    return {**_stats(m), "installed": installed, "marked": marked, "img": _still(img) if img else None,
            "vid": m["versions"][0]["id"], "paid": m["versions"][0].get("paid")}


@api.get("/api/browser", dependencies=_need("browser"))
def browser_search(q: str = "", sort: str = "", period: str = "", cat: str = "", creator: str = "", cursor: str = "", nsfw: bool | None = None,
                   pay: str = ""):
    from . import marks
    adult = _adult(nsfw)
    r = _srv().civitai_loras(q.strip()[:200], sort if sort in _SORTS else _SORTS[0], period if period in _PERIODS else _PERIODS[0],
                             cursor[:500] or None, _CATS.get(cat, ""), creator[:100], nsfw=adult, pay=pay if pay in ("free", "paid") else "")
    if not cursor:
        _models.clear()
    _models.update(((m["id"], adult), m) for m in r["items"])
    marked = marks.ids()
    return {"items": [_card(m, any(v["installed"] for v in m["versions"]), m["id"] in marked) for m in r["items"]], "next": r["nextCursor"], "creators": [f["name"] for f in load_config().get("fav_creators") or []]}


@api.get("/api/browser/prices", dependencies=_need("browser"))
def browser_prices(ids: str = "", fresh: bool = False):
    return _srv().civitai_prices(ids[:2000], fresh)


@api.get("/api/browser/buzz", dependencies=_need("browser"))
def browser_buzz():
    """Nur der Kontostand. Den Zugang zu Civitai selbst bekommt das Handy nie."""
    return _srv().civitai_buzz()


@api.get("/api/browser/marks", dependencies=_need("browser"))
def browser_marks(nsfw: bool | None = None):
    """Dieselbe Merkliste wie am PC, ohne Video-LoRAs."""
    from . import civitai, marks
    have, adult = civitai.installed_version_ids(), _adult(nsfw)
    return {"items": [_card(_shown(m, adult), any(v["id"] in have for v in m["versions"]), True) for m in marks.load() if not m.get("_video")]}


@api.post("/api/browser/mark", dependencies=_need("browser"))
def browser_mark(body: dict):
    """Merken oder entfernen. Das Handy nennt nur die Nummer, die Daten kommen von Civitai."""
    from . import marks
    mid, on = _num(body.get("model"), 0, 2 ** 53, 0, int), body.get("on") is True
    try:
        marks.add(_model(mid, _adult(body.get("nsfw")))) if on else marks.remove(mid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"on": on}


@api.get("/api/browser/model", dependencies=_need("browser"))
def browser_model(id: int, nsfw: bool | None = None):
    from . import civitai, marks
    m = _model(id, _adult(nsfw))
    return {**_stats(m), "marked": m["id"] in marks.ids(), "url": f"{civitai._base(load_config())}/models/{m['id']}", "versions": [
        {"id": v["id"], "name": v["name"], "base": v["baseModel"], "mb": round((v["file"]["sizeKB"] or 0) / 1024), "installed": v["installed"], "paid": v.get("paid"),
         "words": [str(w)[:300] for w in v["trainedWords"][:30]], "desc": _plain(v["description"] or m["description"]),
         "imgs": [_still(i, "full") for i in v["images"][:12]]} for v in m["versions"]]}


@api.post("/api/browser/download", dependencies=_need("browser"))
def browser_download(body: dict):
    """Das Handy nennt nur Modell und Version. Adresse und Dateiname kommen von Civitai, nie vom Handy."""
    from . import downloads
    m = _model(body.get("model"), _adult(body.get("nsfw")))
    v = next((v for v in m["versions"] if v["id"] == body.get("version")), None)
    if not v:
        raise HTTPException(404, "Version nicht gefunden.")
    if v["installed"]:
        raise HTTPException(409, "Diese LoRA ist schon installiert.")
    if sum(d["status"] not in downloads._FINISHED for d in downloads.list_downloads()) >= 10:
        raise HTTPException(429, "Es laufen schon genug Downloads. Bitte erst abwarten.")
    pics = sorted((i for i in v["images"] if i["type"] != "video"), key=lambda i: (i["nsfwLevel"] or 1) > 1)
    return {"id": downloads.start(v["file"]["downloadUrl"], v["file"]["name"], "lora", {
        "modelId": m["id"], "modelName": m["name"], "versionId": v["id"], "versionName": v["name"], "baseModel": v["baseModel"],
        "modelTags": m["tags"], "trainedWords": v["trainedWords"], "preview": pics[0]["url"] if pics else None, "creator": m["creator"]})}


@api.get("/api/browser/downloads", dependencies=_need("browser"))
def browser_downloads():
    from . import downloads
    return [{"id": d["id"], "vid": d["versionId"], "title": d["title"] or d["name"], "status": d["status"], "speed": d["speed"], "error": d["error"],
             "pct": round(100 * d["done"] / d["total"]) if d["total"] else 0, "run": d["status"] not in downloads._FINISHED}
            for d in downloads.list_downloads() if d["kind"] == "lora"]


@api.post("/api/browser/cancel", dependencies=_need("browser"))
def browser_cancel(body: dict):
    from . import downloads
    d = downloads.get(str(body.get("id") or ""))
    if d and d["kind"] == "lora":
        downloads.cancel(d["id"])
    return {"ok": True}


@api.post("/api/loras/delete", dependencies=_need("del_loras"))
def lora_delete(body: dict):
    """LoRA samt Infos und Vorschau in den Papierkorb des PCs."""
    from . import lora_info, models
    srv = _srv()
    p = models.find_lora(_own_lora(body))
    if not p or srv.LORA_DIR.resolve() not in p.resolve().parents:
        raise HTTPException(404, "LoRA nicht gefunden")
    try:
        for f in (p, p.with_suffix(".civitai.json"), p.with_suffix(".preview.jpg")):
            if f.is_file() and not srv._to_recycle_bin(f):
                f.unlink()
    except OSError:
        raise HTTPException(409, "Die Datei wird gerade benutzt. Bitte später nochmal probieren.")
    finally:
        lora_info.touch()
    return {"ok": True}


@api.post("/api/gallery/delete", dependencies=_need("del_images"))
def gallery_delete(body: dict):
    """Bilder der Galerie in den Papierkorb des PCs. Antwort: was wirklich weg ist."""
    paths = body.get("paths")
    gone = []
    for rel in [str(x) for x in paths[:100]] if isinstance(paths, list) else []:
        try:
            _image(rel)
            _srv().gallery_delete(rel)
            gone.append(rel)
        except (HTTPException, OSError) as e:
            print("Handy, Bild löschen:", getattr(e, "detail", e))
    return {"deleted": gone}


@api.get("/api/tags")
def tag_search(q: str = "", loras: str = ""):
    """Vorschläge beim Tippen – dieselben wie am PC."""
    return _srv().tag_search(q[:100], loras=loras[:6000])


@api.post("/api/tags/german")
def tags_german(body: dict):
    """Deutsche Bedeutung der Tags für die Zeile unter dem Prompt (nur Wörterbuch, das Übersetzungsmodell bleibt aus)."""
    tags = body.get("tags")
    return _srv().translate_german({"tags": [str(t)[:200] for t in tags[:400]] if isinstance(tags, list) else []})


@api.get("/api/tags/characters")
def tag_characters():
    return JSONResponse(list(_srv().tag_characters()), headers={"Cache-Control": "private, max-age=86400"})  # 55 KB: einmal am Tag reicht


@api.post("/api/tags/categories")
def tag_categories(body: dict):
    tags = body.get("tags")
    return _srv().tag_categories({"tags": [str(t)[:200] for t in tags[:400]] if isinstance(tags, list) else []})


@api.get("/api/loras/activation")
def activation(name: str):
    """Tags einer LoRA wie am PC: Trigger, Aussehen/Kleidung (core) und Varianten. Was davon in den Prompt kommt,
    entscheidet die Seite."""
    r = _srv().lora_activation(name)
    a = r.get("activation") or {}
    return {"act": {"kind": a.get("kind") or "", "trigger": a.get("trigger") or [], "core": a.get("core") or [],
                    "variants": [{"name": v.get("name") or "", "trigger": v.get("trigger") or [], "tags": v.get("tags") or []}
                                 for v in a.get("variants") or []]},
            "weight": (r.get("hints") or {}).get("weight")}


@api.get("/lora-preview/{name:path}")
def lora_preview(name: str, v: str | None = None, big: bool = False):
    r = _srv().lora_preview(name, v, 800 if big else 320)
    r.headers["Cache-Control"] = "private, max-age=604800"
    return r


# ------------------------------------------------------------------ Meldungen aufs Handy
_seen: dict[str, float] = {}  # Auftrag -> wann das Handy zuletzt nachgefragt hat (App offen?)


def _subs() -> dict[str, dict]:
    """Geräte mit eingeschalteten Meldungen: {Sitzung: {endpoint, p256dh, auth, images, pc, chat, quiet}}"""
    p = _cfg().get("push")
    return {k: v for k, v in p.items() if isinstance(v, dict)} if isinstance(p, dict) else {}


def _push_key() -> str:
    """Schlüssel, mit dem sich dieser PC beim Push-Dienst ausweist (einmal erzeugt, bleibt gleich)."""
    with _s_lock:
        k = _cfg().get("vapid")
        if not k:
            k = webpush.new_key()
            _save(vapid=k)
    return k


def _push(sessions: list[str], title: str, body: str, tag: str, **more) -> str | None:
    """An diese Geräte melden. Rückgabe: letzter Fehler oder None."""
    err = None
    for k in sessions:
        sub = _subs().get(k)
        if not sub:
            continue
        try:
            webpush.send(sub, {"title": title, "body": body[:300], "tag": tag, **more}, _push_key())
        except webpush.Gone:
            err = "Das Handy nimmt keine Meldungen mehr an – bitte dort neu einschalten."
            with _s_lock:
                _save(push={x: v for x, v in _subs().items() if x != k})
        except Exception as e:  # noqa: BLE001 – kein Internet, Dienst gestört …
            err = str(e)
            print("Meldung aufs Handy:", e)
    return err


def job_finished(job: dict, started: float):
    """Auftrag vom Handy ist durch: melden, außer die App ist dort noch offen und hat das Ergebnis selbst abgeholt."""
    session, end = (job.get("params") or {}).get("_remote"), time.time()
    if job.get("status") not in ("fertig", "fehler") or _subs().get(session, {"images": False}).get("images") is False:
        return

    def run():
        time.sleep(3)
        if _seen.get(job["id"], 0) > end:
            return
        n = len(job.get("images") or [])
        if job["status"] == "fertig":
            _push([session], "Dein Bild ist fertig" if n == 1 else f"{n} Bilder sind fertig",
                  f"Hat {round(end - started)} Sekunden gedauert.", "bild")
        else:
            _push([session], "Bild fehlgeschlagen", str(job.get("error") or "Unbekannter Fehler").strip().splitlines()[0], "bild")
    threading.Thread(target=run, daemon=True).start()


def pc_finished(title: str, body: str):
    """Etwas am PC Gestartetes ist fertig: an Geräte, die das wollen (läuft schon in einem eigenen Thread)."""
    _push([k for k, v in _subs().items() if v.get("pc")], f"PC: {title}", body, "pc")


@api.get("/api/push")
def push_state(request: Request):
    sub = _subs().get(_token_key(request.cookies.get(COOKIE, "")))
    try:
        key = webpush.public_key(_push_key())
    except ImportError:
        raise HTTPException(503, "Am PC fehlt ein Paket. Dort im Update-Center die Pakete installieren.")
    return {"key": key, "on": bool(sub), "pc": bool(sub and sub.get("pc")), **chat_phone.wishes({}, sub or {})}


@api.post("/api/push")
def push_on(body: dict, request: Request):
    s = body.get("sub") if isinstance(body.get("sub"), dict) else {}
    keys = s.get("keys") if isinstance(s.get("keys"), dict) else {}
    sub = {"endpoint": str(s.get("endpoint") or ""), "p256dh": str(keys.get("p256dh") or ""),
           "auth": str(keys.get("auth") or ""), "pc": body.get("pc") is True}
    if not webpush.allowed(sub["endpoint"]):
        raise HTTPException(400, "Der Push-Dienst dieses Browsers wird nicht unterstützt.")
    try:
        webpush.check_keys(sub["p256dh"], sub["auth"])
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Ungültige Anmeldung für Meldungen.")
    me = _token_key(request.cookies.get(COOKIE, ""))
    sub |= chat_phone.wishes(body, _subs().get(me) or {})
    with _s_lock:  # dasselbe Gerät nach neuer Anmeldung: alten Eintrag ersetzen, sonst käme alles doppelt
        _save(push={**{k: v for k, v in _subs().items() if v.get("endpoint") != sub["endpoint"]}, me: sub})
    return {"ok": True}


@api.post("/api/push/off")
def push_off(request: Request):
    me = _token_key(request.cookies.get(COOKIE, ""))
    with _s_lock:
        _save(push={k: v for k, v in _subs().items() if k != me})
    return {"ok": True}


@api.post("/api/push/test")
def push_test(request: Request):
    me = _token_key(request.cookies.get(COOKIE, ""))
    err = _push([me], "WAI Studio", "So sieht eine Meldung aus.", "test") if me in _subs() else "Meldungen sind aus."
    if err:
        raise HTTPException(502, err)
    return {"ok": True}


# ------------------------------------------------------------------ Netzwerk: wo ist der PC erreichbar?
def _tailscale_exe() -> str | None:
    exe = shutil.which("tailscale")
    if exe:
        return exe
    for p in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
              Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")):
        if p.is_file():
            return str(p)
    return None


def _tailscale() -> tuple[str | None, str]:
    """(Adresse dieses PCs in Tailscale, Zustand: ok | off | missing)."""
    if not _tailscale_exe():
        return None, "missing"
    try:
        ip = ipaddress.ip_address(_ts("ip", "-4").split()[0])
        if ip in ipaddress.ip_network("100.64.0.0/10"):
            return str(ip), "ok"
    except Exception:  # noqa: BLE001 – nicht verbunden, abgemeldet, Dienst aus
        pass
    return None, "off"


def _ts(*args: str, timeout: float = 8) -> str:
    """Tailscale-Befehl ausführen. RuntimeError mit der Meldung von Tailscale, wenn er scheitert."""
    p = subprocess.Popen([_tailscale_exe() or "tailscale", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        o, e = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:  # „serve“ wartet z. B., bis man es auf der angezeigten Seite freischaltet
        p.kill()
        o, e = p.communicate()
        p.returncode = p.returncode or 1
    o, e = o.decode("utf-8", "replace"), e.decode("utf-8", "replace")
    if p.returncode:
        raise RuntimeError(" ".join((e.strip() or o.strip() or "Keine Antwort von Tailscale").split())[:300])
    return o


# ---- HTTPS über „tailscale serve“
def _serve_port(cfg: dict, name: str) -> int | None:
    """Port, auf dem Tailscale schon genau diese App weiterleitet."""
    for hp, w in (cfg.get("Web") or {}).items():
        host, _, port = hp.rpartition(":")
        if host == name and {k: v.get("Proxy") for k, v in (w.get("Handlers") or {}).items()} == {"/": f"http://127.0.0.1:{PORT}"}:
            return int(port)
    return None


def _serve_on(ip: str) -> str:
    """HTTPS-Adresse einrichten (oder die vorhandene nehmen) und prüfen. Andere „serve“-Einträge bleiben unberührt."""
    st = json.loads(_ts("status", "--json"))
    name = str((st.get("Self") or {}).get("DNSName") or "").rstrip(".")
    if not name or name not in (st.get("CertDomains") or []):
        raise RuntimeError("HTTPS ist in deinem Tailscale-Konto noch aus. Auf login.tailscale.com unter „DNS“ "
                           "erst „MagicDNS“ und dann „HTTPS Certificates“ einschalten.")
    cfg = json.loads(_ts("serve", "status", "--json") or "{}")
    port = _serve_port(cfg, name)
    if port is None:
        used = {int(p) for p in cfg.get("TCP") or {}}
        port = next((p for p in (443, 8443, 10443) if p not in used), None)
        if port is None:
            raise RuntimeError("In Tailscale sind alle möglichen HTTPS-Ports schon belegt (tailscale serve status).")
        _ts("serve", "--bg", f"--https={port}", f"http://127.0.0.1:{PORT}", timeout=20)
        if _serve_port(json.loads(_ts("serve", "status", "--json") or "{}"), name) != port:
            raise RuntimeError("Tailscale hat die Adresse nicht eingerichtet.")
    _check_https(ip, port, name)
    return f"https://{name}" + ("" if port == 443 else f":{port}")


def _check_https(ip: str, port: int, name: str):
    """Einmal verbinden: holt beim ersten Mal das Zertifikat (dauert ein paar Sekunden) und prüft es."""
    import ssl
    import certifi
    err = None
    for _ in range(3):
        try:
            with socket.create_connection((ip, port), 10) as s:
                s.settimeout(45)
                ssl.create_default_context(cafile=certifi.where()).wrap_socket(s, server_hostname=name).close()
            return
        except OSError as e:  # auch ssl.SSLError
            err = e
            time.sleep(2)
    raise RuntimeError(f"Die HTTPS-Adresse antwortet noch nicht ({err}).")


def _serve_off():
    """Nur den eigenen Eintrag entfernen."""
    name = str((json.loads(_ts("status", "--json")).get("Self") or {}).get("DNSName") or "").rstrip(".")
    port = _serve_port(json.loads(_ts("serve", "status", "--json") or "{}"), name)
    if port:
        _ts("serve", f"--https={port}", "off")


_https_try = 0.0


def _sync_https():
    """Nur im Hintergrund-Thread: HTTPS-Adresse einrichten oder wegräumen."""
    global _https_try
    c = _cfg()
    if not (c.get("on") and c.get("pw") and c.get("https")):
        if c.get("served"):
            try:
                _serve_off()
                _save(served=False)
            except Exception as e:  # noqa: BLE001
                print("Handy-Zugang, HTTPS abschalten:", e)
        _net.update(https_url=None, https_error=None)
        return
    ip = _net["ts"]
    if not ip or not _listener:
        _net["https_url"], _https_try = None, 0.0  # sobald Tailscale wieder da ist, gleich neu prüfen
        return
    if time.time() - _https_try < 600:  # eingerichtet oder fehlgeschlagen: alle 10 Minuten nachsehen
        return
    _https_try = time.time()
    try:
        if not c.get("served"):
            _save(served=True)
        _net.update(https_url=_serve_on(ip), https_error=None)
    except Exception as e:  # noqa: BLE001
        _net.update(https_url=None, https_error=str(e))
        print("Handy-Zugang, HTTPS:", e)


def _lan_ip() -> str | None:
    """Adresse dieses PCs im Heimnetz. Der UDP-„Verbindungsaufbau“ schickt nichts, er fragt nur nach dem Weg."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        return ip if ipaddress.ip_address(ip).is_private and not ip.startswith("127.") else None
    except OSError:
        return None


# ------------------------------------------------------------------ Server starten und am Laufen halten
class _Listener:
    def __init__(self, hosts: list[str]):
        import uvicorn
        self.hosts = hosts
        self.socks = []
        try:
            for h in hosts:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.socks.append(s)
                if sys.platform == "win32":  # kein anderes Programm darf sich auf denselben Port setzen
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((h, PORT))
        except OSError:
            self._close()
            raise
        # proxy_headers aus: sonst ließe sich die Absender-Adresse (Anmeldesperre) per Kopfzeile fälschen
        self.server = uvicorn.Server(uvicorn.Config(_Gate(api), log_level="warning", access_log=False, lifespan="off",
                                                    proxy_headers=False, server_header=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": self.socks}, daemon=True)
        self.thread.start()
        end = time.time() + 8
        while not self.server.started and self.thread.is_alive() and time.time() < end:
            time.sleep(0.05)
        if not self.server.started:
            self.stop()
            raise OSError("Server startet nicht")

    def _close(self):
        for s in self.socks:
            s.close()

    def stop(self):
        self.server.should_exit = self.server.force_exit = True
        self.thread.join(5)
        self._close()

    def alive(self) -> bool:
        """Antwortet jede Adresse noch? (Tailscale getrennt, neue Adresse, Ruhezustand …)"""
        if not self.thread.is_alive():
            return False
        for h in self.hosts:
            try:
                socket.create_connection(("127.0.0.1" if h == "0.0.0.0" else h, PORT), 2).close()
            except OSError:
                return False
        return True


_net_lock = threading.Lock()
_listener: _Listener | None = None
_net = {"ts": None, "ts_state": "", "error": None, "https_url": None, "https_error": None}
_wake = threading.Event()
_watcher: threading.Thread | None = None


def sync():
    """Server so starten oder beenden, wie es die Einstellungen verlangen."""
    global _listener
    with _net_lock:
        c = _cfg()
        if not (c.get("on") and c.get("pw")):
            if _listener:
                _listener.stop()
            _listener, _net["error"] = None, None
            return
        if _listener and _net["ts"] and _listener.hosts == _hosts(c) and _listener.alive():
            return
        _net["ts"], _net["ts_state"] = _tailscale()
        hosts = _hosts(c)
        if _listener and _listener.hosts == hosts and _listener.alive():
            return
        if _listener:
            _listener.stop()
            _listener = None
        try:
            _listener, _net["error"] = _Listener(hosts), None
        except OSError as e:
            _net["error"] = f"Port {PORT} ist belegt oder gesperrt – läuft WAI Studio zweimal? ({e.strerror or e})"
            print("Handy-Zugang:", _net["error"])


def _hosts(c: dict) -> list[str]:
    return ["0.0.0.0"] if c.get("lan") else ["127.0.0.1", *([_net["ts"]] if _net["ts"] else [])]


def _watch():
    while True:
        _wake.wait(30)
        _wake.clear()
        try:
            sync()
            _sync_https()
        except Exception as e:  # noqa: BLE001
            print("Handy-Zugang:", e)


def start():
    """Beim Programmstart: nur etwas tun, wenn der Zugang eingeschaltet ist."""
    global _watcher
    if _watcher or not _cfg().get("on"):
        return
    _watcher = threading.Thread(target=_watch, daemon=True)
    _wake.set()
    _watcher.start()


# ------------------------------------------------------------------ für die Einstellungen am PC
def info_pc() -> dict:
    """Zustand für die Einstellungen – ohne Passwort-Hash und Sitzungen."""
    c = _cfg()
    with _net_lock:
        running = _listener is not None and _listener.thread.is_alive()
        ts, ts_state, error = _net["ts"], _net["ts_state"], _net["error"]
    if not ts_state:
        ts, ts_state = _tailscale()
    lan = _lan_ip() if c.get("lan") else None
    with _s_lock:
        devices = len(_load_sessions())
    return {"on": bool(c.get("on")), "allow": _allowed(), "lan": bool(c.get("lan")), "has_password": bool(c.get("pw")), "running": running,
            "https": bool(c.get("https")), "https_url": _net["https_url"], "https_error": _net["https_error"],
            "error": error, "tailscale": ts_state, "devices": devices, "min_password": MIN_PASSWORD,
            "ts_url": f"http://{ts}:{PORT}" if ts else None, "lan_url": f"http://{lan}:{PORT}" if lan else None}


def configure(body: dict) -> dict:
    if body.get("password") is not None:
        set_password(str(body["password"]))
    if body.get("on") is True and not _cfg().get("pw"):
        raise ValueError("Bitte zuerst ein Passwort festlegen.")
    global _https_try
    _save(**{k: body[k] for k in ("on", "lan", "https") if isinstance(body.get(k), bool)})
    if isinstance(body.get("allow"), dict):
        _save(allow={**_allowed(), **{k: v for k, v in body["allow"].items() if k in ALLOW and isinstance(v, bool)}})
    if body.keys() & {"on", "https"}:
        _https_try = 0.0
        _net.update(https_url=None, https_error=None)
    sync()
    start()
    _wake.set()
    return info_pc()


def qr_png(url: str) -> bytes:
    import cv2
    import numpy as np
    qr = cv2.QRCodeEncoder_create().encode(url)
    qr = np.pad(qr, 4, constant_values=255)
    return cv2.imencode(".png", cv2.resize(qr, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST))[1].tobytes()
