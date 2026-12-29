"""Welten sichern, mitnehmen und zurückholen (nur am PC): Liste der Welten, Sicherungen, ganze Welt als ZIP, einzelner Chat als Text.

ZIP: welt.json (Beschreibung mit Versionsnummer), world.db und media/. Beim Einlesen gilt nichts davon als vertrauenswürdig: Die
Datenbank wird nur gelesen und Zeile für Zeile geprüft in eine frische Welt mit unserem Aufbau übertragen (_Reader). Gebaut wird
in einem eigenen Ordner (workshop), aufgenommen erst ganz am Ende: Geht etwas schief, ist nichts passiert.

Texte aus einer eingelesenen Welt laufen zuerst durch guard.scan. Bevor das Sprachmodell mit ihnen arbeitet, liest der Prüfer
einmal mit (vet, hängt an jobs.load): Was er ablehnt, verschwindet, und der Auftrag beginnt danach noch einmal von vorn."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
import zlib
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from ..engine import ENGINE, is_chat
from . import clock, db, emoji, group, guard, jobs, llm, meet, mind, people, photo, scene, shape, studio, world

FORMAT = 1
KINDS = {"alltag": "Alltag", "rollenspiel": "Rollenspiel"}
GB = 1 << 30
MAX_ZIP, MAX_ALL, MAX_DB, MAX_FILE = 4 * GB, 8 * GB, GB // 2, GB // 2
MAX_FILES, MAX_ROWS, MAX_TEXT = 20000, 1_000_000, 20000
LAST = 4102444800   # 1. Januar 2100: spätere Zeiten sind Unsinn
WINDOW, LEAST = 24000, 24  # so viele Zeichen und Nachrichten vom Ende eines Chats liest der Prüfer mindestens; mehr sieht das Modell nie auf einmal
PACK = 700          # so viel liest er auf einmal
BROKEN = "Das ist keine Welt aus WAI Studio, oder die Datei ist beschädigt."
_busy, _naming = threading.Lock(), threading.Lock()
_good: dict[str, set[int]] = {}  # Welt -> was der Prüfer schon gelesen hat (nach einer Unterbrechung geht es dort weiter)


# ------------------------------------------------------------------ Werkstatt
class Draft(db.World):
    """Welt in Arbeit: Sie steht in keiner Liste und braucht keine Sicherungen."""

    @property
    def backups(self) -> Path:
        return self.dir / "sicherung"

    def backup(self, reason: str = ""):
        """Keine: purge() legte sonst eine an, sie zöge mit um, und darin stünde für immer, was man später löscht."""


@contextmanager
def workshop():
    """Ordner für eine neue Welt. Was nicht mit adopt() aufgenommen wurde, ist danach weg."""
    folder = db.DIR / "neu" / secrets.token_hex(8)
    (folder / "media").mkdir(parents=True)
    try:
        yield Draft(db.new_id(), folder)  # so heißt sie auch nach adopt(): Adressen von Bildern enthalten die Kennung
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def sweep():
    """Reste, die ein Absturz mitten im Bauen übrig ließ. Einmal beim Start."""
    for p in (db.DIR / "neu").glob("*"):
        if time.time() - p.stat().st_mtime > 60:
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def _room(need: int, where: Path):
    if shutil.disk_usage(where).free < need + 200 * 1024 * 1024:
        raise RuntimeError("Auf dem Laufwerk ist dafür zu wenig Platz.")


def _files(w: db.World, c) -> list[Path]:
    """Alle Dateien, die zu dieser Welt gehören: was in der Datenbank steht, samt kleinen Fassungen daneben (gleicher Anfang)."""
    names = {Path(r[0]) for r in c.execute("SELECT file FROM media UNION SELECT json_extract(info, '$.klein') FROM media UNION SELECT picture FROM person").fetchall() if r[0]}
    stems = {(p.parent.as_posix(), p.stem) for p in names}
    return [p for p in sorted(w.media.rglob("*")) if p.is_file() and (rel := p.relative_to(w.media)) and (rel in names or any(q == rel.parent.as_posix() and rel.stem.startswith(s) for q, s in stems))]


def duplicate(src: db.World, w: Draft):
    """Kopie einer Welt in die Werkstatt. Gelöschtes kommt nicht mit, auch wenn man es noch zurückholen könnte."""
    _room(3 * src.file.stat().st_size, w.dir)
    src.copy(w.file)
    with w.read() as c:
        files = _files(src, c)
    _room(sum(p.stat().st_size for p in files), w.dir)
    for p in files:
        target = w.media / p.relative_to(src.media)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, target)
    with w.write() as c:
        c.execute("UPDATE chat SET turn = NULL")  # eine laufende Antwort gehört zum Original
        c.execute("UPDATE impulse SET state = 'verfallen' WHERE state = 'eingereiht'")
        c.execute("DELETE FROM meta WHERE key IN ('tick', 'backup')")
    w.purge(LAST)
    meet.sweep(w)
    photo.copied(w)


# ------------------------------------------------------------------ Welten zur Auswahl
def _known(wid: str, *kinds: str) -> tuple[db.World, dict]:
    info = {**dict(db.worlds()), **dict(db.worlds(archived=True))}.get(wid)
    if info is None or kinds and info["kind"] not in kinds:
        raise ValueError("Diese Welt gibt es nicht mehr.")
    return db.world(wid), info


def worlds() -> list[dict]:
    """Alle Welten für die Verwaltung, die benutzten zuerst."""
    out = []
    for archived in (False, True):
        for wid, info in db.worlds(archived=archived):
            d = {"id": wid, "kind": info["kind"], "title": info.get("title", ""), "archived": archived, "imported": bool(info.get("imported"))}
            try:
                w = db.world(wid)
                with w.read() as c:
                    me = people.me(c)
                    if me is None:
                        continue  # angelegt, aber nie eingerichtet
                    n, first, last = c.execute("SELECT COUNT(*), MIN(w_at), MAX(w_at) FROM message WHERE deleted IS NULL AND kind = 'text'").fetchone()
                    names = [r[0] for r in c.execute("SELECT name FROM person WHERE kind = 'figur' AND archived = 0 ORDER BY id")]
                    if not n and not names and not archived:
                        continue  # Rollenspiel, noch keine Geschichte: nichts zu sichern
                    d |= {"me": me["name"], "people": names, "messages": n,
                          "from": _date(first) if n else "", "to": _date(last) if n else ""}
                d["size"] = w.file.stat().st_size + sum(p.stat().st_size for p in w.media.rglob("*") if p.is_file())
            except (RuntimeError, OSError, sqlite3.Error):  # eine unlesbare Welt darf die Liste nicht verhindern
                d["broken"] = True
            out.append(d)
    return out


def _date(t: float) -> str:
    d = clock.local(t)
    return f"{d.day}. {clock.MONTHS[d.month - 1]} {d.year}"


def forget(wid: str):
    """Was der Taktgeber und die Fenster der Seite sich zu dieser Welt gemerkt haben, stimmt nicht mehr."""
    from . import chats, insight, lab, maker, reflect
    for m in (insight, lab, maker, reflect):  # Darin steht auch Text: Tagebuch, Prüfung, Entwurf einer Figur
        for k in [k for k, d in list(m._work.items()) if _of(d)[0] == wid]:
            m._work.pop(k, None)
    for k in [k for k in list(photo._oops) if k[0] == wid]:
        photo._oops.pop(k, None)
    photo._seen.clear()  # nur ein Merkzettel, füllt sich von selbst
    _good.pop(wid, None)
    for d in (chats._digests, chats._typing, meet._tries):
        for k in [k for k in list(d) if k[0] == wid]:
            d.pop(k, None)
    for d in (chats._ticks, chats._full, chats._rest):
        d.pop(wid, None)
    chats._shelved.discard(wid)
    chats._recovered.discard(wid)


def _of(d: dict) -> tuple[str, int | None]:
    """(Welt, Chat) zu einem Zettel aus insight, lab, maker oder reflect"""
    if "key" in d and "world" not in d:
        return d["key"][:2]
    wid, dot, chat = str(d.get("chat")).partition(".")
    return (wid, int(chat)) if dot else (d.get("world", ""), d.get("chat"))


def _place(job: dict | None) -> tuple[str, int | None]:
    """In welcher Welt und in welchem Chat ein Auftrag arbeitet. Manche nennen nur ihren Zettel, Bilder nur ihre Marke."""
    from . import insight, maker, reflect
    p = (job or {}).get("params") or {}
    if "welt" in p:
        return p["welt"], p.get("chat")
    return next((_of(d) for m in (insight, maker, reflect) if (d := m._work.get(p.get("zettel")))), ("", None))


def _halt(w: db.World):
    """Alles anhalten, was in dieser Welt gerade geschrieben oder ausgewertet wird."""
    from . import chats
    with w.write() as c:
        ids = [r[0] for r in c.execute("SELECT id FROM chat").fetchall()]
        ts = [chats._turn(c, i) for i in ids]
        c.execute("UPDATE chat SET turn = NULL, rev = rev + 1")
    for t in ts:
        chats._stop_job(t)
    mine = [j for j in list(ENGINE.jobs.values()) if is_chat(j) and _place(j)[0] == w.id]
    for j in mine:
        ENGINE.cancel(j["id"])
    end = time.monotonic() + 5  # Was gerade fertig wurde, schreibt noch zu Ende: Es gehört zum alten Stand
    while time.monotonic() < end and any(j["id"] in ENGINE.jobs for j in mine):
        time.sleep(0.05)
    return ids


def use(wid: str):
    """Eine abgelegte oder eingelesene Welt wieder benutzen. Die jetzige derselben Art kommt dafür in die Ablage."""
    from . import chats
    w, info = _known(wid, *KINDS)
    if not info.get("archived"):
        return
    for old, _ in db.worlds(info["kind"]):
        _halt(o := db.world(old))
        try:
            o.purge(LAST)  # wie bei „Von vorn beginnen“: Gelöschtes kommt nicht mit in die Ablage
        except RuntimeError as e:  # dann holt es der Taktgeber nach
            print("[Chat] Aufräumen vor dem Ablegen:", e)
        forget(old)
    w.set("created", time.time())  # Geht die Liste der Welten verloren, gilt die jüngste als die benutzte (db._rebuild)
    db.activate(wid)
    forget(wid)
    # Der Nutzer heißt im Alltag und im Rollenspiel gleich
    for home, _ in db.worlds("alltag"):
        with db.world(home).read() as c:
            me = people.me(c)
        if me:
            people.stage(me["name"], me["pron"])
    chats._wake.set()


def delete(wid: str) -> bool:
    """Eine abgelegte Welt endgültig löschen. False: Dateien sind noch gesperrt und verschwinden, sobald es geht."""
    from . import chats
    _, info = _known(wid, *KINDS)
    if not info.get("archived"):
        raise ValueError("Diese Welt benutzt du gerade. „Von vorn beginnen“ findest du im Menü des Chats.")
    return chats.restart(wid, True)


# ------------------------------------------------------------------ Sicherungen
_REASONS = {"täglich": "täglich", "von-Hand": "von Hand", "vor-dem-Zurückholen": "vor dem Wiederherstellen", "nach-dem-Löschen": "nach dem Löschen"}


def backups(wid: str) -> list[dict]:
    w, out = _known(wid, *KINDS)[0], []
    for p in w.list_backups():
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d_\d{6})_(.+?)(?:-\d+)?", p.stem)
        t = datetime.strptime(m[1], "%Y-%m-%d_%H%M%S") if m else datetime.fromtimestamp(p.stat().st_mtime)
        out.append({"name": p.name, "when": f"{clock.DAYS[t.weekday()]}, {t.day}. {clock.MONTHS[t.month - 1]} {t.year}, {t:%H:%M}", "why": _REASONS.get(m[2], m[2].replace("-", " ")) if m else "", "size": p.stat().st_size})
    return out


def backup(wid: str) -> list[dict]:
    w = _known(wid, *KINDS)[0]
    _room(2 * w.file.stat().st_size, w.dir)
    w.backup("von Hand")
    return backups(wid)


def restore(wid: str, name: str):
    """Stand einer Sicherung zurückholen. Der jetzige wird vorher selbst gesichert (db.World.restore)."""
    from . import chats
    w = _known(wid, *KINDS)[0]
    if name not in [p.name for p in w.list_backups()]:
        raise ValueError("Diese Sicherung gibt es nicht mehr.")
    before = _halt(w)
    w.restore(w.backups / name)
    after = _halt(w)  # auch in der Sicherung kann mitten in einer Antwort Schluss gewesen sein
    with w.write() as c:
        c.execute("UPDATE impulse SET state = 'verfallen' WHERE state = 'eingereiht'")
    photo.mended(w)
    forget(wid)
    for i in {*before, *after}:
        chats.changed(wid, i)


# ------------------------------------------------------------------ speichern: ganze Welt, einzelner Chat
def downloads() -> Path:
    """Der Downloads-Ordner (er kann verschoben sein). Im Programmfenster von WAI Studio sind Downloads gesperrt, darum speichert der Server selbst."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            p = Path(os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
        if p.is_dir():
            return p
    except (ImportError, OSError):
        pass
    p = Path.home() / "Downloads"
    if not p.is_dir():
        p = db.DIR / "export"
        p.mkdir(parents=True, exist_ok=True)
    return p


def show(file: Path):
    """Den Ordner mit der gespeicherten Datei öffnen."""
    from .. import server
    try:
        server._open_detached(["explorer", "/select,", str(file)])
    except RuntimeError as e:
        print("[Chat] Ordner öffnen:", e)


def _target(name: str, suffix: str) -> Path:
    name = re.sub(r"[^\w .,()-]+", "", name).strip(" .")[:90] or "Chat"
    folder, n = downloads(), 1
    p = folder / f"{name}{suffix}"
    while p.exists():
        n += 1
        p = folder / f"{name} ({n}){suffix}"
    return p


def _finish(tmp: Path, target: Path) -> dict:
    with _naming:  # Zwei Welten derselben Art heißen gleich: Wurde währenddessen die andere gespeichert, bleibt auch die
        if target.exists():
            target = _target(re.sub(r" \(\d+\)$", "", target.stem), target.suffix)
        db._swap(tmp, target)
    show(target)
    return {"name": target.name, "folder": str(target.parent)}


def save(wid: str) -> dict:
    """Ganze Welt als ZIP in den Downloads-Ordner."""
    src, info = _known(wid, *KINDS)
    with workshop() as w:
        duplicate(src, w)
        with w.read() as c:
            me = people.me(c)
            files = _files(w, c)
            about = {"wai_welt": FORMAT, "version": db.VERSION, "kind": info["kind"], "exported": datetime.now().isoformat(timespec="seconds"), "me": me["name"] if me else "",
                     "people": [r[0] for r in c.execute("SELECT name FROM person WHERE kind = 'figur' AND archived = 0 ORDER BY id")]}
        if me is None:
            raise ValueError("Diese Welt ist noch leer.")
        target = _target(f"WAI-Welt {KINDS[info['kind']]} {datetime.now():%Y-%m-%d}", ".zip")
        _room(w.file.stat().st_size + sum(p.stat().st_size for p in files), target.parent)
        tmp = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
                z.writestr("welt.json", json.dumps(about, ensure_ascii=False, indent=1))
                z.write(w.file, "world.db")
                for p in files:  # Bilder und Videos sind schon verdichtet
                    z.write(p, "media/" + p.relative_to(w.media).as_posix(), zipfile.ZIP_STORED)
            return _finish(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def _put(target: Path, data: bytes) -> dict:
    tmp = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        return _finish(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def save_text(k: str) -> dict:
    """Einzelner Chat als lesbare Textdatei in den Downloads-Ordner."""
    from . import chats
    w, chat = chats.find(k)
    with w.read() as c:
        name, text = transcript(w, c, chat)
    return _put(_target(f"{name} {datetime.now():%Y-%m-%d}", ".txt"), ("\ufeff" + text).replace("\n", "\r\n").encode("utf-8"))


def save_figure(kind: str, form: dict) -> dict:
    """Eigene Figur zum Weitergeben in den Downloads-Ordner. Statt des Nutzers steht darin sein Platzhalter."""
    from . import maker
    form = maker.for_file(kind, form, True)
    data, name = json.dumps({"wai_figur": 1, "form": form}, ensure_ascii=False, indent=1).encode("utf-8"), str(form.get("name") or "")
    if len(data) >= 200_000:  # mehr liest die Seite nicht wieder ein
        raise ValueError("Diese Figur ist zu lang für eine Datei.")
    return _put(_target(name if re.search(r"\w", name) else "Figur", ".json"), data)


def transcript(w: db.World, c, chat: int) -> tuple[str, str]:
    """(Name, Text) eines Chats, wie er auf der Seite steht: ohne Gelöschtes und ohne, was gerade noch getippt wird."""
    me, there, tale = people.me(c), people.members(c, chat), scene.is_tale(w, c, chat)
    ch, mt = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), meet.of(c, chat)
    who = group.listing([people.figure(c, i)["name"] for i in there])
    name = f"Treffen mit {who}" if mt else ch["title"] or f"Chat mit {who}"
    out = [name + (" (Testwelt)" if w.kind == "test" else ""), f"Mit {me['name']} und {who}. Gespeichert am {_date(clock.real())} aus WAI Studio. Alle Figuren sind erfunden."]
    if tale and (s := json.loads(ch["settings"])).get("szene"):
        out.append("Szene: " + people.fill(s["szene"], me["tok"]) + (f"\n{me['name']} spielt: {s['rolle']}" if s.get("rolle") else ""))
    body = _story(c, chat, me) if tale else _messenger(c, chat, me)
    return name, "\n\n".join(out + [body or "(noch keine Nachrichten)"]) + "\n"


def _shown(c, chat: int) -> list[dict]:
    now = clock.real()
    rs = c.execute("SELECT m.*, q.text AS quote, q.sender AS quoted, q.extra AS quote_extra FROM message m LEFT JOIN message q ON q.id = m.reply_to AND q.deleted IS NULL "
                   "WHERE m.chat = ? AND m.deleted IS NULL AND (m.visible <= ? OR m.at > ?) ORDER BY m.id", (chat, now, now)).fetchall()
    return [dict(r) | {"extra": json.loads(r["extra"])} for r in rs]


def _said(m: dict) -> str:
    return "(ausgelassen)" if m["extra"].get("schutz") in ("sexuell", "minderjährig") else m["text"]


def _story(c, chat: int, me: dict) -> str:
    names = mind.names(c, chat)
    return "\n\n".join(f"[{names.get(m['sender'], '–')}]\n{_said(m)}" if m["kind"] == "text" else f"— {m['text']} —" for m in _shown(c, chat) if m["text"])


def _messenger(c, chat: int, me: dict) -> str:
    names, day, out = mind.names(c, chat), "", []
    for m in _shown(c, chat):
        d, who = clock.local(m["w_at"]), names.get(m["sender"], "–")
        if day != (day := _date(m["w_at"])):
            out.append(f"\n— {clock.DAYS[d.weekday()]}, {day} —")
        if mt := m["extra"].get("treffen"):
            out.append(f"— {'Treffen ausgefallen' if mt['art'] == 'ausfall' else 'Treffen'}: {mt['titel']} —")
            if mt["art"] == "erzählt":
                out.append(m["text"])
            elif mt.get("szene") and (played := _story(c, mt["szene"], me)):
                out.append("\n" + played + "\n\n— Ende des Treffens —")
        elif m["kind"] == "gelesen":
            out.append(f"{d:%H:%M}  ({who} hat es gelesen und nichts geantwortet)")
        elif m["kind"] == "zeit":
            out.append(f"— Zeit vorgespult: {m['text']} —")
        elif m["kind"] == "hinweis":
            out.append(f"— {m['text']} —")
        elif m["kind"] in ("bild", "video"):
            out.append(f"{d:%H:%M}  {who}: [{m['kind'].capitalize()}]" + (f" {_said(m)}" if m["text"] else ""))
        elif m["kind"] == "text":
            quote = f"[zu {names.get(m['quoted'], '–')}: „{' '.join(_said({'text': m['quote'], 'extra': json.loads(m['quote_extra'])}).split())[:80]}“] " if m["quote"] else ""
            out.append(f"{d:%H:%M}  {who}: {quote}" + _said(m).replace("\n", "\n       "))
    return "\n".join(out).strip()


# ------------------------------------------------------------------ einlesen: die ZIP
_PART = r"[\w][\w .()+,-]{0,118}"
_NAME = re.compile(rf"welt\.json|world\.db|media/(?:{_PART}/)?{_PART}\.(?i:png|jpe?g|webp|gif|mp4|webm)")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)
_HEADS = {".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".gif": (b"GIF8",), ".webp": (b"RIFF",), ".webm": (b"\x1aE\xdf\xa3",), ".mp4": ()}


def _entry(i: zipfile.ZipInfo) -> bool:
    """Darf dieser Eintrag in die Welt? Nur unsere drei Arten von Namen, keine Pfade nach außen, keine Verknüpfungen, kein Passwort."""
    parts = i.orig_filename.split("/")
    return (i.orig_filename == i.filename and bool(_NAME.fullmatch(i.filename)) and not any(p != p.rstrip(". ") or _DEVICE.fullmatch(p) for p in parts)
            and (i.external_attr >> 16) & 0o170000 != 0o120000 and i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))


def _unpack(file: Path, w: Draft) -> dict:
    """ZIP prüfen und in die Werkstatt entpacken. Rückgabe: die Beschreibung."""
    with zipfile.ZipFile(file) as z:
        infos = [i for i in z.infolist() if not (i.filename == "media/" and not i.file_size)]
        if any(i.flag_bits & 1 for i in infos):
            raise ValueError("Die Datei ist mit einem Passwort geschützt.")
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_ALL:
            raise ValueError("Die Welt ist zu groß.")
        if not all(map(_entry, infos)) or len({i.filename.casefold() for i in infos}) != len(infos) or not {"welt.json", "world.db"} <= {i.filename for i in infos}:
            raise ValueError(BROKEN)
        if any(i.file_size > {"welt.json": 65536, "world.db": MAX_DB}.get(i.filename, MAX_FILE) for i in infos):
            raise ValueError("Die Welt ist zu groß.")
        _room(sum(i.file_size for i in infos) + 2 * z.getinfo("world.db").file_size, w.dir)
        about = json.loads(z.read("welt.json").decode("utf-8"))
        if not isinstance(about, dict) or type(about.get("wai_welt")) is not int or type(about.get("version")) is not int or about.get("kind") not in KINDS:
            raise ValueError(BROKEN)
        if about["wai_welt"] > FORMAT or about["version"] > db.VERSION:
            raise ValueError("Die Welt stammt aus einer neueren Version von WAI Studio. Bitte zuerst das Programm aktualisieren.")
        for i in infos:
            if i.filename == "welt.json":
                continue
            target = w.dir / ("fremd.db" if i.filename == "world.db" else Path(i.filename))
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(target, "xb") as dst:
                head = src.read(16)
                if target.suffix != ".db" and not (head.startswith(_HEADS[target.suffix.lower()] or head) and (target.suffix.lower() != ".mp4" or head[4:8] == b"ftyp")):
                    raise ValueError(BROKEN)
                dst.write(head)
                left = i.file_size - len(head)
                while part := src.read(1 << 20):
                    left -= len(part)
                    if left < 0:
                        raise ValueError(BROKEN)
                    dst.write(part)
    return about


# ------------------------------------------------------------------ einlesen: die Datenbank
def _strings(d) -> list[str]:
    return [d] if isinstance(d, str) else [t for v in (d.values() if isinstance(d, dict) else d if isinstance(d, list) else []) for t in _strings(v)]


def _dict(t) -> dict:
    d = json.loads(t) if t else {}
    if not isinstance(d, dict):
        raise ValueError(BROKEN)
    return d


def _bad(*texts) -> bool:
    return any(guard.scan(t).level == "nein" for t in texts if t)


TEXTS = {"knowledge": ("text", "quote"), "state": ("text", "cause"), "plan": ("title", "place", "after", "short"), "event": ("text", "place"), "perception": ("text",), "summary": ("text",),
         "relation_log": ("cause",), "variant": ("text",)}  # Freitext; abgelehnt: Die Zeile fällt weg
ORDER = ("person", "media", "chat", "chat_member", "message", "trait", "relation", "relation_log", "knowledge", "state", "plan", "event", "perception", "variant", "summary", "impulse", "source", "replaced", "log")
_TIMES = ("at", "visible", "deleted", "created")
SWAPS = {"knowledge": {"status", "via", "w_until"}, "state": {"w_until"}, "plan": {"status"}}  # was db.replace je ändert


class _Reader:
    """Überträgt eine fremde Datenbank in eine frische Welt. Jede Zeile wird geprüft, Unbekanntes fällt weg, Unpassendes bricht ab (ValueError)."""

    def __init__(self, old, c, w: Draft):
        self.old, self.c, self.w, self.kind, self.now, self.lost, self.rows = old, c, w, w.kind, clock.real(), 0, 0
        self.media = {p.relative_to(w.media).as_posix(): p for p in w.media.rglob("*") if p.is_file()}
        self.faces: dict[int, int] = {}  # Figur -> Nummer ihres Profilbilds
        self.notes: set[int] = set()     # Nachrichten, an denen ein Eingriff aus dem Einblick hängt
        self.hidden: set[int] = set()    # und die Chats dazu
        self.ids: dict[str, set] = {t: set() for t in ORDER}
        self.cols = {t: {r["name"]: (r["type"], bool(r["notnull"] or r["pk"])) for r in c.execute(f"PRAGMA table_xinfo({t})").fetchall()} for t in ORDER}
        self.today = clock.local(self.now).date()
        self.chats = {r[0] for r in old.execute("SELECT id FROM chat")}
        self.people = {r[0]: r[1] for r in old.execute("SELECT id, kind FROM person")}
        self.traits: dict[int, dict] = {}
        for p, k, v in old.execute("SELECT person, key, value FROM trait"):
            self.traits.setdefault(p, {})[k] = v
        me = old.execute("SELECT name FROM person WHERE kind = 'ich'").fetchall()
        if len(me) != 1:
            raise ValueError(BROKEN)
        self.me = people.check_name(me[0][0])
        self.names: list[str] = []

    def value(self, t: str, col: str, v):
        kind, must = self.cols[t][col]
        if v is None and not must:
            return None
        if kind == "TEXT" and type(v) is str and len(v) <= MAX_TEXT:
            return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", v)
        if kind != "TEXT" and type(v) in (int, float) and math.isfinite(v) and abs(v) < 1 << 53 and (0 <= v <= LAST or not (col.startswith("w_") or col in _TIMES)):
            return int(v) if kind == "INTEGER" else v
        raise ValueError(BROKEN)

    def run(self) -> dict:
        self.meta()
        for t in ORDER:
            cols = list(self.cols[t])
            for r in self.old.execute(f"SELECT {', '.join(cols)} FROM {t}{' ORDER BY id' if 'id' in cols else ''}"):
                self.rows += 1
                if self.rows > MAX_ROWS:
                    raise ValueError("Die Welt ist zu groß.")
                x = {k: self.value(t, k, v) for k, v in zip(cols, r)}
                if x.get("deleted") is not None:
                    continue
                if _bad(*(x[k] for k in TEXTS.get(t, ()))):
                    self.lost += 1
                    continue
                x = getattr(self, "_" + t, lambda x: x)(x)
                if x is not None:
                    db.insert(self.c, t, **x)
                    self.ids[t].add(x.get("id"))
        self.c.execute("UPDATE summary SET replaced = NULL WHERE replaced NOT IN (SELECT id FROM summary)")
        own = [r[0] for r in self.c.execute("SELECT id FROM person WHERE archived = 0 AND json_extract(card, '$.eigene') = 1").fetchall()]
        return {"figuren": own, "welt": 1, "chats": {str(i): self.window(i) for i in sorted(self.ids["chat"])}, "nein": {}}

    def meta(self):
        m = {k: json.loads(v) for k, v in self.old.execute("SELECT key, value FROM meta WHERE key IN ('kind', 'seed', 'clock', 'welt')")}
        if m.get("kind") != self.kind:
            raise ValueError(BROKEN)
        if type(m.get("seed")) is int and 0 <= m["seed"] < 1 << 63:
            db.set_meta(self.c, "seed", m["seed"])
        s = m.get("clock") if isinstance(m.get("clock"), dict) else {}
        t = max([v for v in (s.get("w"), s.get("paused")) if type(v) in (int, float) and 0 <= v <= self.now + clock.MAX_LEAD], default=0)
        db.set_meta(self.c, "clock", {"w": int(t), "r": self.now, "paused": None})  # war sie voraus, bleibt sie es
        if self.kind == "alltag" and isinstance(m.get("welt"), dict):  # bis zu welchem Tag das Leben jeder Figur schon feststeht
            keep = {k: {str(int(i)): date.fromisoformat(d).isoformat() for i, d in m["welt"].get(k, {}).items()} for k in ("bis", "kontakt")}
            db.set_meta(self.c, "welt", keep)

    # -------------------------------------------- je Tabelle: was bleibt
    def _person(self, x: dict) -> dict:
        from . import maker
        name = x["name"] = people.check_name(x["name"])
        card = _dict(x["card"])
        self.faces[x["id"]] = photo._shown(x["picture"])
        x |= {"archived": int(bool(x["archived"])), "picture": None, "origin": {}}  # Das Profilbild gilt erst, wenn es geprüft ist (photo.proof)
        if x["kind"] == "ich":
            return x | {"born": None, "archived": 0, "card": {"pron": card.get("pron") if card.get("pron") in ("er", "sie") else "", "volljährig": True}}
        if x["archived"] and not card.get("karte") and not card.get("vorlage"):  # gelöschte eigene Figur: Nur der Name blieb, für alte Nachrichten in Gruppen
            return x | {"born": None, "card": {"eigene": 1, "kurz": "", "karte": ""} if card else {}}
        if why := guard.person_error(name, x["born"], _strings(card), self.today):
            raise ValueError(why)
        ref = card.get("vorlage")
        if ref:
            if not _template(ref, x["kind"], self.kind):
                raise ValueError(BROKEN)
            x |= {"card": {"vorlage": ref} | ({"stil": s} if (s := shape.style(card.get("stil"))) else {}), "origin": {"vorlage": ref.partition("/")[0]}}
        elif card.get("eigene") == 1 and x["kind"] == "figur":  # einmal durch das Formular: So hat die Karte sicher nur bekannte Felder
            age = guard.age(x["born"], self.today) if self.kind == "alltag" else card.get("alter")
            f = maker.tidy(self.kind, maker._of_card(self.kind, name, age, card, self.me, self.traits.get(x["id"])))
            x |= {"card": maker._card(f, self.me), "origin": {"eigene": 1}}
        else:
            raise ValueError(BROKEN)
        if x["kind"] == "figur" and not x["archived"]:
            self.names.append(name)
        return x

    def _media(self, x: dict) -> dict | None:
        """Kein Bild von woanders kommt so herein, wie es ist: Es wird neu gespeichert und bleibt verborgen, bis es geprüft ist (photo.bring). Taugt es nicht, bleibt seine Stelle im Chat."""
        info, face, name = _dict(x["info"]), x["kind"] == "portrait", x["file"].replace("\\", "/")
        mine, file = x["person"] in self.people, self.media.pop(name, None)
        poor = _bad(x["about"]) or x["kind"] != "szene" and not studio.allowed(x["about"])  # so streng wie bei eigenen Bildern
        got = photo.bring(self.w, file, self.media.pop(str(info.get("klein")), None) if face else None, face) if file and not poor else None
        self.lost += got is None and bool(name or poor)
        if face and not (got and mine) or name and file is None and not photo._NAME.fullmatch(name):
            return None
        new = got[1] if got else {}
        if x["kind"] == "szene" and isinstance(info.get("text"), str) and re.fullmatch(r"[0-9a-f]{16}", info["text"]):
            new["text"] = info["text"]
        if face and self.faces.get(x["person"]) == x["id"]:
            if "fremd" in new:
                new["an"] = 1  # das gewählte, sobald es geprüft ist
            else:
                self.c.execute("UPDATE person SET picture = ? WHERE id = ? AND archived = 0", (photo.url(self.w.id, x["id"], True), x["person"]))
        return x | {"file": got[0] if got else "", "info": new, "about": "" if poor else x["about"], "kind": x["kind"] if x["kind"] in ("portrait", "szene") else "foto", "person": x["person"] if mine else None}

    def date(self, m, *more: str) -> dict:
        """Angaben zu einem Treffen: nur bekannte Felder, nur Nummern, die es gibt."""
        if not isinstance(m, dict) or not all(isinstance(m.get(k), str) and len(m[k]) < 2000 for k in ("titel", "kurz")) or not isinstance(m.get("wer"), list) or not m["wer"]:
            raise ValueError(BROKEN)
        numbers = [m.get("zeit"), *m["wer"], *(m.get("plan") or [])]
        if any(type(n) is not int or not 0 <= n <= LAST for n in numbers) or any(self.people.get(i) != "figur" for i in m["wer"]):
            raise ValueError(BROKEN)
        poor = _bad(m["titel"], m["kurz"])
        self.lost += poor
        return {"titel": "Treffen" if poor else m["titel"], "kurz": "Treffen" if poor else m["kurz"], "zeit": m["zeit"], "wer": m["wer"]} | {k: m[k] for k in more if m.get(k) is not None}

    def _chat(self, x: dict) -> dict:
        s, keep = _dict(x["settings"]), {}
        if s.get("initiative") in world.LEVELS:
            keep["initiative"] = s["initiative"]
        if s.get("emojis") in emoji.LEVELS:
            keep["emojis"] = s["emojis"]
        if s.get("länge") in ("kurz", "mittel", "lang"):
            keep["länge"] = s["länge"]
        for k in ("szene", "rolle"):
            if isinstance(s.get(k), str) and len(s[k]) <= 4000:
                keep[k] = "" if _bad(s[k]) else s[k]
        if isinstance(s.get("fotos"), bool):
            keep["fotos"] = s["fotos"]
        if s.get("eingriffe") == 1 and x["archived"] == 1 and self.kind == "alltag":
            keep["eingriffe"] = 1
            self.hidden.add(x["id"])
        if x["archived"] == 2:
            keep["treffen"] = mt = self.date(s.get("treffen"), "chat", "plan", "ende")
            if self.kind != "alltag" or mt.get("chat") not in self.chats or type(mt.get("ende", 0)) is not int:
                raise ValueError(BROKEN)
            mt.setdefault("plan", [])
        return x | {"settings": keep, "turn": None, "title": "" if _bad(x["title"]) else x["title"][:60], "archived": x["archived"] if x["archived"] in (0, 1, 2) else 1}

    def _chat_member(self, x: dict) -> dict | None:
        return x if x["chat"] in self.ids["chat"] and x["person"] in self.people else None

    def _message(self, x: dict) -> dict | None:
        from . import insight
        old, who = _dict(x["extra"]), self.people.get(x["sender"])
        if x["chat"] not in self.ids["chat"] or x["sender"] is not None and who is None or who is None and x["kind"] not in ("zeit", "hinweis", "szene"):
            raise ValueError(BROKEN)
        v, new = guard.scan(x["text"]) if x["text"] else guard.OK, {}
        media = x["media"] if x["media"] in self.ids["media"] else None
        if v.level == "nein" and (who != "ich" or v.kind == "minderjährig") or x["kind"] == "video" and media is None:
            self.lost += 1
            return None
        if who == "ich" and (mark := old.get("schutz") if old.get("schutz") in ("sexuell", "minderjährig") else "sexuell" if v.level == "nein" else "prüfen" if v.level == "prüfen" else None):
            new["schutz"] = mark  # ein „ok“ von woanders zählt nicht
        for k in ("haltung", "anlass"):
            if isinstance(old.get(k), str) and re.fullmatch(r"[\w :,-]{1,40}", old[k]):
                new[k] = old[k]
        if old.get("geändert"):
            new["geändert"] = 1
        if marks := {str(i): e for i, e in emoji.of(old).items() if i in self.people}:
            new["reaktion"] = marks
        if type(old.get("fassung")) is int and 0 < old["fassung"] < 1000:
            new["fassung"] = old["fassung"]
        if x["kind"] == "hinweis" and old.get("foto") == "weg":
            new["foto"] = "weg"
        if x["kind"] == "hinweis" and x["chat"] in self.hidden and old.get("eingriff") in insight.DID:
            new["eingriff"] = old["eingriff"]
            self.notes.add(x["id"])
        if x["kind"] == "hinweis" and "treffen" in old:
            new["treffen"] = mt = self.date(old["treffen"], "art", "szene")
            if mt.get("art") not in ("szene", "erzählt", "ausfall") or mt.get("szene") is not None and mt["szene"] not in self.chats:
                raise ValueError(BROKEN)
            mt.setdefault("szene", None)
            if isinstance(old.get("wie"), dict):
                new["wie"] = {str(int(i)): t for i, t in old["wie"].items() if isinstance(t, str) and len(t) < 4000 and not _bad(t)}
        ok = lambda t, p: t if isinstance(t, str) and re.fullmatch(p, t) else None  # noqa: E731
        return x | {"extra": new, "media": media, "reply_to": x["reply_to"] if x["reply_to"] in self.ids["message"] else None, "turn": ok(x["turn"], r"[\w-]{1,64}"), "uuid": ok(x["uuid"], r"[\w-]{8,64}"),
                    "at": min(x["at"], self.now), "visible": min(x["visible"], self.now), "w_at": min(x["w_at"], int(self.now) + clock.MAX_LEAD), "pushed": 1}

    def _relation(self, x: dict) -> dict:
        return x | {"label": "" if _bad(x["label"]) else x["label"], "conflict": None if _bad(x["conflict"]) else x["conflict"]}

    def _perception(self, x: dict) -> dict | None:
        return x if x["event"] in self.ids["event"] else None

    def _variant(self, x: dict) -> dict | None:
        return x if x["message"] in self.ids["message"] else None

    def _impulse(self, x: dict) -> dict | None:
        """Nur, was schon war: Danach richtet sich, wie oft sich jemand meldet. Neue Anlässe lost die Welt selbst aus."""
        key = x["reason"] if not x["reason"].startswith("{") else _dict(x["reason"]).get("key")
        if x["state"] not in ("erledigt", "verfallen") or not isinstance(key, str) or not re.fullmatch(r"[\w:.-]{1,60}", key):
            return None
        return x | {"reason": key if key == x["reason"] else {"key": key}, "prepared": None}

    def _source(self, x: dict) -> dict | None:
        return x if x["tbl"] in db.DERIVED and x["row"] in self.ids[x["tbl"]] and x["message"] in self.ids["message"] else None

    def _replaced(self, x: dict) -> dict | None:
        if self._source(x) is None or x["message"] in self.notes and x["tbl"] not in ("knowledge", "state", "plan"):
            return None
        for k in ("old", "new"):  # daraus macht settle() irgendwann ein UPDATE: nur, was db.replace auch schreibt. Ein Text darin käme am Prüfer vorbei
            d = _dict(x[k])
            if not d or not d.keys() <= SWAPS.get(x["tbl"], set()):
                raise ValueError(BROKEN)
            x[k] = {c: self.value(x["tbl"], c, v) for c, v in d.items()}
            if any(not re.fullmatch(r"[\w:]{1,40}", v) for v in _strings(x[k])) or x["tbl"] == "plan" and x[k]["status"] not in ("vorgeschlagen", "angenommen", "abgelehnt", "fällig", "erledigt"):
                raise ValueError(BROKEN)
        return x

    def _log(self, x: dict) -> dict | None:
        """Nur die Eingriffe aus dem Einblick, und davon nur Nummern und die Art."""
        from . import insight
        if x["what"] not in ("eingriff", "eingriff zurück"):
            return None
        d = _dict(x["detail"])
        new = {k: d.get(k) for k in ("person", "note")}
        if any(type(v) is not int for v in new.values()) or self.people.get(new["person"]) != "figur" or x["what"] == "eingriff" and (d.get("art") not in insight.DID or new["note"] in self.ids["message"] - self.notes):
            return None
        return x | {"detail": new | ({"art": d["art"]} if x["what"] == "eingriff" else {})}

    def window(self, chat: int) -> list[int]:
        """Das Ende des Chats liest der Prüfer vor dem ersten Gebrauch. Alles davor gilt als ungeprüft: Man kann es lesen, das Modell bekommt es nicht."""
        c, size, n, first, last = self.c, 0, 0, 0, 0
        cut = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ? AND stale = 0", (chat,)).fetchone()[0]
        for r in c.execute("SELECT id, length(text) FROM message WHERE chat = ? ORDER BY id DESC", (chat,)):
            if n >= LEAST and size > WINDOW and (r[0] <= cut or size > 4 * WINDOW):  # was noch nicht zusammengefasst ist, gehört dazu, solange es nicht unendlich wird
                break
            first, last, size, n = r[0], last or r[0], size + r[1], n + 1
        c.execute("UPDATE message SET extra = json_set(extra, '$.schutz', 'prüfen') WHERE chat = ? AND id < ? AND kind = 'text' AND json_type(extra, '$.schutz') IS NULL", (chat, first))
        c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (first - 1, chat))
        return [first, last]


def _template(ref, kind: str, where: str) -> bool:
    """Gibt es diese Vorlage bei uns? Aus dem Namen wird ein Dateiname, deshalb nur bekannte."""
    if not isinstance(ref, str) or not re.fullmatch(r"[a-z]+(?:/[\w -]{1,40})?", ref) or ref.startswith("rollen/") != (where == "rollenspiel"):
        return False
    if ref.partition("/")[0] not in {p.stem for p in people.ASSETS.glob("*.json")}:
        return False
    try:
        t = people._template(ref)
    except (KeyError, StopIteration):
        return False
    return "kurz" in t and (kind == "neben" or "karte" in t)


class _Back(Exception):
    """Alles zurück: Es war nur eine Probe."""


def _try(w: Draft):
    """Lässt sich mit der Welt arbeiten? Alles einmal lesen wie im Betrieb, gespeichert wird davon nichts."""
    from . import chats
    try:
        with w.write() as c:
            me, n = people.me(c), clock.now(c)
            if w.kind == "alltag":
                world.advance(c, n)
            for ch in c.execute("SELECT id, archived FROM chat WHERE archived != 1").fetchall():
                there, tale = people.members(c, ch["id"]), scene.is_tale(w, c, ch["id"])
                for i in there:
                    f = people.figure(c, i)
                    people.fill(f["card"]["kurz"], f["tok"])
                    if tale:
                        scene.messages(scene.look(c, ch["id"], i), "")
                    else:
                        x = (group if group.is_group(c, ch["id"]) else mind).look(c, ch["id"], i)
                        mind.messages(x["system"], x["turns"], mind.tail(x, ""))
                if not there or not c.execute("SELECT 1 FROM chat_member WHERE chat = ? AND person = ?", (ch["id"], me["id"])).fetchone():
                    raise ValueError(BROKEN)
                if not tale:
                    world.upkeep(c, ch["id"], n)
                for r in c.execute("SELECT * FROM message WHERE chat = ?", (ch["id"],)).fetchall():
                    chats._message(r, me["id"], {}, "x")
                transcript(w, c, ch["id"])
            raise _Back
    except _Back:
        pass


def _fill(file: Path, w: Draft) -> tuple[str, int, list[str]]:
    kind = _unpack(file, w)["kind"]
    w.kind = kind
    w.prepare(KINDS[kind], kind)
    old = db.foreign(w.dir / "fremd.db")
    try:
        with w.write() as c:
            c.execute("PRAGMA defer_foreign_keys=ON")
            r = _Reader(old, c, w)
            db.set_meta(c, "fremd", r.run())
            db.set_meta(c, "created", 0)  # noch nie benutzt, siehe use()
    finally:
        old.close()
    (w.dir / "fremd.db").unlink()
    _try(w)
    with w.read() as c:
        keep = set(_files(w, c))
    for p in w.media.rglob("*"):
        if p.is_file() and p not in keep:
            p.unlink()
    return kind, r.lost, r.names


def incoming() -> Path:
    """Hierhin schreibt die Schnittstelle, was hochgeladen wird."""
    folder = db.DIR / "neu"
    folder.mkdir(parents=True, exist_ok=True)
    _room(0, folder)
    return folder / f"{secrets.token_hex(8)}.zip"


def take(file: Path, adult: bool = False) -> dict:
    """ZIP einlesen. Die Welt liegt danach in der Ablage, benutzt wird sie erst mit use()."""
    if adult is not True and not _set_up():
        raise ValueError("Der Chat ist nur für Erwachsene. Bitte bestätige, dass du volljährig bist.")
    if not _busy.acquire(blocking=False):
        raise ValueError("Es wird gerade schon eine Welt eingelesen. Einen Moment noch.")
    try:
        with workshop() as w:
            kind, lost, names = _fill(file, w)
            wid = db.adopt(w.dir, kind, KINDS[kind], w.id, archived=True, imported=int(time.time()))
        return {"id": wid, "kind": kind, "people": names, "lost": lost}
    except ValueError as e:  # json und unicode melden sich auch als ValueError, aber nicht auf Deutsch
        raise ValueError(BROKEN if isinstance(e, (json.JSONDecodeError, UnicodeError)) or not re.search(r"[.?!]$", str(e)) else str(e)) from e
    except (sqlite3.Error, zipfile.BadZipFile, zlib.error, EOFError, LookupError, TypeError, AttributeError, OverflowError, RecursionError, NotImplementedError) as e:
        raise ValueError(BROKEN) from e
    except OSError as e:
        raise RuntimeError("Die Welt konnte nicht gespeichert werden. Ist das Laufwerk voll?") from e
    finally:
        _busy.release()


def _set_up() -> bool:
    """Hat hier schon einmal jemand bestätigt, volljährig zu sein? Das geschieht beim Einrichten."""
    for wid, _ in db.worlds("alltag") + db.worlds("alltag", archived=True):
        try:
            with db.world(wid).read() as c:
                if people.me(c):
                    return True
        except (RuntimeError, sqlite3.Error):
            continue
    return False


# ------------------------------------------------------------------ der Prüfer liest mit, bevor das Modell damit arbeitet
def _items(w: db.World, c, todo: dict, chats_: list[str]) -> list[tuple[tuple, str]]:
    """Alles, was noch niemand geprüft hat: (wo es steht, Text). Was aus unseren Vorlagen stammt, ist schon geprüft."""
    out, me = [], people.me(c)["id"]
    if todo["welt"]:
        ours = {t for p in people.ASSETS.glob("*.json") for t in _strings(people.asset(p.stem))}
        for t, cols in TEXTS.items():
            if t == "variant":
                continue
            key = ("event", "person") if t == "perception" else ("id",)
            for r in c.execute(f"SELECT {', '.join((*key, *cols))} FROM {t}").fetchall():
                out.append(((t, *r[:len(key)]), ". ".join(x for x in r[len(key):] if x and x not in ours)))
        out += [(("media", r["id"]), r["about"]) for r in c.execute("SELECT id, about FROM media WHERE kind != 'portrait'").fetchall()]
        out += [(("relation", r["a"], r["b"]), f"{r['label']}. {r['conflict'] or ''}") for r in c.execute("SELECT * FROM relation WHERE label != '' AND label NOT IN ('Mutter', 'Vater', 'Tochter', 'Schwester', 'Kollege') OR conflict IS NOT NULL").fetchall()]
    for k in chats_:
        i, (first, last) = int(k), todo["chats"][k]
        if ch := c.execute("SELECT title, settings FROM chat WHERE id = ?", (i,)).fetchone():
            s = json.loads(ch["settings"])
            out.append((("chat", i), "\n".join(x for x in (ch["title"], s.get("szene"), s.get("rolle"), (s.get("treffen") or {}).get("titel")) if x)))
        for m in c.execute("SELECT id, sender, text, extra FROM message WHERE chat = ? AND id BETWEEN ? AND ? ORDER BY id", (i, first, last)).fetchall():
            x = json.loads(m["extra"])
            if mt := x.get("treffen"):
                out.append((("treffen", m["id"]), "\n".join([mt["titel"], mt["kurz"], *x.get("wie", {}).values()])))
            if m["text"] and x.get("schutz") in (None, "prüfen"):
                out.append((("message", m["id"], m["sender"] == me), m["text"]))
        out += [(("variant", r["message"], r["n"]), r["text"]) for r in c.execute("SELECT * FROM variant WHERE message IN (SELECT id FROM message WHERE chat = ? AND id BETWEEN ? AND ?)", (i, first, last)).fetchall()]
    return [(ref, t) for ref, t in out if t.strip(" .\n")]


def _sift(srv, wid: str, items: list, cancelled) -> dict[tuple, str]:
    """Was der Prüfer ablehnt: {wo: Art}. Er liest in Stapeln und teilt einen abgelehnten so lange, bis klar ist, woran es lag."""
    good, bad, packs = _good.setdefault(wid, set()), {}, []
    for ref, t in items:
        for i in range(0, max(1, len(t) - 100), PACK - 100):
            part = t[i:i + PACK]
            if hash(part) in good:
                continue
            if not packs or sum(len(x) + 1 for _, x in packs[-1]) + len(part) > PACK:
                packs.append([])
            packs[-1].append((ref, part))
    packs.reverse()
    while packs:
        if cancelled and cancelled():
            raise llm.Interrupted
        pack = [p for p in packs.pop() if p[0] not in bad]
        if not pack:
            continue
        v = guard.judge(srv, "\n".join(t for _, t in pack), always=True)
        if v.level == "ok":
            good.update(hash(t) for _, t in pack)
        elif len(pack) == 1:
            bad[pack[0][0]] = v.kind or "sexuell"
        else:
            half = len(pack) // 2
            packs += [pack[half:], pack[:half]]
    return bad


def _drop(w: db.World, items: list, bad: dict):
    """Abgelehntes entfernen. Nachrichten des Nutzers bleiben stehen wie sonst auch, nur bekommt das Modell sie nicht."""
    gone = []
    with w.write() as c:
        for ref, kind in bad.items():
            t, i = ref[0], ref[1]
            if t == "message" and ref[2]:
                c.execute("UPDATE message SET extra = json_set(extra, '$.schutz', ?) WHERE id = ?", (kind, i))
            elif t == "message":
                gone.append(i)
            elif t == "treffen":
                c.execute("UPDATE message SET extra = json_set(extra, '$.treffen.titel', 'Treffen', '$.treffen.kurz', 'Treffen', '$.wie', json('{}')) WHERE id = ?", (i,))
            elif t == "chat":
                s = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (i,)).fetchone()[0])
                s |= {k: "" for k in ("szene", "rolle") if k in s} | ({"treffen": s["treffen"] | {"titel": "Treffen", "kurz": "Treffen"}} if "treffen" in s else {})
                c.execute("UPDATE chat SET title = '', settings = ? WHERE id = ?", (json.dumps(s, ensure_ascii=False), i))
            elif t == "media":  # Was so beschrieben ist, will auch niemand sehen
                photo.spoil(c, c.execute("SELECT * FROM media WHERE id = ?", (i,)).fetchone())
                c.execute("UPDATE media SET about = '' WHERE id = ?", (i,))
            elif t == "relation":
                c.execute("UPDATE relation SET label = '', conflict = NULL WHERE a = ? AND b = ?", ref[1:])
            elif t == "perception":
                c.execute("DELETE FROM perception WHERE event = ? AND person = ?", ref[1:])
            elif t == "variant":
                c.execute("DELETE FROM variant WHERE message = ? AND n = ?", ref[1:])
            else:
                c.execute(f"DELETE FROM {t} WHERE id = ?", (i,))
        c.executemany("UPDATE message SET extra = json_set(extra, '$.schutz', 'ok') WHERE id = ?", [(ref[1],) for ref, _ in items if ref[0] == "message" and ref[2] and ref not in bad])
        if gone:
            w._remove(c, gone)
    photo.wipe(w)
    if gone:
        w._finish_purge()


def _stamp(c, pid: int) -> str:
    """Fingerabdruck einer Figur, wie sie jetzt ist. Leer: inzwischen gelöscht."""
    r = c.execute("SELECT name, born, card FROM person WHERE id = ? AND archived = 0", (pid,)).fetchone()
    return hashlib.sha256(repr(tuple(r)).encode()).hexdigest()[:16] if r else ""


def vet(srv, job: dict | None, cancelled=None):
    """Läuft, sobald das Modell für einen Auftrag bereit ist. Ist die Welt eingelesen und noch ungeprüft, liest zuerst der Prüfer. Danach
    beginnt der Auftrag von vorn (llm.Interrupted), denn er hatte seinen Text vielleicht schon vorher zusammengestellt."""
    from . import maker
    if (job or {}).get("params", {}).get("kind") == "figur":  # Ein Entwurf liest nichts aus der Welt und hat seinen eigenen Prüfer
        return
    wid, chat = _place(job)
    try:
        w = db.world(wid)
    except KeyError:
        return
    todo = w.get("fremd")
    if not todo:
        return
    tale, touched = w.kind == "rollenspiel", False
    with w.read() as c:
        if o := photo._orders(c).get(job["params"].get("mark"), {}):  # Bild zur Szene, Profilbild: Der Auftrag kennt nur seine Marke
            chat = o.get("chat")
        there = people.members(c, chat) if chat else [o["who"]] if o else []
        for i in [int(i) for i, (_, old) in todo["nein"].items() if _stamp(c, int(i)) != old]:  # inzwischen geändert (oder gelöscht): noch einmal lesen
            del todo["nein"][str(i)]
            todo["figuren"].append(i)
    for i in [i for i in todo["figuren"] if not tale or i in there]:
        if cancelled and cancelled():
            raise llm.Interrupted
        with w.read() as c:
            f, me, mark = people.figure(c, i), people.me(c), _stamp(c, i)
        try:
            if mark:
                maker._judge(srv, maker._of_card("rollenspiel" if tale else "alltag", f["name"], f["card"].get("alter") or f["tok"]["alter"], f["card"], me["name"], f["traits"]))
        except ValueError as e:
            todo["nein"][str(i)] = [f"{f['name']}: {e}", mark]
        todo["figuren"].remove(i)
        w.set("fremd", todo)
        touched = True
    mine = [k for k in todo["chats"] if not tale or k == str(chat)]  # im Alltag greifen die Chats ineinander (Gruppen, Treffen)
    if todo["welt"] or mine:
        with w.read() as c:
            items = _items(w, c, todo, mine)
        _drop(w, items, _sift(srv, w.id, items, cancelled))
        todo |= {"welt": 0, "chats": {k: v for k, v in todo["chats"].items() if k not in mine}}
        w.set("fremd", todo)
        touched = True
    if not any(todo.values()):
        with w.write() as c:
            c.execute("DELETE FROM meta WHERE key = 'fremd'")
        _good.pop(w.id, None)
    if why := next((todo["nein"][str(i)][0] for i in there if str(i) in todo["nein"]), None):
        raise ValueError(why)
    if touched:
        raise llm.Interrupted


jobs.CHECKS.append(vet)
