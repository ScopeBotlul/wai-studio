"""Vorschau im Figuren-Editor: ein Porträt aus dem Formular, bevor irgendetwas gespeichert ist.

Derselbe Weg wie bei den Profilbildern (photo.py): Bilder des Nutzers gehen vor, das Sprachmodell macht Platz und kommt danach wieder, und
jedes Bild geht durch look.check, bevor es jemand sieht. Zettel und Bild stehen nur hier im Speicher (_work). Das Bild geht als Antwort an
die Seite und nie auf die Platte. In der Warteschlange steht nur die Kennung des Zettels."""
from __future__ import annotations

import base64
import hashlib
import io
import secrets
import threading
import time

from ..engine import ENGINE
from ..jobqueue import NORMAL
from . import chats, jobs, llm, look, maker, packages, photo, regie, shape, studio, turn

TRIES, KEEP = 6, 15 * 60  # höchstens so viele Versuche; so lange (Sekunden) wartet ein fertiges Bild auf die Seite
BAD = "Die weiteren Einzelheiten passen nicht zu einem Bild. Beschreib das Aussehen bitte anders."
FAIL = "Das hat nicht geklappt. Versuch es noch einmal."

_lock = threading.RLock()
_work: dict[str, dict] = {}
_read: set[str] = set()  # Prüfsummen von Texten, die schon durch waren: Wer nur die Haare ändert, wartet nicht noch einmal auf das Sprachmodell


# ------------------------------------------------------------------ Aufträge der Seite
def start(kind: str, form: dict) -> str:
    """Vorschau in Auftrag geben. Rückgabe: Kennung zum Abholen. Eine ältere, auf die noch jemand wartet, fällt weg: Es gibt nur ein Fenster."""
    if chats.blocked:
        raise ValueError(chats.blocked)
    f = maker.looks(kind, form)
    if why := photo._lack(f["stil"] == "foto"):
        raise ValueError(why)
    if f["aussehen"] and not studio.allowed(f["aussehen"]):
        raise ValueError(BAD)
    if f["aussehen"] and _mark(f["aussehen"]) not in _read and not packages.ready():
        raise ValueError("Die weiteren Einzelheiten muss erst das Sprachmodell lesen, und das ist noch nicht installiert (Update-Center → Chat). Ohne sie geht die Vorschau.")
    for k in list(_work):
        cancel(k)
    key = secrets.token_urlsafe(9)
    with _lock:
        _work[key] = {"at": time.time(), "state": "läuft", "step": "Wartet auf die Grafikkarte …", "form": f}
        _send(key)
    return key


def _send(key: str):
    _work[key]["job"] = jobs.submit("vorschau", prio=NORMAL, zettel=key)


def state(key: str) -> dict:
    with _lock:
        for k in [k for k, d in _work.items() if d["state"] != "läuft" and time.time() - d["at"] > KEEP]:
            del _work[k]
        d = _work.get(key)
        if d is None:
            raise ValueError("Die Vorschau ist nicht mehr da. Mal sie einfach noch einmal.")
        return {k: d[k] for k in ("state", "step", "error", "image") if k in d}


def cancel(key: str):
    """Abbrechen oder abgeholt: Zettel und Bild sind danach weg."""
    with _lock:
        d = _work.pop(key, None)
    if d and d["state"] == "läuft":
        ENGINE.cancel(d["job"])


# ------------------------------------------------------------------ prüfen
def _mark(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fine(srv, text: str) -> bool:
    """Der freie Text zum Aussehen, geprüft wie in photo._looks: feste Listen, der Prüfer und die Frage nach echten Personen. Zweifel heißt nein."""
    if not photo._proper(srv, text):
        return False
    d = srv.ask_json([{"role": "user", "content": "Steht in dieser Beschreibung der Name einer echten Person, die es gibt oder gab (Star, Politik, Sport, Streaming), oder soll jemand so aussehen wie sie? "
                       f"Falsch bei gewöhnlichen Merkmalen wie Haaren, Augen, Statur und Kleidung und bei erfundenen Namen.\n\nBESCHREIBUNG\n{text}"}], photo._REAL, n=12, temp=0, seed=1)
    if not isinstance(d, dict) or d.get("echt") is not False:
        return False
    _read.add(_mark(text))
    return True


# ------------------------------------------------------------------ malen (Arbeits-Thread der Engine)
def _paint(s, d: dict, halt):
    """Ein geprüftes Bild oder None. Anders als bei Profilbildern trägt die Figur auch im Alltag die Kleidung aus der Auswahl: Darum geht es hier."""
    f = d["form"]
    fig = {"card": {k: f[k] for k in ("geschlecht", "bau", "aussehen")}, "tok": {"alter": f["alter"]}}
    full, seed = studio.finds_faces() and shape.body(f["bau"]), secrets.randbelow(2 ** 31 - 100)
    s.model_like(None)
    looks, spare = [] if s.photo else regie.looks(fig), None
    for n in range(TRIES):
        d["step"] = "Malt die Vorschau …" if n == 0 else f"Malt noch einmal, Versuch {n + 1} von {TRIES} …"
        wide = full and n < TRIES - 2  # Klappt es bis zu den Knien nicht, zuletzt nur der Kopf
        prompt = studio.portrait_prompt(fig, s.photo, n, None, wide)
        img = s.paint(prompt, studio.negative(s.photo), studio.SIZE["portrait"], seed + n, halt)
        if (r := look.check(img, s.photo, 1))["ok"]:
            hit = regie.fit(looks, r["tags"])[0] if r.get("tags") else 1.0
            if hit < regie.ENOUGH and n < 3:  # angezogen und erwachsen, aber etwa die falsche Haarfarbe: aufheben und noch einmal
                if spare is None or hit > spare[0]:
                    spare = hit, r["note"], img, seed + n, prompt, wide
                continue
            if spare and spare[0] > hit:
                break
            return photo._refined(s, (r["note"], img, seed + n), prompt, halt)[1] if wide else img
        if spare and n >= 3:
            break
    if spare is None:
        return None
    _, note, img, seed_, prompt, wide = spare
    return photo._refined(s, (note, img, seed_), prompt, halt)[1] if wide else img


def _data(img) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def run(job: dict, cancelled):
    key = job["params"]["zettel"]
    with _lock:
        d = _work.get(key)
        if d is None or d["job"] != job["id"]:
            return
    while time.time() - ENGINE.worked < 2 and not photo._users_first() and not cancelled():  # Endlos und Comic schicken das nächste Bild erst, wenn das vorige fertig ist
        time.sleep(0.1)
    if photo._users_first():
        return _later(key)
    before = llm.LLM.model if llm.LLM.alive() else None, ENGINE.ckpt_name if ENGINE.pipe is not None else None
    seen = []

    def halt() -> bool:
        """Einmal ja bleibt ja, wie in photo._job."""
        if not seen and (cancelled() or photo._users_first()):
            seen.append(True)
        return bool(seen)
    try:
        f = d["form"]
        real = f["stil"] == "foto"
        if packages.blocked() or photo._lack(real):
            raise look.Missing
        if f["aussehen"] and _mark(f["aussehen"]) not in _read:
            d["step"] = "Liest die Beschreibung …"
            if not _fine(jobs.load(turn.MODEL, halt), f["aussehen"]):
                raise ValueError(BAD)
        d["step"] = "Lädt das Bild-Modell …"
        with photo._card(real, halt) as s:
            img = _paint(s, d, halt)
        d |= {"state": "fertig", "image": _data(img), "at": time.time()} if img is not None else {"state": "fehler", "error": FAIL}
    except llm.Died:
        raise
    except llm.Interrupted:
        if cancelled():
            photo._back(before, job)
            raise
        return _later(key)
    except llm.NoRoom:
        d |= {"state": "fehler", "error": "Auf der Grafikkarte ist gerade kein Platz. Versuch es gleich noch einmal."}
    except ValueError as e:
        d |= {"state": "fehler", "error": BAD if str(e) == BAD else FAIL}
    except Exception as e:  # noqa: BLE001 – ohne Einzelheiten: Eine Fehlermeldung der Bildmodelle könnte den Auftrag enthalten
        print("[Chat] Vorschau:", type(e).__name__)
        d |= {"state": "fehler", "error": FAIL}
    photo._back(before, job)


def _later(key: str):
    """Ein Bild des Nutzers geht vor: hinten wieder anstellen."""
    with _lock:
        if key in _work:
            _work[key]["step"] = "Wartet auf die Grafikkarte …"
            _send(key)


def _over(job: dict):
    """Aufgabe endgültig zu Ende. Wartet dann noch jemand, ist nichts daraus geworden."""
    with _lock:
        d = _work.get(job["params"]["zettel"])
        if d and d["job"] == job["id"] and d["state"] == "läuft":
            d |= {"state": "fehler", "error": FAIL}


jobs.HANDLERS["vorschau"], jobs.FINISHED["vorschau"] = run, _over
