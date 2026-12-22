"""WAI Studio auf dem Handy: eigener, kleiner Webserver mit Passwort (Oberfläche: web/mobile).

Der normale Server bleibt nur auf diesem PC erreichbar. Hier läuft ein zweiter mit eigener, kurzer Liste von
Funktionen: generieren, Fortschritt, Galerie ansehen, LoRAs auswählen. Löschen, Einstellungen, Ordner, Downloads und
gespeicherte Zugänge gibt es auf diesem Weg gar nicht.

Erreichbar ist er über Tailscale (verschlüsselt, auch von unterwegs) und auf Wunsch zusätzlich im Heimnetz."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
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

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import config as config_mod
from .config import OUTPUT_DIR, WEB_DIR, app_version, load_config
from .engine import ENGINE, SAMPLERS

PORT = 7870
MIN_PASSWORD = 8
SESSION_DAYS = 180
MAX_SESSIONS = 10
MAX_BODY = 64 * 1024   # die Handy-Seite schickt nur kurze Texte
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


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def _new_session() -> str:
    token = secrets.token_urlsafe(32)
    with _s_lock:
        s = _load_sessions()
        s[_token_key(token)] = time.time()
        for k in sorted(s, key=s.get)[:-MAX_SESSIONS]:  # älteste Geräte zuerst abmelden
            del s[k]
        _save(sessions=dict(s))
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
            _save(sessions=dict(s))


def logout_all():
    global _sessions
    with _s_lock:
        _sessions = {}
        _save(sessions={})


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
         "/manifest.json": "mobile/manifest.json", "/icon.png": "icon-512.png"}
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
               (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                            b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'")]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        h = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}

        async def send_safe(msg):
            if msg["type"] == "http.response.start":
                msg = {**msg, "headers": [*msg.get("headers", []), *self.HEADERS]}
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
            if int(h["content-length"]) > MAX_BODY:
                return 413, "Anfrage zu groß."
        if scope["path"] not in _PUBLIC and not _session_ok(_cookie(h.get("cookie", ""))):
            return 401, "Bitte anmelden."
        return None


def _page(file: str):
    return lambda: FileResponse(WEB_DIR / file, headers={"Cache-Control": "no-cache"})


for _url, _file in _PAGE.items():
    api.add_api_route(_url, _page(_file), methods=["GET"])


@api.exception_handler(Exception)
async def _any_error(request: Request, exc: Exception):
    return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=500)


@api.post("/api/login")
def login(body: dict, request: Request):
    client = request.client.host if request.client else "?"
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
    r.set_cookie(COOKIE, _new_session(), max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict", path="/")
    return r


@api.post("/api/logout")
def logout(request: Request):
    _end_session(request.cookies.get(COOKIE, ""))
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
        jobs = [j for j in ENGINE.jobs.values() if j.get("status") in ("wartet", "läuft") and not j.get("cancel")]
    return {"version": app_version(), "model": Path(ENGINE.ckpt_name or cfg.get("checkpoint") or "").stem,
            "samplers": SAMPLERS, "styles": [s.get("name", "") for s in cfg.get("styles") or []],
            "negative": cfg.get("default_negative") or "",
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
        loras.append({"name": name, "weight": _num(l.get("weight"), -2, 3, 0.8), **({"inserted": ins} if ins else {})})
    if not user and not loras:
        raise HTTPException(400, "Bitte einen Prompt eingeben.")
    w, h = (_num(body.get(k), 512, 1536, d, int) // 64 * 64 for k, d in (("width", 832), ("height", 1216)))
    if w * h > 1_700_000:
        raise HTTPException(400, "Bildgröße ist zu groß.")
    pos = [cfg.get("default_positive") if quality else "", (style or {}).get("positive"), user]
    return {"mode": "txt2img", "prompt": ", ".join(x for x in pos if x),
            "negative": ", ".join(x for x in (neg, (style or {}).get("negative")) if x),
            "sampler": body.get("sampler") if body.get("sampler") in SAMPLERS else SAMPLERS[0],
            "steps": _num(body.get("steps"), 1, 60, 28, int), "cfg": _num(body.get("cfg"), 1, 20, 6.0),
            "width": w, "height": h, "seed": _num(body.get("seed"), -1, 2 ** 32 - 1, -1, int),
            "batch": _num(body.get("batch"), 1, 4, 1, int), "loras": loras,
            "ui": {"prompt": user, "negative": neg, "quality": quality, "style": str(si) if style else ""},
            "_remote": True}  # vom Handy: keine Benachrichtigung am PC (steht nicht in den Bild-Infos)


@api.post("/api/generate")
def generate(body: dict):
    p = build_params(body, load_config())
    if ENGINE.waiting("_remote") >= MAX_WAITING:
        raise HTTPException(429, "Es warten schon genug Aufträge – bitte erst abwarten.")
    return {"job_id": ENGINE.submit(p)}


@api.get("/api/jobs/{job_id}")
def job(job_id: str, pv: str = ""):
    """Stand eines Auftrags. pv = Kennung der Zwischenvorschau, die das Handy schon hat (spart mobile Daten)."""
    j = ENGINE.get_job(job_id)
    if not j:
        raise HTTPException(404, "Auftrag unbekannt")
    out = {k: j.get(k) for k in ("id", "status", "step", "total", "message", "error", "images", "queue_pos")}
    if j.get("preview"):
        out["pv"] = f"{zlib.crc32(j['preview'].encode()):08x}"
        if out["pv"] != pv:
            out["preview"] = j["preview"]
    return out


@api.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str):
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


@api.get("/api/gallery/info")
def info(path: str):
    """Einstellungen eines Bildes – zum Ansehen und Übernehmen."""
    r = _srv().gallery_info(_image(path).relative_to(OUTPUT_DIR.resolve()).as_posix())
    p = r.get("params") or (r.get("a1111") or {}).get("params") or {}
    ui = p.get("ui") if isinstance(p.get("ui"), dict) else {}
    out = {k: p.get(k) for k in ("prompt", "negative", "seed", "steps", "cfg", "sampler", "width", "height", "mode")}
    out["model"] = Path(str(p.get("checkpoint") or "")).stem
    out["loras"] = [{k: l.get(k) for k in ("name", "weight", "inserted")} for l in p.get("loras") or [] if isinstance(l, dict)]
    out["ui"] = {k: ui.get(k) for k in ("prompt", "negative", "quality", "style")} if ui.get("prompt") is not None else None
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
    """Installierte, passende LoRAs – nur, was die Auswahl am Handy zeigt (keine Ordnerpfade)."""
    return [{"name": l["name"], "title": l["title"], "fav": l["fav"], "added": l["added"], "preview": l["preview"],
             "kind": (l.get("activation") or {}).get("kind") or "",
             "family": l.get("compat") or l.get("family") or "",
             "words": " ".join([*l.get("trainedWords", []), *(l.get("activation") or {}).get("trigger", [])])[:300]}
            for l in _srv().local_loras(all=False)]


@api.get("/api/loras/activation")
def activation(name: str):
    """Tags, die beim Hinzufügen in den Prompt kommen: Trigger, bei Figuren und Kleidung auch das Aussehen."""
    r = _srv().lora_activation(name)
    a = r.get("activation") or {}
    v = (a.get("variants") or [None])[0] or {}
    tags = [*a.get("trigger", []), *v.get("trigger", [])]
    if a.get("kind") in ("charakter", "kleidung"):
        tags += [*a.get("core", []), *v.get("tags", [])]
    return {"tags": [re.sub(r"(?<!\\)([()])", r"\\\1", t) for t in dict.fromkeys(tags)],
            "weight": (r.get("hints") or {}).get("weight")}


@api.get("/lora-preview/{name:path}")
def lora_preview(name: str, v: str | None = None):
    r = _srv().lora_preview(name, v, 320)
    r.headers["Cache-Control"] = "private, max-age=604800"
    return r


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
    exe = _tailscale_exe()
    if not exe:
        return None, "missing"
    try:
        r = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=8,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ip = ipaddress.ip_address(r.stdout.split()[0])
        if r.returncode == 0 and ip in ipaddress.ip_network("100.64.0.0/10"):
            return str(ip), "ok"
    except Exception:  # noqa: BLE001 – nicht verbunden, abgemeldet, Dienst aus
        pass
    return None, "off"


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
_net = {"ts": None, "ts_state": "", "error": None}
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
    return {"on": bool(c.get("on")), "lan": bool(c.get("lan")), "has_password": bool(c.get("pw")), "running": running,
            "error": error, "tailscale": ts_state, "devices": devices, "min_password": MIN_PASSWORD,
            "ts_url": f"http://{ts}:{PORT}" if ts else None, "lan_url": f"http://{lan}:{PORT}" if lan else None}


def configure(body: dict) -> dict:
    if body.get("password") is not None:
        set_password(str(body["password"]))
    if body.get("on") is True and not _cfg().get("pw"):
        raise ValueError("Bitte zuerst ein Passwort festlegen.")
    _save(**{k: body[k] for k in ("on", "lan") if isinstance(body.get(k), bool)})
    sync()
    start()
    return info_pc()


def qr_png(url: str) -> bytes:
    import cv2
    import numpy as np
    qr = cv2.QRCodeEncoder_create().encode(url)
    qr = np.pad(qr, 4, constant_values=255)
    return cv2.imencode(".png", cv2.resize(qr, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST))[1].tobytes()
