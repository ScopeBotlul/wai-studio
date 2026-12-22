"""Hintergrund-Downloads (LoRAs, Checkpoints) mit Fortschrittsanzeige."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests

from .config import CHECKPOINT_DIR, LORA_DIR, load_config

_downloads: dict[str, dict] = {}
_dests: dict[str, Path] = {}  # id -> Zieldatei (nicht in der Liste fürs Frontend, Path ist kein JSON)
_lock = threading.Lock()
_FINISHED = ("fertig", "fehler", "abgebrochen")


def _safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "download.safetensors"


def list_downloads() -> list[dict]:
    with _lock:
        return [dict(d) for d in _downloads.values()]


def get(dl_id: str) -> dict | None:
    with _lock:
        d = _downloads.get(dl_id)
        return dict(d) if d else None


def active() -> bool:
    with _lock:
        return any(d["status"] not in _FINISHED for d in _downloads.values())


def cancel(dl_id: str):
    with _lock:
        if dl_id in _downloads:
            _downloads[dl_id]["cancel"] = True


def clear_finished():
    with _lock:
        busy = {_dests.get(k) for k, d in _downloads.items() if d["status"] not in _FINISHED}
        for k in [k for k, d in _downloads.items() if d["status"] in _FINISHED]:
            dest = _dests.pop(k, None)
            if dest and dest not in busy and _downloads[k]["status"] != "fertig":
                # Weggeräumt → Teil-Download wird nicht mehr fortgesetzt
                dest.with_suffix(dest.suffix + ".part").unlink(missing_ok=True)
            del _downloads[k]


def _installed_version(dest: Path):
    try:
        return json.loads(dest.with_suffix(".civitai.json").read_text(encoding="utf-8")).get("versionId")
    except Exception:
        return None


def _same(a, b) -> bool:
    return a is not None and b is not None and str(a) == str(b)


def start(url: str, filename: str, kind: str, meta: dict | None = None) -> str:
    """Startet einen Download und liefert die ID. Läuft derselbe schon, kommt dessen ID zurück. Gibt es die Datei
    schon von einem anderen Modell, bekommt die neue einen eigenen Namen (Name_v<Version>)."""
    if kind == "video_lora":
        from .video import VIDEO_LORA_DIR
        dest_dir = VIDEO_LORA_DIR
    else:
        dest_dir = LORA_DIR if kind == "lora" else CHECKPOINT_DIR
    meta = meta or {}
    vid = meta.get("versionId")
    filename = _safe_name(filename)
    with _lock:
        running = {k: d for k, d in _downloads.items() if d["status"] not in _FINISHED}
        for k, d in running.items():  # Doppelklick / derselbe Download nochmal
            if _dests.get(k) == dest_dir / filename and (_same(d.get("versionId"), vid) or d.get("url") == url):
                return k
        taken = {_dests.get(k) for k in running}
        dest, n = dest_dir / filename, 1
        if kind != "checkpoint":  # Checkpoints kommen nur aus dem Update-Center (Dateiname = Version)
            stem, suf = dest.stem, dest.suffix
            while dest in taken or (dest.exists() and not _same(_installed_version(dest), vid)):
                dest = dest_dir / (f"{stem}_v{vid}{suf}" if vid and n == 1 else f"{stem}_{n}{suf}")
                n += 1
        dl_id = uuid.uuid4().hex[:10]
        _dests[dl_id] = dest
        _downloads[dl_id] = {"id": dl_id, "name": dest.name, "kind": kind, "status": "startet", "url": url,
                             "done": 0, "total": 0, "speed": 0, "error": None, "cancel": False,
                             "preview": meta.get("preview"), "title": meta.get("modelName"),
                             "versionId": vid, "modelId": meta.get("modelId")}
    threading.Thread(target=_run, args=(dl_id, url, dest, kind, meta), daemon=True).start()
    return dl_id


def _update(dl_id, **kw):
    with _lock:
        _downloads[dl_id].update(kw)


def _cancelled(dl_id) -> bool:
    with _lock:
        return bool(_downloads.get(dl_id, {}).get("cancel"))


def _civitai_url(url: str, cfg: dict) -> bool:
    """API-Key nur an Civitai schicken (nicht an fremde Server)."""
    host = (urlparse(url).hostname or "").lower()
    base = (urlparse(cfg.get("civitai_base_url") or "").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in ("civitai.com", base) if h)


def _run(dl_id: str, url: str, dest: Path, kind: str, meta: dict):
    from . import notify
    t0 = time.time()
    cfg = load_config()
    headers = {"User-Agent": "WAI-Studio/1.0"}
    if cfg.get("civitai_api_key") and _civitai_url(url, cfg):
        headers["Authorization"] = f"Bearer {cfg['civitai_api_key']}"
    part = dest.with_suffix(dest.suffix + ".part")
    total, done, attempt, max_attempts = 0, 0, 0, 12
    try:
        while True:
            if _cancelled(dl_id):
                raise InterruptedError
            # Teil-Download fortsetzen (z. B. nach Verbindungsabbruch oder Programmneustart)
            done = part.stat().st_size if part.exists() else 0
            h = dict(headers)
            if done:
                h["Range"] = f"bytes={done}-"
            try:
                done, total = _stream(dl_id, url, h, part, done, total)
                break
            except (requests.RequestException, StallError) as e:
                attempt += 1
                if attempt >= max_attempts:
                    raise RuntimeError(f"Download nach {attempt} Versuchen abgebrochen: {e}") from e
                _update(dl_id, status=f"verbinde neu ({attempt}/{max_attempts})", speed=0)
                wait_until = time.time() + min(30, 2 * attempt)
                while time.time() < wait_until:  # in kleinen Schritten warten, damit Abbrechen sofort greift
                    if _cancelled(dl_id):
                        raise InterruptedError
                    time.sleep(0.25)
        part.replace(dest)
        if kind == "lora":
            _update(dl_id, status="analysiere", done=done, total=max(total, done), speed=0)
            _write_lora_meta(dest, meta)
        elif kind == "video_lora":
            _write_lora_meta(dest, meta, analyze=False)
        _update(dl_id, status="fertig", done=done, total=max(total, done), speed=0)
        from . import lora_info
        lora_info.touch()  # neue Datei → LoRA-Liste neu aufbauen
        notify.download_done(meta.get("modelName") or dest.stem, t0)
    except InterruptedError:
        part.unlink(missing_ok=True)
        _update(dl_id, status="abgebrochen", speed=0)
    except Exception as e:
        # .part behalten, damit ein erneuter Start fortsetzen kann
        _update(dl_id, status="fehler", error=str(e), speed=0)
        notify.download_done(meta.get("modelName") or dest.stem, t0, str(e))


def _denied(r, headers: dict) -> str:
    """Abgelehnter Download (401/403): den echten Grund von Civitai nennen – nicht immer liegt es an der Anmeldung."""
    msg = ""
    try:
        msg = str((r.json() or {}).get("message") or "")
    except Exception:  # noqa: BLE001 – keine JSON-Antwort
        pass
    low = msg.lower()
    if "disabled download" in low:
        return ("Download gesperrt: Der Ersteller erlaubt diese LoRA nur zum Generieren direkt auf Civitai, "
                "nicht zum Herunterladen. Mit einem Login lässt sich das nicht ändern.")
    if "early access" in low or "purchase" in low or "paid" in low or "membership" in low:
        return f"Nur mit Early Access bzw. Kauf auf Civitai freigeschaltet. (Civitai: {msg})"
    if "Authorization" not in headers:
        return "Anmeldung bei Civitai erforderlich (Einstellungen → Civitai-Login)."
    if r.status_code == 401 and ("token" in low or "api key" in low or "unauthorized" == low.strip() or not msg):
        return ("Civitai lehnt den API-Key ab – bitte in den Einstellungen neu anmelden"
                + (f" (Civitai: {msg})." if msg else "."))
    return f"Civitai verweigert den Download (HTTP {r.status_code})" + (f": {msg}" if msg else ".")


class StallError(Exception):
    pass


def _stream(dl_id: str, url: str, headers: dict, part: Path, done: int, total: int) -> tuple[int, int]:
    with requests.get(url, headers=headers, stream=True, timeout=(20, 30), allow_redirects=True) as r:
        if r.status_code in (401, 403):
            raise RuntimeError(_denied(r, headers))
        if r.status_code == 416:  # Bereich nicht erfüllbar: fertig – oder die Teildatei passt nicht
            m = re.search(r"/\s*(\d+)", r.headers.get("content-range", ""))
            size = int(m.group(1)) if m else total
            if size and done == size:
                return done, size
            part.unlink(missing_ok=True)
            raise StallError("Teildatei passt nicht zur Datei – lade neu")
        if 400 <= r.status_code < 500 and r.status_code not in (408, 429):  # Neuversuch zwecklos
            raise RuntimeError(f"Download fehlgeschlagen (HTTP {r.status_code}).")
        r.raise_for_status()
        if "text/html" in r.headers.get("content-type", ""):
            raise RuntimeError("Civitai hat eine Webseite statt der Datei geliefert – bitte anmelden.")
        length = int(r.headers.get("content-length") or 0)
        if r.status_code == 206:
            total = done + length
            mode = "ab"
        else:  # Server ignoriert Range -> neu beginnen
            total, done, mode = length, 0, "wb"
        _update(dl_id, status="lädt", total=total, done=done)

        # Watchdog: hängt die Verbindung > 45 s ohne Daten, Verbindung schließen -> Neuversuch
        state = {"t": time.time(), "stop": False, "stalled": False}

        def watchdog():
            while not state["stop"]:
                time.sleep(2)
                if time.time() - state["t"] > 45:
                    state["stalled"] = True
                    try:
                        r.raw._fp.fp.raw._sock.close()  # type: ignore[attr-defined]
                    except Exception:
                        pass
                    r.close()
                    return

        threading.Thread(target=watchdog, daemon=True).start()
        last_done, last_t = done, time.time()
        try:
            with open(part, mode) as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if _cancelled(dl_id):
                        raise InterruptedError
                    f.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    state["t"] = now
                    if now - last_t > 0.5:
                        _update(dl_id, done=done, speed=(done - last_done) / (now - last_t))
                        last_done, last_t = done, now
        except InterruptedError:
            raise
        except Exception as e:
            raise StallError(str(e)) from e
        finally:
            state["stop"] = True
        if state["stalled"] or (total and done < total):
            raise StallError("Verbindung unterbrochen")
        return done, total


def _still(url: str) -> str:
    """Civitai-Video-Vorschau → Standbild (das Bild-CDN liefert mit anim=false ein JPEG des ersten Bildes)."""
    if re.search(r"\.(mp4|webm|mov)(\?|$)", url, re.I):
        # anim=false allein liefert weiter das Video – erst transcode=true macht daraus ein JPEG
        url = re.sub(r"/(width=\d+)/", r"/anim=false,transcode=true,\1/", url) if "/width=" in url else url
        url = re.sub(r"\.(mp4|webm|mov)(\?|$)", r".jpeg\2", url, flags=re.I)
    return url


def fetch_preview(url: str, target: Path) -> bool:
    """Vorschau als Standbild speichern (Video-Vorschauen werden zum JPEG)."""
    try:
        r = requests.get(_still(url), timeout=30, headers={"User-Agent": "WAI-Studio/1.0"})
        if r.ok and r.headers.get("content-type", "").startswith("image"):
            target.write_bytes(r.content)
            return True
    except Exception:
        pass
    return False


def _write_lora_meta(dest: Path, meta: dict, analyze: bool = True):
    stem = dest.with_suffix("")
    preview = meta.get("preview")
    if preview:
        fetch_preview(preview, Path(str(stem) + ".preview.jpg"))
    Path(str(stem) + ".civitai.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    if not analyze:
        return
    try:  # Aktivierungs-Prompt gleich mit ermitteln
        from . import lora_info
        lora_info.analyze(dest, refresh=True)
    except Exception as e:
        print("LoRA-Analyse fehlgeschlagen:", e)
