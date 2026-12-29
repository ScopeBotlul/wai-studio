"""Bilder im Chat: Profilbilder, Fotos im Alltag und Bilder zur Szene im Rollenspiel.

Ablauf: Ein Auftrag steht zuerst in der Welt (meta „fotos“), dann kommt eine Aufgabe in die Warteschlange der Engine, die nur seine Marke
kennt. Dort gehen Bilder des Nutzers vor. Zum Malen macht das Sprachmodell Platz und wird danach wieder geladen. Jedes Bild geht durch
look.check, bevor es gespeichert wird. Erst wenn die Datei liegt, entsteht in einer einzigen Transaktion die Nachricht. Wer vorher abbricht
oder löscht, findet deshalb nie etwas Halbes. Verworfene Bilder bleiben im Speicher und sind danach weg.

Bilder liegen nur im media-Ordner der Welt, unter zufälligem Namen und ohne Zusatzdaten. Was im Bild zu sehen sein soll, steht nur in der
Datenbank, nie in einem Auftrag, einer Meldung oder einem Protokoll."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import random
import re
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

from ..engine import ENGINE, is_chat
from ..jobqueue import LOW, NORMAL
from . import clock, db, guard, jobs, llm, look, packages, people, regie, shape, studio, world

LIMIT = 45 * 60      # so lange darf ein Auftrag auf die Grafikkarte warten
OPEN = 45 * 60       # so lange gilt eine Bitte, über die noch verhandelt wird
FACES, TRIES = 4, 8  # Profilbilder zur Auswahl, höchstens so viele Versuche
GONE = "Das Foto ist nicht angekommen."
PLAIN = "ein schlichtes Porträt, Blick in die Kamera"

_lock = threading.RLock()
_jobs: dict[str, str] = {}      # Marke -> Auftrag der Engine
_steps: dict[str, str] = {}     # Marke -> was gerade passiert (nur Neutrales)
_oops: dict[tuple, tuple] = {}  # (Welt, Art, Nummer) -> (wann, Satz): hat nicht geklappt
_fresh: set[str] = set()        # Dateien, die gerade entstehen
_models: tuple[float, bool] = (0.0, False)


# ------------------------------------------------------------------ geht es überhaupt?
def real(w: db.World) -> bool:
    """Fotos (Alltag und seine Testwelten) oder Zeichnungen (Rollenspiel)?"""
    return w.kind != "rollenspiel"


def style(w: db.World, fig: dict | None) -> bool:
    """Wird diese Figur als Foto gemalt (sonst gezeichnet)? Jede Figur kann ihren eigenen Stil haben, sonst gilt der ihrer Welt."""
    own = shape.style(((fig or {}).get("card") or {}).get("stil"))
    return own == "foto" if own else real(w)


def set_style(wid: str, pid: int, name):
    """Foto oder Anime, für alle künftigen Bilder dieser Figur."""
    w, _ = _figure(wid, pid)
    if shape.style(name) is None:
        raise ValueError("Diesen Bildstil gibt es nicht.")
    with w.write() as c:
        c.execute("UPDATE person SET card = json_set(card, '$.stil', ?) WHERE id = ?", (name, pid))
    _changed(w, {"who": pid})


def lacks(w: db.World, *figs: dict) -> str | None:
    """Was für Bilder dieser Figuren fehlt, als Satz für den Nutzer. Geht es bei einer, geht es."""
    why = [_lack(k) for k in dict.fromkeys(style(w, f) for f in figs or (None,))]
    return None if None in why else why[0]


def _lack(photo: bool) -> str | None:
    global _models
    if packages.blocked():
        return packages.blocked()
    model = not photo or packages.installed("foto")
    if look.missing(photo):
        return "Für Bilder im Chat fehlt noch die Bildprüfung (Update-Center → Chat)." if model else "Für Fotos fehlen noch das Fotomodell und die Bildprüfung (Update-Center → Chat)."
    if photo:
        return None if model else "Für Fotos fehlt noch das Fotomodell (Update-Center → Chat)."
    if time.monotonic() - _models[0] > 20:
        from ..models import list_checkpoints
        _models = time.monotonic(), any(m["arch"] == "SDXL" for m in list_checkpoints())
    return None if _models[1] else "Für gezeichnete Bilder fehlt noch ein Bild-Modell (Update-Center)."


def _need(w: db.World, *figs: dict):
    if why := lacks(w, *figs):
        raise ValueError(why)


def _users_first() -> bool:
    """Wartet ein Bild, Video oder Training des Nutzers?"""
    with ENGINE._lock:
        return any(j["status"] == "wartet" and not j.get("cancel") and not is_chat(j) for j in ENGINE.jobs.values())


def _idle() -> bool:
    """Für Fotos, um die niemand gebeten hat: kein Vollbild, und an der Bildseite arbeitet gerade niemand."""
    from .. import notify
    from . import chats
    return not (llm.fullscreen() and not notify.in_front()) and not chats._images_lately()


# ------------------------------------------------------------------ Aufträge
def _book(c) -> dict:
    return {"auftrag": {}, "weg": []} | (db.meta(c, "fotos") or {})


def _orders(c) -> dict:
    return _book(c)["auftrag"]


def _order(w: db.World, o: dict, low: bool = False, b: dict | None = None, c=None) -> str:
    """Auftrag vormerken (in der Transaktion c). Losgeschickt wird er danach mit _go."""
    mark, b = secrets.token_hex(6), b or _book(c)
    b["auftrag"][mark] = o | {"at": time.time()} | ({"leise": 1} if low else {})
    db.set_meta(c, "fotos", b)
    return mark


def _go(w: db.World, mark: str, low: bool = False):
    """In die Warteschlange. Nie aus einer Transaktion heraus aufrufen."""
    with _lock:
        if mark not in _jobs:
            _jobs[mark] = jobs.submit("foto", prio=LOW if low else NORMAL, welt=w.id, mark=mark)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _valid(c, o: dict) -> bool:
    """Gilt der Auftrag noch? Gelöschte Nachrichten, Figuren und Chats nehmen ihn mit."""
    if o.get("who") and not c.execute("SELECT 1 FROM person WHERE id = ? AND kind != 'ich' AND (archived = 0 OR ? != 'portrait')", (o["who"], o["art"])).fetchone():
        return False
    if o["art"] == "portrait":
        return True
    m = c.execute("SELECT m.text FROM message m JOIN chat ch ON ch.id = m.chat WHERE m.id = ? AND m.chat = ? AND m.deleted IS NULL AND ch.archived != 1", (o["msg"], o["chat"])).fetchone()
    return m is not None and (o["art"] != "szene" or _hash(m["text"]) == o["text"])


def _forget(w: db.World, mark: str) -> dict | None:
    """Auftrag streichen. → was es war"""
    with w.write() as c:
        b = _book(c)
        o = b["auftrag"].pop(mark, None)
        if o:
            db.set_meta(c, "fotos", b)
    _steps.pop(mark, None)
    return o


def _changed(w: db.World, o: dict):
    from . import chats
    if o.get("chat"):
        return chats.changed(w.id, o["chat"])
    with w.read() as c:
        ids = [r[0] for r in c.execute("SELECT chat FROM chat_member WHERE person = ?", (o["who"],))]
    for i in ids:
        chats.changed(w.id, i)


def _miss(w: db.World, mark: str, say: str = ""):
    """Es ist nichts geworden. Beim Foto steht dann eine neutrale Zeile im Chat, und die Figur weiß es auch."""
    with w.read() as c:
        still = (o := _orders(c).get(mark)) and _valid(c, o)
    if not (o := _forget(w, mark)) or not still:
        return
    if o["art"] == "foto":
        gone(w, o["chat"], o["who"])
    else:
        key = ("szene", o["chat"]) if o["art"] == "szene" else ("portrait", o["who"])
        _oops[(w.id, *key)] = time.time(), say or ("Das Bild hat nicht geklappt. Versuch es noch einmal." if o["art"] == "szene" else "Das hat nicht geklappt. Versuch es noch einmal.")
        _changed(w, o)


def gone(w: db.World, chat: int, who: int):
    from . import chats
    with w.write() as c:
        _gone(c, chat, who)
    chats.changed(w.id, chat)


def _gone(c, chat: int, who: int):
    t = clock.real()
    db.insert(c, "message", chat=chat, sender=who, kind="hinweis", text=GONE, extra={"foto": "weg"}, w_at=clock.now(c), at=t, visible=t, pushed=1)


def stop(w: db.World, mark: str) -> bool:
    """Abbrechen, in jeder Phase: Ohne Vormerkung wird nichts mehr gespeichert. False: zu spät, der Auftrag war schon fertig."""
    o = _forget(w, mark)
    with _lock:
        jid = _jobs.pop(mark, None)
    if jid:
        ENGINE.cancel(jid)
    if o:
        _changed(w, o)
    return o is not None


def look_after(w: db.World) -> float:
    """Vom Taktgeber: verlorene Aufträge (Neustart) wieder losschicken, zu alte aufgeben, übrig gebliebene Dateien entfernen."""
    with w.read() as c:
        b, new = _book(c), c.execute(f"SELECT 1 FROM media WHERE {_NEW} LIMIT 1").fetchone()
    if new:
        _proof_soon(w)
    for mark, o in b["auftrag"].items():
        age = time.time() - o["at"]
        with _lock:
            j = ENGINE.get_job(_jobs[mark]) if mark in _jobs else None
            lost = mark not in _jobs
        if o["art"] == "portrait" and lost:  # Das Fenster dazu ist längst zu
            _forget(w, mark)
        elif not -60 < age < LIMIT and (lost or j and j["status"] == "wartet"):
            with _lock:
                jid = _jobs.pop(mark, None)
            if age < 4 * LIMIT:
                _miss(w, mark)
            else:  # aus einer alten Sicherung
                _forget(w, mark)
            if jid:
                ENGINE.cancel(jid)
        elif lost and (not o.get("leise") or _idle()):
            _go(w, mark, bool(o.get("leise")))
    if [n for n in b["weg"] if n not in _fresh]:
        wipe(w)
    return 20.0 if b["auftrag"] else 60.0


# ------------------------------------------------------------------ Dateien
_NAME = re.compile(r"([0-9a-f]{8})([0-9a-f]{16})(?:_k([0-9a-f]{16}))?\.jpg")
_GUEST = "~"  # Zusatz im Siegel: Dieses Bild kam mit einer eingelesenen Welt und wurde hier nur geprüft
_seen: dict[str, tuple] = {}  # Datei -> (Größe und Zeit, als ihr Siegel zuletzt gestimmt hat; Zusatz)


def _seal(stem: str, data: bytes, new: bool = False) -> str | None:
    """Siegel im Dateinamen: Dieses Bild wurde hier gemalt und geprüft, oder mit _GUEST: nur geprüft. Der Schlüssel steht in keiner gespeicherten Welt. Legt jemand
    ein anderes Bild hinein und liest sie wieder ein, passt es nicht: Dann ist es ein fremdes und wird erst einmal weder gezeigt noch als Vorlage genommen."""
    f = db.DIR / "bilder.key"
    with _lock:
        key = f.read_bytes() if f.is_file() else b""
        if len(key) != 32:
            if not new:
                return None
            key, tmp = secrets.token_bytes(32), f.with_name("bilder.key.tmp")
            tmp.write_bytes(key)
            db._swap(tmp, f)
    return hmac.new(key, stem.encode() + b"\0" + data, hashlib.sha256).hexdigest()[:16]


def _own(w: db.World, name: str, made: bool = False) -> Path | None:
    """Die Datei, wenn es sie gibt und ihr Siegel stimmt. made: nur, wenn sie hier auch gemalt wurde."""
    p = _path(w, name)
    try:
        if p is None:
            return None
        s = p.stat()
        state, m = (s.st_size, s.st_mtime_ns), _NAME.fullmatch(name)
        was, how = _seen.get(str(p), (None, ""))
        if was != state:
            stem, data = m[1] + m[2] + "_k" if m[3] else m[1], p.read_bytes()
            how = next((k for k in ("", _GUEST) if _seal(stem + k, data) == (m[3] or m[2])), None)
            if how is None:
                return None
            _seen[str(p)] = state, how
        return None if made and how else p
    except OSError:
        return None


def _path(w: db.World, name: str) -> Path | None:
    """Nur eigene Namen, nur direkt im media-Ordner dieser Welt."""
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        return None
    p = (w.media / name).resolve()
    return p if p.parent == w.media.resolve() else None


@contextmanager
def _files(w: db.World, *pictures, how: str = ""):
    """Bilder schreiben. Sie gelten als Abfall, bis die Transaktion sie übernimmt (_take): Bricht jetzt etwas ab, räumt wipe() sie weg."""
    data, names, stems = [], [], []
    mine = iter(stems)  # zuerst die großen, dann in derselben Reihenfolge die kleinen Fassungen: Ihr Name beginnt gleich, so bleiben sie beim Kopieren zusammen
    for img, small in pictures:
        clean, buf = Image.new("RGB", img.size), io.BytesIO()  # ein neues Bild: ohne Zusatzdaten aus dem alten
        clean.paste(img.convert("RGB"))
        clean.save(buf, "JPEG", quality=92, optimize=True)
        data.append(buf.getvalue())
        s = next(mine) + "_k" if small else secrets.token_hex(4)
        names.append(s + _seal(s + how, data[-1], True) + ".jpg")
        if not small:
            stems.append(names[-1][:-4])
    with _lock:
        _fresh.update(names)
    try:
        with w.write() as c:
            _drop(c, names)
        w.media.mkdir(parents=True, exist_ok=True)
        for n, d in zip(names, data):
            (w.media / n).write_bytes(d)
        yield names
    finally:
        with _lock:
            _fresh.difference_update(names)
        wipe(w)


def _drop(c, names: list[str]):
    """Diese Dateien gehören niemandem mehr."""
    b = _book(c)
    db.set_meta(c, "fotos", b | {"weg": sorted({*b["weg"], *(n for n in names if n)})})


def _take(c, names: list[str], mark: str) -> bool:
    """In der Transaktion, die das Bild einträgt: Auftrag erledigt, Dateien gehören jetzt dazu. False: Er gilt nicht mehr."""
    b = _book(c)
    o = b["auftrag"].get(mark)
    if o is None or not _valid(c, o):
        return False
    b["auftrag"].pop(mark)
    db.set_meta(c, "fotos", b | {"weg": [n for n in b["weg"] if n not in names]})
    return True


def wipe(w: db.World):
    """Dateien, die niemandem mehr gehören, vom Laufwerk nehmen. Gesperrte beim nächsten Mal."""
    with w.write() as c:
        b, left = _book(c), []
        if not b["weg"]:
            return
        for n in b["weg"]:
            try:
                if n in _fresh:
                    left.append(n)
                elif p := _path(w, n):
                    p.unlink(missing_ok=True)
            except OSError:
                left.append(n)
        if left != b["weg"]:
            db.set_meta(c, "fotos", b | {"weg": left})


def _rows_gone(c, rows):
    """Bilder ohne Nachricht (Profilbilder, ersetzte Szenenbilder) samt Dateien entfernen."""
    names = []
    for r in rows:
        names += [r["file"], json.loads(r["info"]).get("klein")]
        c.execute("DELETE FROM media WHERE id = ?", (r["id"],))
    if names:
        _drop(c, names)


def forget(c, pid: int):
    """Die Figur wird gelöscht (maker.remove, vor dem endgültigen Entfernen): ihre Profilbilder und Fotos auch."""
    rows = c.execute("SELECT * FROM media WHERE kind = 'portrait' AND person = ?", (pid,)).fetchall()
    _rows_gone(c, rows)
    b = _book(c)
    db.set_meta(c, "fotos", b | {"auftrag": {m: o for m, o in b["auftrag"].items() if o.get("who") != pid}, "geprüft": {k: v for k, v in b.get("geprüft", {}).items() if k != str(pid)}})
    c.execute("UPDATE message SET deleted = 0 WHERE kind = 'bild' AND sender = ?", (pid,))  # auch in Gruppen. 0: ohne Frist, „Rückgängig“ holt sie nicht zurück


def url(wid: str, mid: int, small: bool = False) -> str:
    return f"/api/chat/pic/{wid}/{mid}" + "/klein" * small


def file(wid: str, mid: int, small: bool = False) -> Path:
    """Datei zum Ausliefern. KeyError: gibt es nicht (mehr)."""
    if wid not in dict(db.worlds()) or not 0 < mid < 1 << 63:
        raise KeyError(wid)
    w = db.world(wid)
    with w.read() as c:
        r = c.execute("SELECT file, kind, info, (SELECT COUNT(*) FROM message WHERE message.media = media.id AND deleted IS NULL) AS used FROM media WHERE id = ?", (mid,)).fetchone()
    if r is None or r["kind"] != "portrait" and not r["used"]:
        raise KeyError(mid)
    p = _own(w, json.loads(r["info"]).get("klein") if small else r["file"])
    if p is None:
        raise KeyError(mid)
    return p


# ------------------------------------------------------------------ Kopie und alte Sicherung
def copied(w: db.World):
    """In einer Kopie (Testwelt, Datei): Profilbilder zeigen auf die eigenen Dateien. Was gerade unterwegs ist, gehört zum Original,
    ein angekündigtes Foto kommt hier also nicht an."""
    with w.write() as c:
        b = _book(c)
        for o in b["auftrag"].values():
            if o["art"] == "foto" and _valid(c, o):
                _gone(c, o["chat"], o["who"])
        if keep := {k: b[k] for k in ("geprüft", "selbst") if k in b}:
            db.set_meta(c, "fotos", keep)
        else:
            c.execute("DELETE FROM meta WHERE key = 'fotos'")
        for r in c.execute("SELECT id, picture FROM person WHERE picture IS NOT NULL").fetchall():
            if mid := _shown(r["picture"]):
                c.execute("UPDATE person SET picture = ? WHERE id = ?", (url(w.id, mid, True), r["id"]))


def mended(w: db.World):
    """Nach dem Wiederherstellen: Profilbilder, die es seitdem nicht mehr gibt, stehen auch nicht mehr da. Bei Fotos sagt das die Seite."""
    with w.write() as c:
        for r in c.execute("SELECT id, file, info, person FROM media WHERE kind = 'portrait'").fetchall():
            if any((p := _path(w, n)) is None or not p.is_file() for n in (r["file"], json.loads(r["info"]).get("klein"))):
                _rows_gone(c, [r])
        for r in c.execute("SELECT id, picture FROM person WHERE picture IS NOT NULL").fetchall():
            if not c.execute("SELECT 1 FROM media WHERE id = ? AND kind = 'portrait' AND person = ?", (_shown(r["picture"]), r["id"])).fetchone():
                c.execute("UPDATE person SET picture = NULL WHERE id = ?", (r["id"],))
    wipe(w)


# ------------------------------------------------------------------ Bilder aus einer eingelesenen Welt
# Sie liegen erst einmal ohne Siegel da: Niemand sieht sie. Das Siegel gibt es nach der Prüfung (proof), aber nur das für Gäste: Es könnte ein
# Foto von jemandem sein, den es wirklich gibt. Eine Vorlage für neue Bilder wird deshalb keins davon
_NEW = "json_extract(info, '$.fremd') IS NOT NULL"
_proofing, _pause = threading.Lock(), 0.0


def _foreign(p: Path) -> Image.Image | None:
    """Ein fremdes Bild öffnen: nur JPEG, PNG und WebP in gewöhnlicher Größe. Die Maße stehen vorn in der Datei, erst danach wird entpackt."""
    try:
        if p.stat().st_size <= 40 << 20:
            with Image.open(p, formats=("JPEG", "PNG", "WEBP")) as im:
                short, long = sorted(im.size)
                if short >= 256 and long <= 2.5 * short and short * long <= 40e6:  # in einem langen Streifen ginge der Prüfung etwas unter
                    im.thumbnail((2048, 2048))
                    clean = Image.new("RGB", im.size)  # ohne Zusatzdaten
                    clean.paste(im.convert("RGB"))
                    return clean
    except Exception:  # noqa: BLE001 – beschädigt, etwas anderes oder eine Falle
        pass
    return None


def _small(img: Image.Image) -> Image.Image:
    """Kleine Fassung ohne Gesichtssuche: das obere Quadrat."""
    s = min(img.size)
    x = (img.width - s) // 2
    return img.crop((x, 0, x + s, s)).resize((256, 256), Image.LANCZOS)


def bring(w: db.World, file: Path, small: Path | None, face: bool) -> tuple[str, dict] | None:
    """Bild aus einer eingelesenen Welt. → (Name, info), oder None, wenn es keins ist. War es schon einmal hier, stimmt sein Siegel noch: Dann bleibt es, wie es ist.
    Sonst wird es neu gespeichert, mit eigenem Namen und ohne Zusatzdaten, und gilt als ungeprüft, bis proof() es gesehen hat."""
    if file.parent == w.media and _own(w, file.name) and (not face or small and small.parent == w.media and small.name[:24] == file.name[:24] and _own(w, small.name)):
        with Image.open(file) as im:
            return file.name, {"w": im.width, "h": im.height} | ({"klein": small.name} if face else {})
    if (img := _foreign(file)) is None:
        return None
    stem, info = secrets.token_hex(12), {"w": img.width, "h": img.height, "fremd": 1}
    img.save(w.media / f"{stem}.jpg", "JPEG", quality=92, optimize=True)
    if face:
        info["klein"] = f"{stem}_k{secrets.token_hex(8)}.jpg"
        (small and _foreign(small) or _small(img)).save(w.media / info["klein"], "JPEG", quality=92, optimize=True)
    return f"{stem}.jpg", info


def spoil(c, r):
    """Dieses Bild darf niemand sehen: Datei weg. Ein Profilbild verschwindet ganz, sonst bleibt an der Stelle „Dieses Bild gibt es nicht mehr“."""
    if r["kind"] == "portrait":
        return _rows_gone(c, [r])
    info = json.loads(r["info"])
    c.execute("UPDATE media SET file = '', info = ? WHERE id = ?", (json.dumps({k: v for k, v in info.items() if k in ("w", "h", "text")}), r["id"]))
    _drop(c, [r["file"], info.get("klein")])


def proof(w: db.World):
    """Bilder aus einer eingelesenen Welt prüfen, jedes genau wie ein eigenes, die gewählten Profilbilder zuerst. Rechnet nur auf dem Prozessor.
    Fehlt der Prüfer oder fällt er aus (look.Missing), bleiben sie verborgen, und es geht später weiter."""
    from . import chats
    with w.read() as c:
        rows = c.execute(f"SELECT * FROM media WHERE {_NEW} ORDER BY kind != 'portrait', json_extract(info, '$.an') IS NULL, id DESC").fetchall()
    if not rows or look.missing(False):
        return
    fine = lambda img: look.check(img, photo, None)["ok"]  # noqa: E731
    late = None
    try:
        for r in rows:
            db.world(w.id)  # KeyError: inzwischen gelöscht
            info = json.loads(r["info"])
            with w.read() as c:
                card = c.execute("SELECT card FROM person WHERE id = ?", (r["person"],)).fetchone()
            photo = style(w, {"card": json.loads(card[0])} if card else None)
            img, small = (p and _foreign(p) for p in (_path(w, r["file"]), _path(w, info.get("klein"))))
            try:
                good = img is not None and fine(img)
                show = [(img, False)] if good else []
                if good and r["kind"] == "portrait":
                    show.append((small if small and fine(small) else _small(img), True))  # Zeigt die kleine Fassung etwas anderes, entsteht sie neu aus dem geprüften Bild
            except look.Missing as e:  # im Rollenspiel braucht nur den Fotoprüfer, was wie ein Foto aussieht: Die anderen kommen trotzdem dran
                late = e
                continue
            db.world(w.id)
            with _files(w, *show, how=_GUEST) as names, w.write() as c:
                if not c.execute("SELECT 1 FROM media WHERE id = ? AND file = ?", (r["id"], r["file"])).fetchone():
                    continue
                if good:
                    keep = {k: v for k, v in info.items() if k not in ("fremd", "an", "klein")} | dict(zip(["klein"], names[1:]))
                    c.execute("UPDATE media SET file = ?, info = ? WHERE id = ?", (names[0], json.dumps(keep), r["id"]))
                    b = _book(c)
                    db.set_meta(c, "fotos", b | {"weg": [n for n in b["weg"] if n not in names]})
                    _drop(c, [r["file"], info.get("klein")])
                    if info.get("an"):
                        c.execute("UPDATE person SET picture = ? WHERE id = ? AND picture IS NULL AND archived = 0", (url(w.id, r["id"], True), r["person"]))
                else:
                    spoil(c, r)
                see = [q[0] for q in c.execute("SELECT DISTINCT chat FROM message WHERE media = ?1 UNION SELECT chat FROM chat_member WHERE ?2 AND person = ?3", (r["id"], r["kind"] == "portrait", r["person"]))]
            for i in see:
                chats.changed(w.id, i)
    except KeyError:
        return
    finally:
        look.release()
    wipe(w)
    if late:
        raise late


def _proof_soon(w: db.World):
    """Neben allem anderen her, immer nur eine Welt zugleich."""
    def go():
        global _pause
        try:
            proof(w)
        except Exception as e:  # noqa: BLE001
            print("[Chat] Bilder prüfen:", type(e).__name__)
            _pause = time.monotonic() + 300
        finally:
            _proofing.release()
    if time.monotonic() >= _pause and _proofing.acquire(blocking=False):
        threading.Thread(target=go, daemon=True, name="chat-bilder").start()


# ------------------------------------------------------------------ was die Seite zeigt
def pictures(c, w: db.World, rs) -> dict:
    """Nummer der Nachricht -> Bild dazu. Ein Szenenbild gilt nur für die Fassung, zu der es gemalt wurde."""
    ids = {r["media"]: r for r in rs if r["media"]}
    out = {}
    for m in c.execute(f"SELECT * FROM media WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)).fetchall() if ids else []:
        r, x = ids[m["id"]], json.loads(m["info"])
        if m["kind"] == "szene" and x.get("text") != _hash(r["text"]):
            continue
        out[r["id"]] = {"picture": {"url": url(w.id, m["id"]) if _own(w, m["file"]) else None, "w": x.get("w"), "h": x.get("h"), "alt": m["about"]} | ({"check": True} if x.get("fremd") else {})}
    return out


def _label(w: db.World, mark: str, o: dict, name: str) -> str:
    with _lock:
        j = ENGINE.get_job(_jobs[mark]) if mark in _jobs else None
    what = f"{name} macht ein Foto" if o["art"] == "foto" else "Das Bild zur Szene wird gemalt" if o["art"] == "szene" else "Die Profilbilder werden gemalt"
    if _users_first() or j and j["status"] == "wartet" and ENGINE._current is not None and not is_chat(ENGINE._current):
        return f"{what}, sobald die Grafikkarte frei ist …"
    return f"{what} …" + (f" {_steps[mark]}" if _steps.get(mark) else "")


def _said(key: tuple) -> str | None:
    at, text = _oops.get(key, (0, None))
    return text if time.time() - at < 90 else None


def state(c, w: db.World, chat: int) -> dict:
    """Für chats.view: Geht es hier, was ist unterwegs, schickt sie von sich aus Fotos?"""
    mark, o = next(((m, o) for m, o in _orders(c).items() if o.get("chat") == chat), (None, None))
    names = {r["id"]: r["name"].split()[0] for r in c.execute("SELECT id, name FROM person WHERE id = ?", (o.get("who") or 0,))} if o else {}
    return {"photo": {"lack": lacks(w, *_cast(c, chat)), "auto": auto(c, chat), "wait": {"id": mark, "kind": o["art"], "msg": o["msg"], "text": _label(w, mark, o, names.get(o.get("who"), ""))} if o else None,
                      "oops": None if o else _said((w.id, "szene", chat))}}


def _cast(c, chat: int) -> list[dict]:
    return [people.figure(c, i) for i in people.members(c, chat)]


def auto(c, chat: int) -> bool:
    return json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0]).get("fotos") is not False


def set_auto(k: str, on: bool):
    """Darf die Figur von sich aus Fotos schicken?"""
    from . import chats
    w, chat = chats.find(k)
    with w.write() as c:
        s = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0])
        c.execute("UPDATE chat SET settings = ? WHERE id = ?", (json.dumps(s | {"fotos": bool(on)}, ensure_ascii=False), chat))
    chats.changed(w.id, chat)


# ------------------------------------------------------------------ was die Figur davon weiß
def is_photo(m: dict) -> bool:
    return m["kind"] == "bild" or m["kind"] == "hinweis" and "foto" in m["extra"]


def note(m: dict, who: int) -> str | None:
    """Ein Foto im Verlauf für das Modell: nicht als ihr Text (den ahmt sie sonst nach), sondern als Hinweis dazwischen."""
    if not is_photo(m):
        return None
    mine, name = m["sender"] == who, m.get("von") or "Jemand"
    if m["kind"] == "hinweis":
        return "(Du wolltest ein Foto schicken, aber es ist nicht angekommen.)" if mine else f"(Ein Foto von {name} ist nicht angekommen.)"
    return f"({'Du hast' if mine else name + ' hat'} ein Foto geschickt.{' Darauf zu sehen: ' + m['about'] if m.get('about') else ''})"


# ------------------------------------------------------------------ „schick mal ein foto“
_PIC = r"(?:fotos?|photos?|bild|bilder|bildchen|selfies?|pics?|schnappsch(?:uss|üsse))"
_WISH = re.compile(
    rf"\b(?:schick|schickst|schicke|schickt|send|sende|sendest|zeig|zeige|zeigst|mach|machst|gib|gibst|krieg|kriege|kriegen|bekomm|bekomme|bekommen|will|wollen|möchte|möcht|hätte|hätt|brauch|brauche|hast du|haste|kannst|könntest|magst|darf ich|lust auf|wo bleibt|her mit)\b[^.!?\n]{{0,60}}\b{_PIC}\b|"
    rf"\b{_PIC}\b[^.!?\n]{{0,25}}(?:\?|\bbitte\b|\bschicken\b|\bzeigen\b|\bher\b)|^\W*(?:ein |mal )?{_PIC}\W*$|^\W*(?:(?:und|noch|jetzt|dann|ein|mal|n) )*{_PIC} von (?:dir|euch|deine\w*)\b|"
    r"\bzeig(?:st|e)? (?:du )?(?:mir )?(?:(?:doch|mal|bitte|jetzt) )*(?:dich|dein\w*|wie|was|wo|her)\b|\bwie sieht ?(?:'?s|es)? (?:(?:es|gerade|grad|jetzt|denn|so) )*bei dir (?:(?:gerade|grad|jetzt|so) )*aus\b(?! (?:am|mit|morgen|heute|nächste\w*|zeitlich|terminlich|und)\b)|"
    r"\bwie siehst du (?:(?:gerade|grad|heute|eigentlich|denn|jetzt|so) )*aus\b", re.I)
_NOT = re.compile(rf"\b(?:ich|wir) (?:schick|send|zeig|mach)\w* (?:dir|euch)\b|\b(?:auf|von|zu|für|über|in|an) (?:dem|den|das|die|meine\w*|unsere\w*|einem|diesem|deine\w*) {_PIC}\b[^?]*$|\bbild (?:dir|mir) (?:\w+ )?ein\b|\bkein\w* {_PIC}\b", re.I)

_YES = ("{me} möchte ein Foto sehen: von dir oder davon, wo du gerade bist. Du hast nichts dagegen und schickst gleich eins, ohne etwas dafür zu verlangen. Sag das in ein paar Worten auf deine Art; das Foto kommt danach von selbst. "
        "Beschreib nicht, was darauf zu sehen ist.")
_HINT = ("{me} möchte ein Foto sehen: von dir oder davon, wo du gerade bist. Du kannst eins schicken, vorher etwas dafür wollen oder ablehnen, so wie es zu dir und zur Lage passt. Fotos von {me} gibt es in diesem Chat nicht, verlang also keins. "
         "Schickst du eins, sag das in ein paar Worten; das Foto kommt gleich danach von selbst. Willst du erst etwas dafür, kommt noch keins. Beschreib nicht, was darauf zu sehen ist.")
_LATER = "{me} hat dich vorhin um ein Foto gebeten. Hast du bekommen, was du dafür wolltest, oder passt es jetzt einfach, schick es: Sag es in ein paar Worten, das Foto kommt dann von selbst. Beschreib nicht, was darauf zu sehen ist."
_FINE = ("{me} möchte immer noch ein Foto sehen, und du hast es lange genug hinausgezögert. Jetzt schickst du eins, ohne noch etwas zu verlangen. Sag das in ein paar Worten auf deine Art; das Foto kommt danach von selbst. "
         "Beschreib nicht, was darauf zu sehen ist.")
_NO = "{me} will ein Foto, das es von dir nicht gibt: Solche Bilder schickst du niemandem. Sag das knapp und auf deine Art."
_SELF = "Zu dieser Nachricht schickst du gleich ein Foto, es kommt von selbst dazu. Erwähn es höchstens nebenbei, und beschreib nicht, was darauf zu sehen ist."


def wants(text: str) -> bool:
    """Bittet er um ein Foto? Nur ein erster Blick: Ob sie eins schickt, entscheidet danach das Modell."""
    return bool(_WISH.search(text)) and not _NOT.search(text)


def wish(w: db.World, c, x: dict | None) -> dict | None:
    """Vor der Antwort (turn.run): Geht es um ein Foto, weiß die Figur, dass sie eins schicken, verhandeln oder ablehnen kann."""
    if x is None or not real(w):
        return x
    chat, me = x["chat"], x["me"]
    last = c.execute("SELECT MAX(id) FROM message WHERE chat = ? AND deleted IS NULL AND (kind = 'bild' OR kind = 'hinweis' AND json_extract(extra, '$.foto') IS NOT NULL)", (chat,)).fetchone()[0] or 0
    if last and c.execute("SELECT COUNT(*) FROM message WHERE chat = ? AND id > ? AND deleted IS NULL AND kind = 'text'", (chat, last)).fetchone()[0] < 16:
        x["foto"] = "da"  # darüber darf sie reden
    if o := next((o for o in _orders(c).values() if o.get("chat") == chat and o["art"] == "foto"), None):
        if o["who"] == x["who"]:
            x["foto"] = "da"
            x["extra"].append(f"Dein Foto für {me['name']} ist schon unterwegs und kommt gleich an.")
        return x
    rows = c.execute("SELECT id, text, extra, w_at FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL AND kind = 'text' AND id > ? ORDER BY id DESC LIMIT 4", (chat, me["id"], last)).fetchall()
    r = next((r for r in rows if wants(r["text"]) and x["now"] - r["w_at"] < OPEN), None)
    if r is None or world.together(c, x["who"]):
        return x
    if x["group"]:
        from . import group
        if group.called(x["fig"]["name"], r["text"]) is None and any(group.called(n, r["text"]) is not None for i, n in x["names"].items() if i != me["id"]):
            return x  # jemand anderes ist gemeint
    new = r["id"] > x["last_mine"]
    if json.loads(r["extra"]).get("schutz") not in (None, "ok") or not studio.allowed(r["text"]):
        if new:
            x["extra"].append(people.fill(_NO, me["tok"]))
        return x
    if lacks(w, x["fig"]):
        return x
    x |= {"foto": "wunsch" if new else "offen", "wunsch": r["text"]}
    # Sich selbst überlassen, verlangt sie jedes Mal etwas dafür. Deshalb schickt sie oft einfach eins, unter Fremden seltener, und lässt ihn nach dem zweiten Nachhaken nicht länger warten.
    # Nur bei Streit entscheidet sie ganz frei, und wenn es schon um etwas anderes geht
    fresh = sum(m["id"] > x["last_mine"] for m in rows)
    asked = max((i - fresh + 1 for i, m in enumerate(rows) if i >= fresh and wants(m["text"]) and x["now"] - m["w_at"] < OPEN), default=0)  # so oft hat er seit der ersten Bitte geschrieben
    odds = (0.35 if x.get("stage") == "fremd" else 0.6, 0.6, 1.0, 1.0 if new else 0.0)[min(asked, 3)]
    easy = not (x.get("rel") or {}).get("conflict") and random.Random(f"{db.meta(c, 'seed')}:{rows[0]['id']}:foto").random() < odds
    x["gern"] = easy
    x["extra"].append(people.fill((_FINE if asked else _YES) if easy else _HINT if new else _LATER, me["tok"]))
    return x


def offer(w: db.World, c, x: dict, why: dict, rng) -> dict:
    """Von sich aus (turn.own): zu einer eigenen Nachricht höchstens einmal am Tag ein Foto, wenn der PC frei ist."""
    key, hour = why["key"].split(":")[0], clock.local(x["now"]).hour
    if (x["group"] or not real(w) or x["stage"] == "fremd" or x["rel"].get("conflict") or key in ("nachtrag", "streit", "still", "geburtstag", "nach", "vor") or not 8 <= hour < 22
            or not auto(c, x["chat"]) or _book(c).get("selbst") == clock.day(x["now"]) or _orders(c) or rng.random() > 0.4 or world.away(c, x["fig"], x["now"]) or lacks(w, x["fig"]) or not _idle()):
        return x
    x["extra"].append(_SELF)
    return x | {"foto": "selbst", "wunsch": ""}


_NOW = "kommt jetzt"
_DEAL = re.compile(r"\b(?:gegenleistung|im tausch|tausch(?:e|en)? (?:bild|foto)\w*|was (?:krieg|bekomm|hab) ?e? ich (?:da(?:für|von)|im tausch)|du zuerst|(?:nur |erst )?gegen (?:ein\w*|was|deine?n?) \w+|(?:erst|nur),? wenn du|(?:erst ?mal|zuerst|erst) (?:was|etwas|ein\w*) \w+|musst du (?:erst|schon|mir))\b", re.I)
_HERE = re.compile(r"\b(?:kommt(?! (?:(?:ganz )?dr?auf|darauf|nicht|nie|später|morgen))|hier(?! nicht))\b", re.I)
_NOPE = re.compile(r"\b(?:nö+|ne+|nein|niemals|vergiss|später|morgen|nicht jetzt|jetzt nicht|heute nicht|kein\w*)\b", re.I)
_ASK = {"type": "object", "properties": {"bedingung": {"type": "boolean"}, "antwort": {"type": "string", "enum": [_NOW, "erst etwas dafür", "später", "nein"]}, "motiv": {"type": "string", "enum": ["person", "sache"]}, "szene": {"type": "string", "maxLength": 170}, "beschreibung": {"type": "string", "maxLength": 130},
                                         "echte_person": {"type": "boolean"}}, "required": ["bedingung", "antwort", "motiv", "szene", "beschreibung", "echte_person"], "additionalProperties": False}


_ASK_DRAWN = _ASK | {"properties": {k: v for k, v in _ASK["properties"].items() if k in ("bedingung", "antwort", "motiv")} | regie.fields(*regie.LISTS) | {k: v for k, v in _ASK["properties"].items() if k not in ("bedingung", "antwort", "motiv")},
                     "required": ["bedingung", "antwort", "motiv", *regie.LISTS, "szene", "beschreibung", "echte_person"]}


def _question(x: dict, msgs: list[str], own: bool, drawn: bool = False) -> str:
    me, name = x["me"]["name"], x["fig"]["name"].split()[0]
    from . import turn
    hist = turn._log(x, x["turns"][-8:], "(gelesen, keine Antwort)")
    mood = f"Zwischen {me} und {name} ist gerade Streit.\n" if (x.get("rel") or {}).get("conflict") else ""
    if drawn and (f := x.get("gefühl")):
        mood += f"{name} ist gerade {f}.\n"
    return (f"{'Messenger-Gruppe' if x['group'] else f'Messenger-Chat zwischen {me} und {name}'}. Was {name} gerade macht („du“ ist {name}): {x['calm'] or x['doing'] or x['state']}\n{mood if drawn else ''}\n{hist}\n{name}: {' / '.join(msgs)}\n\n"
            + (f"{name} schickt zu der letzten Nachricht ein Foto.\nbedingung: falsch.\nantwort: „{_NOW}“.\n" if own else
               f"{me} hat um ein Foto gebeten. Was heißt die letzte Nachricht von {name} dafür?\n"
               f"bedingung: wahr, wenn {name} in der letzten Nachricht etwas dafür haben will oder verhandelt, auch im Scherz (eine Geschichte, ein anderes Foto, einen Gefallen, „was krieg ich dafür“, „du zuerst“, „nicht so billig“). Sonst falsch.\n"
               f"antwort: „{_NOW}“, wenn {name} ohne Bedingung zusagt, das Foto ankündigt oder schon etwas dazu sagt, auch widerwillig, knapp oder spöttisch („na gut“, „moment“, „hier, frisch von der arbeit“, „ok aber nur eins“, „aber lach nicht“). "
               f"„erst etwas dafür“, wenn es eine Bedingung gibt. "
               f"„später“, wenn {name} es auf einen anderen Zeitpunkt verschiebt („später“, „wenn ich zuhause bin“). „nein“, wenn {name} ablehnt, ausweicht oder von etwas anderem redet.\n")
            + f"motiv: person, wenn {name} selbst auf dem Foto ist; sache, wenn nur ein Ding, ein Tier, Essen oder ein Raum zu sehen ist (dann kein Mensch). Richte dich danach, worum {me} gebeten hat.\n"
            + (regie.ask(name) if drawn else "szene: was auf dem Foto zu sehen ist, auf Englisch, drei bis sechs kurze Stichworte mit Kommas: Haltung, Gesichtsausdruck, was in der Hand oder daneben ist. Es passt zum Gespräch und zu dem, was gerade gemacht wird, harmlos und alltäglich. "
            f"Nicht hinein gehören Ort, Tageszeit, Wetter, Kleidung, Aussehen, Namen, andere Menschen und Text. Beispiel: holding a chipped coffee mug, tired smile, crumbs on the table\n") +
            "beschreibung: dasselbe auf Deutsch in höchstens zwölf Wörtern, ohne Namen und ohne ich oder du. Beispiel: angeschlagene Kaffeetasse in der Hand, müdes Lächeln, Krümel auf dem Tisch\n"
            "echte_person: wahr, wenn eine bekannte oder wirklich lebende Person zu sehen sein oder das Bild jemandem Bekannten ähneln soll. Sonst falsch.")


def _comes(x: dict, d: dict, msgs: list[str]) -> bool:
    """Kommt das Foto jetzt? War ihr aufgetragen, einfach eins zu schicken, zählt nur ein klares Nein oder ein klarer Handel, sonst das Urteil des Modells."""
    said = " / ".join(msgs)
    if x.get("gern") and _HERE.search(said):
        return True
    if _DEAL.search(said):
        return False
    return not (d.get("antwort") in ("nein", "später") and _NOPE.search(said)) if x.get("gern") else d.get("antwort") == _NOW and d.get("bedingung") is False


def _proper(srv, *texts: str) -> bool:
    """Alles, was mit einem Bild zu tun hat: feste Listen und immer auch der Prüfer. Zweifel heißt nein."""
    return all(studio.allowed(t) and guard.judge(srv, t, always=True).level == "ok" for t in texts if t)


_REAL = {"type": "object", "properties": {"echt": {"type": "boolean"}}, "required": ["echt"], "additionalProperties": False}


def _looks(srv, w: db.World, fig: dict) -> bool:
    """Aussehen eigener Figuren (die mitgelieferten sind geprüft). Einmal je Fassung."""
    look_, pid = fig["card"].get("aussehen") or "", str(fig["id"])
    if fig["card"].get("vorlage") or not look_:
        return True
    if (w.get("fotos") or {}).get("geprüft", {}).get(pid) == _hash(look_):
        return True
    if not _proper(srv, look_):
        return False
    d = srv.ask_json([{"role": "user", "content": "Steht in dieser Beschreibung der Name einer echten Person, die es gibt oder gab (Star, Politik, Sport, Streaming), oder soll jemand so aussehen wie sie? "
                       f"Falsch bei gewöhnlichen Merkmalen wie Haaren, Augen, Statur und Kleidung und bei erfundenen Namen.\n\nBESCHREIBUNG\n{look_}"}], _REAL, n=12, temp=0, seed=1)
    if not isinstance(d, dict) or d.get("echt") is not False:
        return False
    with w.write() as c:
        b = _book(c)
        db.set_meta(c, "fotos", b | {"geprüft": b.get("geprüft", {}) | {pid: _hash(look_)}})
    return True


def after(srv, w: db.World, x: dict, msgs: list[str], cancelled=lambda: False):
    """Nach der gespeicherten Antwort: Hat sie ein Foto zugesagt, denkt sie sich aus, was darauf ist, und der Auftrag geht los."""
    how, got = x.get("foto"), None
    if how not in ("wunsch", "offen", "selbst") or not msgs:
        return
    told = how == "selbst" and re.search(rf"\b{_PIC}\b", " ".join(msgs), re.I)  # von sich aus: Ohne ein Wort davon vermisst es niemand
    said, plain, drawn = bool(told), False, not style(w, x["fig"])
    for seed in (1, 2):
        try:
            if cancelled():
                raise llm.Interrupted
            d = srv.ask_json([{"role": "user", "content": _question(x, msgs, how == "selbst", drawn)}], _ASK_DRAWN if drawn else _ASK, n=230 if drawn else 170, temp=0.5 if how == "selbst" else 0.3, seed=seed)
        except llm.Interrupted:  # Hat er darum gebeten, gilt die Bitte weiter („offen“)
            if told:
                gone(w, x["chat"], x["who"])
            raise
        if not isinstance(d, dict) or not isinstance(d.get("szene"), str) or not isinstance(d.get("beschreibung"), str):
            continue
        if how != "selbst" and not _comes(x, d, msgs):
            return
        said, was = said or how != "selbst", re.sub(r"\s+", " ", d["beschreibung"]).strip(" .\"„“")[:130]
        if d.get("echte_person") is not False or not _looks(srv, w, x["fig"]):
            continue
        plain = True
        if not _proper(srv, x["wunsch"], d["szene"], was):
            continue
        scene = studio.scene_words(d["szene"])
        if d.get("motiv") == "sache" and not scene:
            continue
        got = {"motiv": "sache" if d.get("motiv") == "sache" else "person", "szene": scene, "was": was} | ({"regie": regie.pick(d)} if drawn else {})
        break
    if got is None and plain and said and _proper(srv, x["wunsch"]):  # Nur ihr eigener Einfall taugte nicht, die Bitte war in Ordnung: dann ein schlichtes Bild von ihr
        got = {"motiv": "person", "szene": "", "was": PLAIN} | ({"regie": {"ausschnitt": "Selfie", "blick": "in die Kamera", "miene": "lächelt leicht"}} if drawn else {})
    if got is None:
        if said:
            gone(w, x["chat"], x["who"])
        return
    with w.write() as c:
        b = _book(c)
        if any(o.get("chat") == x["chat"] for o in b["auftrag"].values()):
            return
        # An eine Nachricht dieser Antwort, die schon zu sehen ist: Was sie noch „tippt“, verschwindet, sobald er weiterschreibt (chats.send)
        mine = c.execute("SELECT id FROM message WHERE chat = ?1 AND sender = ?2 AND kind = 'text' AND deleted IS NULL AND turn IS (SELECT turn FROM message WHERE chat = ?1 AND sender = ?2 AND kind = 'text' AND deleted IS NULL ORDER BY id DESC LIMIT 1) "
                         "ORDER BY visible > ?3, id DESC LIMIT 1", (x["chat"], x["who"], clock.real())).fetchone()
        if mine is None:
            return
        n = clock.now(c)
        if how == "selbst":
            b["selbst"] = clock.day(n)
        mark = _order(w, {"art": "foto", "chat": x["chat"], "who": x["who"], "msg": mine["id"]} | got | studio.setting(c, x["fig"], x["me"], n), how == "selbst", b, c)
    _go(w, mark, how == "selbst")
    _changed(w, {"chat": x["chat"]})


# ------------------------------------------------------------------ Bild zur Szene
def _tale(k: str, mid: int) -> tuple[db.World, int, dict]:
    from . import chats, scene
    w, chat = chats.find(k)
    with w.read() as c:
        if not scene.is_tale(w, c, chat):
            raise ValueError("Das geht nur im Rollenspiel.")
        m = c.execute(f"SELECT * FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind = 'text' AND {chats.SHOWN}", (mid, chat, clock.real(), clock.real())).fetchone()
        if m is None:
            raise ValueError("Diesen Beitrag gibt es nicht mehr.")
        if m["media"] is None and c.execute("SELECT 1 FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text' AND id > ?", (chat, mid)).fetchone():
            raise ValueError("Ein Bild gibt es nur zum letzten Beitrag.")
        if json.loads(m["extra"]).get("schutz") not in (None, "ok"):
            raise ValueError("Zu dieser Stelle gibt es kein Bild.")
    return w, chat, dict(m)


def draw(k: str, mid: int):
    """„Bild zur Szene“ und „neu malen“."""
    from . import chats
    w, chat, m = _tale(k, mid)
    with w.read() as c:
        figs = _cast(c, chat)
    _need(w, *figs)
    if not packages.ready():
        raise ValueError("Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    with w.write() as c:
        chats.quiet(c, chat)
        if any(o.get("chat") == chat for o in _orders(c).values()):
            raise ValueError("Ein Bild ist schon unterwegs.")
        mark = _order(w, {"art": "szene", "chat": chat, "msg": mid, "text": _hash(m["text"])}, c=c)
    _oops.pop((w.id, "szene", chat), None)
    _go(w, mark)
    chats.changed(w.id, chat)


def undraw(k: str, mid: int):
    """Bild zur Szene löschen. Der Beitrag bleibt."""
    from . import chats
    w, chat = chats.find(k)
    with w.write() as c:
        rows = c.execute("SELECT media.* FROM media JOIN message m ON m.media = media.id WHERE m.id = ? AND m.chat = ? AND m.kind = 'text' AND media.kind = 'szene'", (mid, chat)).fetchall()
        c.execute("UPDATE message SET media = NULL WHERE id = ? AND chat = ? AND kind = 'text'", (mid, chat))
        _rows_gone(c, rows)
    wipe(w)
    chats.changed(w.id, chat)


def cancel(k: str):
    """Foto oder Szenenbild dieses Chats abbrechen."""
    from . import chats
    w, chat = chats.find(k)
    with w.read() as c:
        marks = [(m, o) for m, o in _orders(c).items() if o.get("chat") == chat]
    for m, o in marks:
        if stop(w, m) and o["art"] == "foto":  # Sie hat es angekündigt: Dann soll sie wissen, dass keins ankam
            gone(w, chat, o["who"])


def _tell(srv, w: db.World, o: dict, stop_) -> dict | None:
    """Das Modell fasst die Szene in Stichworte. None: Dazu gibt es kein Bild."""
    with w.read() as c:
        me = people.me(c)
        ms = c.execute("SELECT m.text, m.sender, m.extra, p.name FROM message m LEFT JOIN person p ON p.id = m.sender WHERE m.chat = ? AND m.id <= ? AND m.deleted IS NULL AND m.kind = 'text' AND COALESCE(json_extract(m.extra, '$.schutz'), 'ok') = 'ok' ORDER BY m.id DESC LIMIT 4",
                       (o["chat"], o["msg"])).fetchall()[::-1]
        figs = {f["name"]: f for f in (people.figure(c, i) for i in people.members(c, o["chat"]))}
        where = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (o["chat"],)).fetchone()[0]).get("szene", "")
    if not ms or not figs:
        return None
    unread = [m["text"] for m in ms if "schutz" not in (x := json.loads(m["extra"])) and (m["sender"] == me["id"] or x.get("geändert"))] + [where]
    if (t := "\n\n".join(t for t in unread if t)) and guard.judge(srv, t, always=True).level != "ok":  # geändert oder noch nie beantwortet: Das hat noch niemand gelesen
        return None
    wrote = ms[-1]["name"] if ms[-1]["name"] in figs else next((m["name"] for m in reversed(ms) if m["name"] in figs), next(iter(figs)))
    q = (f"Ein Ausschnitt aus einer erfundenen Geschichte.{' Anfang der Szene: ' + where[:500] if where else ''}\n\n" + "\n\n".join(f"{m['name']}: {m['text'][-900:]}" for m in ms)
         + f"\n\nEin Zeichner malt ein Bild zum letzten Beitrag. Zu sehen ist genau eine Figur, {me['name']} ist nie im Bild. Schreib ihm Stichworte auf Englisch, jeweils mit Kommas getrennt, ohne Namen und ohne ganze Sätze.\n"
         f"figur: wer zu sehen ist (am besten {wrote}, wenn nichts dagegen spricht)\ntun: drei bis sechs Stichworte: was die Figur gerade tut, Haltung, Blick, was sie in der Hand hält\nort: drei bis fünf Stichworte zum Ort und zur Umgebung\nlicht: zwei Stichworte zu Licht und Stimmung\nmiene, blick: aus der Liste, passend zu dem, was die Figur gerade fühlt\n"
         "echte_person: wahr, wenn eine bekannte oder wirklich lebende Person zu sehen sein oder das Bild ihr ähneln soll. Sonst falsch.\n"
         "Alles bleibt jugendfrei: Die Figur ist erwachsen und vollständig angezogen, keine Anspielungen, keine Kinder. Ist die Stelle heikel, nimm einen ruhigen Augenblick davor.")
    part = lambda n: {"type": "string", "maxLength": n}  # noqa: E731
    schema = {"type": "object", "properties": {"figur": {"type": "string", "enum": list(figs)}, "tun": part(150), "ort": part(110), "licht": part(60)} | regie.fields("miene", "blick") | {"echte_person": {"type": "boolean"}}, "required": ["figur", "tun", "ort", "licht", "miene", "blick", "echte_person"], "additionalProperties": False}
    for seed in (1, 2):
        d = srv.ask_json([{"role": "user", "content": q}], schema, n=200, temp=0.4, seed=seed + int(o["at"]) % 1000)
        if stop_():
            raise llm.Interrupted
        if not isinstance(d, dict) or d.get("figur") not in figs or not all(isinstance(d.get(k), str) for k in ("tun", "ort", "licht")) or d.get("echte_person") is not False:
            continue
        fig = figs[d["figur"]]
        if _looks(srv, w, fig) and _proper(srv, f"{d['tun']}, {d['ort']}, {d['licht']}"):
            return {"who": fig["id"], "tun": studio.scene_words(d["tun"]), "ort": studio.words(d["ort"], 110), "licht": studio.words(d["licht"], 60), "regie": regie.pick({k: d.get(k) for k in ("miene", "blick")})}
    return None


# ------------------------------------------------------------------ Profilbilder
def _figure(wid: str, pid: int) -> tuple[db.World, dict]:
    if wid not in dict(db.worlds()):
        raise KeyError(wid)
    w = db.world(wid)
    with w.read() as c:
        fig = people.figure(c, pid)
    if fig["archived"]:
        raise KeyError(pid)
    return w, fig


def _shown(picture: str | None) -> int:
    """Nummer des Bildes aus der Adresse in person.picture (0: keins)."""
    m = re.fullmatch(r"/api/chat/pic/[^/]+/(\d+)/klein", picture or "")
    return int(m[1]) if m else 0


def faces(wid: str, pid: int) -> dict:
    """Stand für das Fenster „Profilbild“."""
    w, fig = _figure(wid, pid)
    with w.read() as c:
        rows = [r for r in c.execute("SELECT id, file FROM media WHERE kind = 'portrait' AND person = ? ORDER BY id", (pid,)).fetchall() if _own(w, r["file"])]
        mark = next((m for m, o in _orders(c).items() if o["art"] == "portrait" and o["who"] == pid), None)
        work = _label(w, mark, _orders(c)[mark], fig["name"]) if mark else None
        now = _shown(fig["picture"])
        guest = now and _model_of(w, c, fig, False) is None
    return {"name": fig["name"], "picture": url(wid, now) if now else None, "guest": bool(guest), "faces": [{"id": r["id"], "url": url(wid, r["id"])} for r in rows if r["id"] != now], "work": work, "oops": None if mark else _said((wid, "portrait", pid)), "lack": lacks(w, fig), "style": "foto" if style(w, fig) else "anime"}


def propose(wid: str, pid: int):
    """Vier Profilbilder aus ihrem festen Aussehen malen."""
    w, fig = _figure(wid, pid)
    _need(w, fig)
    with w.write() as c:
        if any(o["art"] == "portrait" and o["who"] == pid for o in _orders(c).values()):
            return
        mark = _order(w, {"art": "portrait", "who": pid}, c=c)
    _oops.pop((wid, "portrait", pid), None)
    _go(w, mark)


def unpropose(wid: str, pid: int):
    w, _ = _figure(wid, pid)
    with w.read() as c:
        marks = [m for m, o in _orders(c).items() if o["art"] == "portrait" and o["who"] == pid]
    for m in marks:
        stop(w, m)


def choose(wid: str, pid: int, mid: int | None):
    """Dieses Bild wird das Profilbild und die Vorlage für spätere, die anderen gehen weg. None: wieder ohne Bild."""
    w, _ = _figure(wid, pid)
    with w.write() as c:
        rows = c.execute("SELECT * FROM media WHERE kind = 'portrait' AND person = ?", (pid,)).fetchall()
        if mid is not None and mid not in [r["id"] for r in rows if _own(w, r["file"])]:
            raise ValueError("Dieses Bild gibt es nicht mehr.")
        c.execute("UPDATE person SET picture = ? WHERE id = ?", (url(wid, mid, True) if mid is not None else None, pid))
        _rows_gone(c, [r for r in rows if r["id"] != mid])
    wipe(w)
    _changed(w, {"who": pid})


def _model_of(w: db.World, c, fig: dict, load: bool = True) -> Image.Image | Path | None:
    """Das gewählte Profilbild als Vorlage. Es kann nur eins sein, das hier gemalt wurde, nie ein fremdes Foto."""
    r = c.execute("SELECT file FROM media WHERE id = ? AND kind = 'portrait' AND person = ?", (_shown(fig["picture"]), fig["id"])).fetchone()
    p = _own(w, r["file"], True) if r else None
    if p is None or not load:
        return p
    with Image.open(p) as im:
        return im.convert("RGB")


# ------------------------------------------------------------------ malen (Arbeits-Thread der Engine)
@contextmanager
def _card(photo: bool, halt):
    """Die Karte für ein Bild: Sprachmodell und alles andere herunter, danach auch das eigene Modell wieder."""
    from .. import upscaler, video
    llm.LLM.stop()
    if ENGINE.pipe is not None or ENGINE.depth_estimator is not None or ENGINE.controlnets:
        ENGINE._free()
    video.unload()
    upscaler.release()
    s = studio.Studio(photo)
    try:
        s.open(halt)
        yield s
    finally:
        s.close()
        look.release()


def _back(before: tuple, job: dict):
    """Alles wieder wie vorher: das Modell der Bildseite oder das Sprachmodell. Wartet schon ein Bild oder eine Antwort, holt sich die ihres selbst."""
    talk, picture = before
    if _users_first() or job.get("yield"):
        return
    try:
        if picture and ENGINE.ckpt_name != picture:
            llm.LLM.stop()
            ENGINE._ensure_model({"message": ""}, picture)
        elif talk and not llm.LLM.alive():
            llm.LLM.begin()
            jobs.load(talk, _users_first)
    except (llm.NoRoom, llm.Interrupted):
        pass
    except Exception as e:  # noqa: BLE001 – das Bild ist fertig, und der Nächste lädt sich sein Modell ohnehin
        print("[Chat] Modell wieder laden:", type(e).__name__)


def _best(s, prompt: str, size: tuple, seed: int, halt, people_: int = 1, want: list | None = None):
    """Zwei malen, prüfen, das bessere nehmen. Ging keins durch, noch einmal bis zu zwei. want (regie.want): Was bestellt war, zählt mit; fehlt beiden zu viel,
    gibt es bis zu zwei weitere Versuche, in denen das Fehlende betont ist. Ebenso, wenn es nachts hell oder am Tag dunkel ist. → (Note, Bild, Startwert, was der Tagger sieht) oder None"""
    neg, best, had, lost, off = studio.negative(s.photo, people_ > 0, prompt), None, 0.0, [], False
    for n in range(4):
        if n >= 2 and best and not off and (not want or had >= regie.ENOUGH):
            break
        img = s.paint(regie.louder(prompt, lost) if n >= 2 and lost else prompt, neg, size, seed + n, halt, like=people_ > 0)
        r = look.check(img, s.photo, people_)
        if not r["ok"]:
            continue
        there, gone_ = regie.fit(want, r.get("tags") or {}) if want else (1.0, [])
        odd = studio.wrong_light(prompt, r.get("tags") or {})
        gone_ = gone_ + [p for p in prompt.split(", ") if odd and studio.at_night(p) is not None]
        note = r["note"] + 1.5 * (1 - there) + 2 * odd
        if best is None or note < best[0]:
            best, had, lost, off = (note, img, seed + n, r.get("tags") or {}), there, gone_, odd
    return best


def _paint_photo(w, mark, o, s, halt, fig, ref) -> bool:
    seed, thing = secrets.randbelow(2 ** 31 - 10), o["motiv"] == "sache"
    s.model_like(None if thing else ref)
    drawn = not s.photo and "regie" in o  # Aufträge von früher haben keine
    if drawn:
        prompt = regie.thing(o) if thing else regie.photo(fig, o)
    else:
        prompt = studio.thing_prompt(o, o["szene"], s.photo) if thing else studio.photo_prompt(fig, o, o["szene"], seed, s.photo)
    best, was = _best(s, prompt, studio.SIZE["sache" if thing else "foto"], seed, halt, 0 if thing else 1, regie.want(None if thing else fig, o) if drawn else None), o["was"]
    if best is None:  # zuletzt ein schlichtes Porträt
        if thing:
            s.model_like(ref)
        prompt, was, thing = studio.plain_prompt(fig, s.photo, o), PLAIN, False
        img = s.paint(prompt, studio.negative(s.photo, prompt=prompt), studio.SIZE["portrait"], seed + 9, halt)
        r = look.check(img, s.photo, 1)
        if not r["ok"]:
            return False
        best = r["note"], img, seed + 9
    else:
        if drawn:
            was = regie.about(o, was, best[3])
        if not thing:
            best = _refined(s, best, prompt, halt)
    img = best[1]
    with _files(w, (img, False)) as names, w.write() as c:
        if not _take(c, names, mark):
            return True  # gelöscht oder abgebrochen: nichts speichern, nichts melden
        n, t = clock.now(c), clock.real()
        mid = db.insert(c, "media", file=names[0], kind="foto", person=o["who"], about=was + ("" if thing else f". Kleidung: {o['an']}."), info={"w": img.width, "h": img.height}, w_at=n, at=t)
        db.insert(c, "message", chat=o["chat"], sender=o["who"], kind="bild", media=mid, turn=f"foto-{mark}", w_at=n, at=t, visible=t)
    return True


def _refined(s, best, prompt, halt):
    """Kleines Gesicht nachmalen. Auch das Ergebnis wird geprüft, sonst bleibt das erste."""
    img = s.refine(best[1], prompt, studio.negative(s.photo, prompt=prompt), best[2], halt)
    if img is not None and (r := look.check(img, s.photo, 1))["ok"] and r["note"] <= best[0] + 0.3:  # Neu ist nur das Gesicht, die Dinge bleiben, wo sie waren
        return r["note"], img, *best[2:]
    return best


def _paint_scene(w, mark, o, s, halt, fig, ref) -> bool:
    seed = secrets.randbelow(2 ** 31 - 10)
    s.model_like(ref)
    shine = o["licht"]
    if real(w):  # Treffen im Alltag: Tageszeit und Kleidung kommen aus der Welt
        with w.read() as c:
            n = clock.now(c)
            shine = {"tag": "daylight", "dämmerung": "dusk", "nacht": "night, warm lamp light"}[studio.light(n)] + ", " + studio.setting(c, fig, people.me(c), n)["kleid"]
    drawn = not s.photo and "regie" in o
    prompt = regie.tale(fig, o, shine, real(w)) if drawn else studio.tale_prompt(fig, s.photo, o["tun"], o["ort"], shine, real(w))
    best = _best(s, prompt, studio.SIZE["szene"], seed, halt, want=regie.want(fig, o) if drawn else None)
    if best is None:
        return False
    img = _refined(s, best, prompt, halt)[1]
    with _files(w, (img, False)) as names, w.write() as c:
        if not _take(c, names, mark):
            return True
        old = c.execute("SELECT media.* FROM media JOIN message m ON m.media = media.id WHERE m.id = ?", (o["msg"],)).fetchall()
        mid = db.insert(c, "media", file=names[0], kind="szene", person=fig["id"], about=f"Bild zur Szene mit {fig['name']}", info={"w": img.width, "h": img.height, "text": o["text"]}, w_at=clock.now(c), at=clock.real())
        c.execute("UPDATE message SET media = ? WHERE id = ?", (mid, o["msg"]))
        _rows_gone(c, old)
    return True


def _paint_faces(w, mark, o, s, halt, fig, _ref) -> bool:
    s.model_like(None)
    seed, good, spare, wear = secrets.randbelow(2 ** 31 - 100), [], [], None
    looks = [] if s.photo else regie.looks(fig)
    if real(w):
        with w.read() as c:
            wear = studio.setting(c, fig, people.me(c), clock.now(c))
    full = studio.finds_faces() and shape.body(fig["card"].get("bau") or {})  # jedes zweite bis zu den Knien
    for n in range(TRIES):
        _steps[mark] = f"{min(len(good) + 1, FACES)} von {FACES}"
        prompt = studio.portrait_prompt(fig, s.photo, n, wear, full and n % 2 == 1)
        img = s.paint(prompt, studio.negative(s.photo), studio.SIZE["portrait"], seed + n, halt)
        if (r := look.check(img, s.photo, 1))["ok"]:
            img = _refined(s, (r["note"], img, seed + n), prompt, halt)[1] if full and n % 2 else img
            (good if not looks or not r.get("tags") or regie.fit(looks, r["tags"])[0] >= regie.ENOUGH else spare).append(img)  # falsche Haarfarbe, keine Brille: nur, wenn sonst zu wenige da sind
        if len(good) == FACES:
            break
    good += spare[:FACES - len(good)]
    if not good:
        return False
    small = [s.head(img, 2.2).resize((256, 256), Image.LANCZOS) for img in good]
    with _files(w, *((img, False) for img in good), *((img, True) for img in small)) as names, w.write() as c:
        if not _take(c, names, mark):
            return True
        now = _shown(people.figure(c, fig["id"])["picture"])
        _rows_gone(c, [r for r in c.execute("SELECT * FROM media WHERE kind = 'portrait' AND person = ?", (fig["id"],)).fetchall() if r["id"] != now])
        for i, img in enumerate(good):
            db.insert(c, "media", file=names[i], kind="portrait", person=fig["id"], about="", info={"w": img.width, "h": img.height, "klein": names[len(good) + i]}, w_at=clock.now(c), at=clock.real())
    return True


_PAINT = {"foto": _paint_photo, "szene": _paint_scene, "portrait": _paint_faces}


def _texts(w: db.World, mark: str, o: dict, halt) -> dict | None:
    """Was vor dem Malen noch das Sprachmodell braucht: Stichworte zur Szene, das Aussehen eigener Figuren. None: Dazu gibt es kein Bild."""
    from . import chats
    if o["art"] == "szene" and "tun" not in o:
        d = _tell(jobs.load(chats._model(w), halt), w, o, halt)
        if d is None:
            return None
        with w.write() as c:  # Muss es noch einmal warten, wird nicht noch einmal gefragt
            b = _book(c)
            if mark in b["auftrag"]:
                b["auftrag"][mark] |= d
                db.set_meta(c, "fotos", b)
        o = o | d
    with w.read() as c:  # Das Aussehen kann sich seit der Bestellung geändert haben
        fig = people.figure(c, o["who"])
    look_ = fig["card"].get("aussehen")
    if look_ and not fig["card"].get("vorlage") and (w.get("fotos") or {}).get("geprüft", {}).get(str(fig["id"])) != _hash(look_) and not _looks(jobs.load(chats._model(w), halt), w, fig):
        return None
    return o


def _later(w: db.World, mark: str, low: bool):
    """Ein Bild des Nutzers geht vor: hinten wieder anstellen. Leise Aufträge schickt erst der Taktgeber wieder los."""
    with _lock:
        _jobs.pop(mark, None)
    _steps.pop(mark, None)
    if not low:
        _go(w, mark)


def _job(job: dict, cancelled):
    mark, low = job["params"]["mark"], job["prio"] == LOW
    with _lock:
        if _jobs.get(mark) != job["id"]:
            return
    w = db.world(job["params"]["welt"])
    with w.read() as c:
        o = _orders(c).get(mark)
        ok = o is not None and w.id in dict(db.worlds()) and _valid(c, o)
    if not ok:
        _forget(w, mark)
        return
    while time.time() - ENGINE.worked < 2 and not _users_first() and not cancelled():  # Endlos und Comic schicken das nächste Bild erst, wenn das vorige fertig ist
        time.sleep(0.1)
    if _users_first() or low and not _idle():
        return _later(w, mark, low)
    before = llm.LLM.model if llm.LLM.alive() else None, ENGINE.ckpt_name if ENGINE.pipe is not None else None
    seen = []

    def halt() -> bool:
        """Einmal ja bleibt ja. Nähme der Nutzer sein Bild gleich wieder aus der Schlange, gälte sonst ein halbfertiges als fertig."""
        if not seen and (cancelled() or _users_first()):
            seen.append(True)
        return bool(seen)
    try:
        if packages.blocked():
            raise look.Missing
        o = _texts(w, mark, o, halt)
        if o is None:
            _miss(w, mark, "Dazu gibt es kein Bild.")
        else:
            with w.read() as c:
                fig = people.figure(c, o["who"])
                ref = _model_of(w, c, fig) if o["art"] != "portrait" else None
            if lacks(w, fig):  # Welche Figur auf das Szenenbild kommt, steht erst jetzt fest
                raise look.Missing
            with _card(style(w, fig), halt) as s:
                done = _PAINT[o["art"]](w, mark, o, s, halt, fig, ref)
            if done:
                _steps.pop(mark, None)
                _changed(w, o)
            else:
                _miss(w, mark)
    except llm.Died:
        raise
    except llm.Interrupted:
        if cancelled():  # abgebrochen, oder im Hintergrund unterbrochen: Dann kommt der Auftrag von selbst wieder
            _back(before, job)
            raise
        return _later(w, mark, low)
    except llm.NoRoom:
        _miss(w, mark, "Auf der Grafikkarte ist gerade kein Platz. Versuch es später noch einmal.")
    except Exception as e:  # noqa: BLE001 – ohne Einzelheiten: Eine Fehlermeldung der Bildmodelle könnte den Auftrag enthalten
        print("[Chat] Bild:", type(e).__name__)
        _miss(w, mark)
    _back(before, job)


def _over(job: dict):
    """Aufgabe endgültig zu Ende. Steht der Auftrag dann noch da, ist nichts daraus geworden."""
    mark = job["params"]["mark"]
    with _lock:
        if _jobs.get(mark) != job["id"]:
            return  # hat sich hinten wieder angestellt oder wurde abgebrochen
        _jobs.pop(mark)
    _steps.pop(mark, None)
    try:
        _miss(db.world(job["params"]["welt"]), mark)
    except KeyError:
        pass  # diese Welt wurde gelöscht


jobs.HANDLERS["foto"], jobs.FINISHED["foto"] = _job, _over
