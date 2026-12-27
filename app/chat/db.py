"""Datenbank des Chats: je Welt eine SQLite-Datei. Nur dieses Modul öffnet Verbindungen.

Lesen:      with world.read() as c: …
Schreiben:  with world.write() as c: …   (eine Transaktion, ganz oder gar nicht)
Allein:     with world.exclusive(): …    (wartet, bis alle Verbindungen zu sind: Wiederherstellen, Löschen)

Zeiten sind Sekunden seit 1970 (UTC). *_at mit w_ davor ist Weltzeit (clock.py), ohne ist echte Zeit."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path

from ..config import ROOT

DIR = ROOT / "data" / "chat"
KEEP = 7            # so viele Sicherungen bleiben
BEFORE = "vor dem Zurückholen"  # diese zählen nicht mit, siehe World._spare
VERSION = 1
_OWN = re.compile(r"[0-9a-f]{24}(?:_k(?:[0-9a-f]{16})?)?\.jpg")  # so heißen die Bilder aus photo.py
LOCKED = "Ein anderes Programm hält die Chat-Datei gerade fest. Bitte gleich noch einmal versuchen."

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE person (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('ich', 'figur', 'neben')), name TEXT NOT NULL,
  born TEXT, card TEXT NOT NULL DEFAULT '{}', origin TEXT NOT NULL DEFAULT '{}', picture TEXT, archived INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL);
CREATE TABLE trait (
  person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, key TEXT NOT NULL, value INTEGER NOT NULL CHECK (value BETWEEN 0 AND 100),
  lo INTEGER, hi INTEGER, locked INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (person, key)) WITHOUT ROWID;
CREATE TABLE relation (
  a INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, b INTEGER NOT NULL REFERENCES person ON DELETE CASCADE,
  stage TEXT NOT NULL DEFAULT 'fremd' CHECK (stage IN ('fremd', 'bekannt', 'vertraut', 'eng')), trust INTEGER NOT NULL DEFAULT 30,
  romance INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT '', conflict TEXT, w_since INTEGER, w_changed INTEGER, PRIMARY KEY (a, b)) WITHOUT ROWID;
CREATE TABLE relation_log (
  id INTEGER PRIMARY KEY, a INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, b INTEGER NOT NULL REFERENCES person ON DELETE CASCADE,
  w_at INTEGER NOT NULL, what TEXT NOT NULL, cause TEXT NOT NULL DEFAULT '');
CREATE TABLE knowledge (
  id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, about INTEGER REFERENCES person ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('fakt', 'glaube', 'eigen', 'geheimnis', 'faden')), slot TEXT NOT NULL DEFAULT '', text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'bestätigt', via TEXT NOT NULL DEFAULT 'selbst', quote TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0,
  revealed INTEGER NOT NULL DEFAULT 0, w_at INTEGER NOT NULL, w_used INTEGER, w_until INTEGER);
CREATE INDEX knowledge_owner ON knowledge (owner, about, kind);
CREATE TABLE state (
  id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, kind TEXT NOT NULL CHECK (kind IN ('gefühl', 'körper', 'lage')),
  text TEXT NOT NULL, strength INTEGER NOT NULL DEFAULT 2 CHECK (strength BETWEEN 1 AND 3), cause TEXT NOT NULL DEFAULT '', w_at INTEGER NOT NULL, w_until INTEGER);
CREATE INDEX state_person ON state (person, w_until);
CREATE TABLE plan (
  id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, chat INTEGER REFERENCES chat ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('alltag', 'treffen', 'vorhaben')), title TEXT NOT NULL, place TEXT NOT NULL DEFAULT '',
  w_start INTEGER NOT NULL, w_end INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'angenommen'
    CHECK (status IN ('vorgeschlagen', 'angenommen', 'abgelehnt', 'fällig', 'erledigt')), day TEXT,
  key TEXT NOT NULL DEFAULT '', after TEXT NOT NULL DEFAULT '', tell INTEGER NOT NULL DEFAULT 0, short TEXT NOT NULL DEFAULT '');
CREATE INDEX plan_key ON plan (person, key, w_start);
CREATE INDEX plan_time ON plan (person, w_start);
CREATE TABLE event (
  id INTEGER PRIMARY KEY, w_at INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'alltag', text TEXT NOT NULL, place TEXT NOT NULL DEFAULT '');
CREATE TABLE perception (
  event INTEGER NOT NULL REFERENCES event ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE,
  source TEXT NOT NULL CHECK (source IN ('selbst', 'gelesen', 'erzählt', 'foto')), via INTEGER REFERENCES person ON DELETE SET NULL,
  text TEXT NOT NULL, told INTEGER NOT NULL DEFAULT 0, tell INTEGER NOT NULL DEFAULT 0, w_at INTEGER NOT NULL, PRIMARY KEY (event, person)) WITHOUT ROWID;
CREATE TABLE chat (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL CHECK (kind IN ('einzel', 'gruppe')), title TEXT NOT NULL DEFAULT '', rev INTEGER NOT NULL DEFAULT 0,
  settings TEXT NOT NULL DEFAULT '{}', contact TEXT NOT NULL DEFAULT 'offen' CHECK (contact IN ('offen', 'pause')), pc_only INTEGER NOT NULL DEFAULT 0,
  muted INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0, digested INTEGER NOT NULL DEFAULT 0, turn TEXT, created INTEGER NOT NULL);
CREATE TABLE chat_member (
  chat INTEGER NOT NULL REFERENCES chat ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE,
  seen INTEGER NOT NULL DEFAULT 0, joined INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (chat, person)) WITHOUT ROWID;
CREATE TABLE message (
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL REFERENCES chat ON DELETE CASCADE,
  sender INTEGER REFERENCES person, kind TEXT NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'bild', 'video', 'gelesen', 'zeit', 'hinweis', 'szene')),
  text TEXT NOT NULL DEFAULT '', reply_to INTEGER REFERENCES message ON DELETE SET NULL, media INTEGER REFERENCES media ON DELETE SET NULL,
  turn TEXT, extra TEXT NOT NULL DEFAULT '{}', uuid TEXT UNIQUE, w_at INTEGER NOT NULL, at REAL NOT NULL, visible REAL NOT NULL, pushed INTEGER NOT NULL DEFAULT 0,
  deleted REAL);
CREATE INDEX message_chat ON message (chat, id);
CREATE INDEX message_visible ON message (visible) WHERE pushed = 0;
CREATE TABLE variant (
  message INTEGER NOT NULL REFERENCES message ON DELETE CASCADE, n INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY (message, n)) WITHOUT ROWID;
CREATE TABLE summary (
  id INTEGER PRIMARY KEY, chat INTEGER NOT NULL REFERENCES chat ON DELETE CASCADE, person INTEGER REFERENCES person ON DELETE CASCADE,
  first INTEGER NOT NULL, last INTEGER NOT NULL, text TEXT NOT NULL, stale INTEGER NOT NULL DEFAULT 0,
  replaced INTEGER REFERENCES summary ON DELETE SET NULL, w_at INTEGER NOT NULL);
CREATE INDEX summary_chat ON summary (chat, last);
CREATE TABLE impulse (
  id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES person ON DELETE CASCADE, chat INTEGER NOT NULL REFERENCES chat ON DELETE CASCADE,
  reason TEXT NOT NULL, w_from INTEGER NOT NULL, w_to INTEGER NOT NULL, rev INTEGER, prepared TEXT, series INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT 'offen' CHECK (state IN ('offen', 'eingereiht', 'erledigt', 'verfallen')), w_done INTEGER);
CREATE INDEX impulse_open ON impulse (state, w_from);
CREATE TABLE media (
  id INTEGER PRIMARY KEY, file TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'bild', person INTEGER REFERENCES person ON DELETE SET NULL, about TEXT NOT NULL DEFAULT '',
  info TEXT NOT NULL DEFAULT '{}', w_at INTEGER NOT NULL, at REAL NOT NULL);
CREATE TABLE source (
  tbl TEXT NOT NULL, row INTEGER NOT NULL, message INTEGER NOT NULL REFERENCES message ON DELETE CASCADE, PRIMARY KEY (tbl, row, message)) WITHOUT ROWID;
CREATE INDEX source_message ON source (message);
CREATE TABLE replaced (
  id INTEGER PRIMARY KEY, tbl TEXT NOT NULL, row INTEGER NOT NULL, message INTEGER NOT NULL REFERENCES message ON DELETE CASCADE, by INTEGER,
  old TEXT NOT NULL, new TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX replaced_message ON replaced (message);
CREATE TABLE log (id INTEGER PRIMARY KEY, at REAL NOT NULL, w_at INTEGER NOT NULL, what TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
CREATE VIRTUAL TABLE message_fts USING fts5(text, content='message', content_rowid='id', tokenize='trigram');
CREATE TRIGGER message_ai AFTER INSERT ON message BEGIN INSERT INTO message_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER message_ad AFTER DELETE ON message BEGIN INSERT INTO message_fts(message_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
CREATE TRIGGER message_au AFTER UPDATE OF text ON message BEGIN
  INSERT INTO message_fts(message_fts, rowid, text) VALUES ('delete', old.id, old.text);
  INSERT INTO message_fts(rowid, text) VALUES (new.id, new.text); END;
"""
DERIVED = ("knowledge", "state", "plan", "relation_log", "summary", "event")  # aus Nachrichten entstanden, Herkunft in „source“
# SQLite vergibt freie Nummern neu: Mit der Zeile muss auch ihre Herkunft weg, sonst erbt sie die nächste
SCHEMA += "".join(f"CREATE TRIGGER {t}_source AFTER DELETE ON {t} BEGIN DELETE FROM source WHERE tbl = '{t}' AND row = old.id; DELETE FROM replaced WHERE tbl = '{t}' AND row = old.id; END;\n" for t in DERIVED)
# Version -> Funktion(Verbindung), hebt von Version-1 auf Version. Dabei sind Fremdschlüssel an: Wer eine Tabelle neu baut und die alte löscht, löscht sonst mit, was an ihr hängt.
# Mit der ersten Fassung muss auch foreign() lernen, ältere ZIP-Dateien anzuheben, bisher lehnt es sie ab.
MIGRATIONS: dict = {}


# ------------------------------------------------------------------ Zugang
class _Gate:
    """Viele Leser und Schreiber gleichzeitig, aber „allein“ erst, wenn alle fertig sind."""

    def __init__(self):
        self._c = threading.Condition()
        self._users: dict[int, int] = {}
        self._owner: int | None = None

    @contextmanager
    def shared(self):
        me = threading.get_ident()
        with self._c:
            if self._owner != me and me not in self._users:  # wer schon drin ist, darf weiter (sonst Stillstand)
                if not self._c.wait_for(lambda: self._owner is None, 60):
                    raise RuntimeError("Die Chat-Daten sind gerade gesperrt.")
            self._users[me] = self._users.get(me, 0) + 1
        try:
            yield
        finally:
            with self._c:
                self._users[me] -= 1
                if not self._users[me]:
                    del self._users[me]
                self._c.notify_all()

    @contextmanager
    def alone(self, timeout: float):
        me = threading.get_ident()
        with self._c:
            if not self._c.wait_for(lambda: self._owner is None, timeout):
                raise RuntimeError("Die Chat-Daten sind gerade gesperrt.")
            self._owner = me
            if not self._c.wait_for(lambda: not [u for u in self._users if u != me], timeout):
                self._owner = None
                self._c.notify_all()
                raise RuntimeError("Der Chat ist gerade beschäftigt. Bitte gleich noch einmal versuchen.")
        try:
            yield
        finally:
            with self._c:
                self._owner = None
                self._c.notify_all()


class Row(sqlite3.Row):
    def get(self, key, default=None):
        return self[key] if key in self.keys() else default


class World:
    def __init__(self, wid: str, folder: Path):
        self.id, self.dir, self.kind = wid, folder, "alltag"
        self.file, self.media = folder / "world.db", folder / "media"
        self._gate, self._wlock, self._mine = _Gate(), threading.RLock(), threading.local()

    def _connect(self, file: Path | None = None) -> sqlite3.Connection:
        c = sqlite3.connect(file or self.file, timeout=10, isolation_level=None)
        c.row_factory = Row
        # gelten je Verbindung und sind bei jeder neuen aus: hier setzen, sonst nirgends
        for p in ("foreign_keys=ON", "secure_delete=ON", "synchronous=FULL", "temp_store=MEMORY", "trusted_schema=OFF"):
            c.execute("PRAGMA " + p)
        return c

    @contextmanager
    def read(self):
        """Ein Stand für alle Abfragen darin. Innerhalb von write() dieselbe Verbindung."""
        w = getattr(self._mine, "c", None)
        if w is not None:
            yield w
            return
        with self._gate.shared():
            c = self._connect()
            try:
                c.execute("BEGIN")
                yield c
            finally:
                c.close()

    @contextmanager
    def write(self):
        w = getattr(self._mine, "c", None)
        if w is not None:  # verschachtelt: gehört zur äußeren Transaktion
            yield w
            return
        with self._gate.shared(), self._wlock:
            c = self._connect()
            try:
                c.execute("BEGIN IMMEDIATE")
                self._mine.c = c
                try:
                    yield c
                    c.execute("COMMIT")
                except BaseException:
                    if c.in_transaction:
                        c.execute("ROLLBACK")
                    raise
            finally:
                self._mine.c = None
                c.close()

    @contextmanager
    def exclusive(self, timeout: float = 15):
        with self._gate.alone(timeout):
            yield

    # -------------------------------------------- Kleinigkeiten
    def get(self, key: str, default=None):
        with self.read() as c:
            return meta(c, key, default)

    def set(self, key: str, value):
        with self.write() as c:
            set_meta(c, key, value)

    # -------------------------------------------- Sicherung
    @property
    def backups(self) -> Path:
        return DIR / "backup" / self.id

    def list_backups(self) -> list[Path]:
        def when(p: Path):  # ging die Windows-Uhr einmal vor, ist die Datei mit dem Datum von morgen nicht die neueste
            t = p.stat().st_mtime
            return t if t <= time.time() + 60 else 0, p.name
        return sorted(self.backups.glob("*.db"), key=when, reverse=True)

    def backup(self, reason: str = "täglich") -> Path:
        self.backups.mkdir(parents=True, exist_ok=True)
        name = datetime.now().strftime("%Y-%m-%d_%H%M%S_") + re.sub(r"\W+", "-", reason)
        target, n = self.backups / f"{name}.db", 1
        while target.exists():
            target, n = self.backups / f"{name}-{n}.db", n + 1
        with self._gate.shared():
            src, tmp = self._connect(), target.with_suffix(f".{os.urandom(4).hex()}.tmp")
            dst = sqlite3.connect(tmp)
            try:
                try:
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=DELETE")
                finally:
                    dst.close()
                    src.close()
                _swap(tmp, target)
            except BaseException:  # Platte voll: Der Taktgeber versucht es immer wieder, und jedes Mal bliebe ein Rest liegen
                tmp.unlink(missing_ok=True)
                raise
        for t in self.backups.glob("*.tmp*"):  # Reste abgebrochener Sicherungen
            if time.time() - t.stat().st_mtime > 3600:
                t.unlink(missing_ok=True)
        for old in self._spare():
            old.unlink(missing_ok=True)
        return target

    def _spare(self) -> list[Path]:
        """Sicherungen, die weg können. Was vor einem Zurückholen entstand, zählt für sich: Wer mehrere Tage durchprobiert, verlöre
        sonst dabei die alten Tage und am Ende den Stand, von dem er ausging. Von diesen bleiben 14 Tage lang die neun neuesten und die älteste."""
        every = self.list_backups()
        mine = [p for p in every if re.sub(r"\W+", "-", BEFORE) in p.stem]
        fresh = [p for p in mine if time.time() - p.stat().st_mtime < 14 * 86400]
        return [p for p in every if p not in mine][KEEP:] + [p for p in mine if p not in fresh[:9] + fresh[-1:]]

    def copy(self, target: Path):
        """Den jetzigen Stand als eigene Datei ablegen (Testwelt, Export). An den Sicherungen ändert sich nichts."""
        with self._gate.shared():
            src, dst = self._connect(), sqlite3.connect(target)
            try:
                src.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")
            finally:
                dst.close()
                src.close()

    def restore(self, file: Path):
        """Stand einer Sicherung zurückholen. Der jetzige Stand wird vorher selbst gesichert."""
        if file.resolve().parent != self.backups.resolve() or not file.is_file():
            raise ValueError("Diese Sicherung gibt es nicht.")
        if not _healthy(file):
            raise ValueError("Diese Sicherung ist beschädigt.")
        keep = file.with_suffix(f".{os.urandom(4).hex()}.tmp")  # eigener Name: Zwei gleichzeitige Aufrufe nähmen sich sonst die Datei weg, und die Welt wäre leer
        shutil.copyfile(file, keep)  # sonst könnte das Aufräumen gleich genau diese Sicherung treffen
        try:
            with self.exclusive():
                if not keep.is_file():  # purge() war schneller und hat alle alten Sicherungen entfernt. connect() legte sonst eine leere Datei an
                    raise ValueError("Diese Sicherung gibt es nicht mehr.")
                if self.get("purge"):  # Damit verschwinden gleich alle Sicherungen, auch die, die hier erst entsteht
                    raise ValueError("Hier wird gerade noch etwas endgültig gelöscht. Bitte gleich noch einmal versuchen.")
                self._ready(keep)
                self.backup(BEFORE)
                src, dst = sqlite3.connect(keep), self._connect()
                try:
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=WAL")
                finally:
                    dst.close()
                    src.close()
        finally:
            keep.unlink(missing_ok=True)

    def _ready(self, file: Path, back: bool = True):
        """Die Kopie einer Sicherung herrichten, bevor sie zur Welt wird. Stünde darin noch Gelöschtes, räumte der Taktgeber es
        gleich weg und mit ihm alle Sicherungen. back: Was damals gerade gelöscht war, ist wieder da. Nicht aber, was beim
        Zurückspulen wegfiel (es stünde doppelt da), und nicht die Bilder einer gelöschten Figur (deleted = 0)."""
        c = self._connect(file)
        try:
            if _behind(c):
                _lift(c)
            c.execute("BEGIN IMMEDIATE")
            gone = [r[0] for r in c.execute("SELECT id FROM message WHERE deleted IS NOT NULL" + " AND (deleted = 0 OR json_extract(extra, '$.verworfen') IS NOT NULL)" * back)]
            if gone:
                self._remove(c, gone)
            if c.execute("UPDATE message SET deleted = NULL WHERE deleted IS NOT NULL").rowcount:
                settle(c)
            c.execute("DELETE FROM meta WHERE key = 'purge'")
            set_meta(c, "backup", time.strftime("%Y-%m-%d"))  # sonst käme gleich eine tägliche dazu und verdrängte eine alte
            c.execute("COMMIT")
            if gone:
                c.execute("INSERT INTO message_fts(message_fts) VALUES ('rebuild')")
                c.execute("VACUUM")
        finally:
            c.close()

    # -------------------------------------------- öffnen
    def prepare(self, title: str = "", kind: str = "alltag"):
        """Beim ersten Zugriff: anlegen, prüfen, notfalls aus der Sicherung holen, auf den neuesten Aufbau bringen."""
        self.media.mkdir(parents=True, exist_ok=True)
        if self.file.is_file() and self.file.stat().st_size:
            if not _healthy(self.file, strict=True):
                self._rescue("war beschädigt")
        elif self.list_backups():
            self._rescue("fehlte")
        c = self._connect()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone():
                c.execute("BEGIN IMMEDIATE")
                for stmt in _statements(SCHEMA):
                    c.execute(stmt)
                now = time.time()
                for k, v in {"title": title, "kind": kind, "seed": int.from_bytes(os.urandom(6), "big"), "created": now}.items():
                    set_meta(c, k, v)
                c.execute(f"PRAGMA user_version = {VERSION}")
                c.execute("COMMIT")
        finally:
            c.close()
        self._migrate()

    def _migrate(self):
        c = self._connect()
        try:
            if _behind(c):
                self.backup(f"vor-Version-{VERSION}")
                _lift(c)
        finally:
            c.close()

    def _rescue(self, why: str):
        """Datei beschädigt oder weg: Reste beiseitelegen und die neueste heile Sicherung nehmen."""
        old, bad = sorted(self.dir.glob("world.db*")), self.dir / f"defekt_{datetime.now():%Y-%m-%d_%H%M%S}"
        if old:
            bad.mkdir(exist_ok=True)
        moved = []
        try:
            for p in old:
                os.replace(p, bad / p.name)
                moved.append(p)
        except OSError as e:  # ganz oder gar nicht, sonst fehlt beim nächsten Mal die Hälfte
            for p in moved:
                os.replace(bad / p.name, p)
            raise RuntimeError(LOCKED) from e
        good = next((b for b in self.list_backups() if _healthy(b)), None)
        text = f"Die Chat-Datei {why}. "
        if good:
            tmp = self.dir / "world.neu"
            shutil.copyfile(good, tmp)
            try:
                self._ready(tmp, False)
            except (sqlite3.Error, RuntimeError, ValueError):  # lieber so, wie sie gesichert ist, als gar nicht
                shutil.copyfile(good, tmp)
            _swap(tmp, self.file)
            text += f"Wiederhergestellt ist der Stand vom {datetime.fromtimestamp(good.stat().st_mtime):%d.%m.%Y, %H:%M}."
        else:
            text += "Eine Sicherung gab es nicht, deshalb beginnt der Chat neu."
        (self.dir / "hinweis.txt").write_text(text + (f" Die alte Datei liegt in {bad}, bis du im Chat das nächste Mal etwas löschst." if old else ""), encoding="utf-8")

    # -------------------------------------------- endgültig löschen
    def purge(self, before: float | None = None) -> int:
        """Ausgeblendete Nachrichten endgültig entfernen, samt allem, was nur aus ihnen entstanden ist. Danach steht ihr
        Text auch nicht mehr in freien Seiten, im Suchindex, im Journal oder in älteren Sicherungen."""
        with self.write() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM message WHERE deleted IS NOT NULL AND deleted <= ?", (time.time() if before is None else before,))]
            if ids:
                self._remove(c, ids)
        self._finish_purge()  # auch ohne Neues: Vielleicht blieb beim letzten Mal etwas liegen
        return len(ids)

    def drop_chat(self, *chats: int):
        """Ganze Chats endgültig löschen, auch aus den Sicherungen."""
        with self.write() as c:
            for chat in chats:
                c.execute("UPDATE message SET deleted = ? WHERE chat = ? AND deleted IS NULL", (time.time(), chat))
            settle(c)  # Was dort Älteres abgelöst hat, geht mit, also gilt das Ältere wieder
            self._remove(c, [r[0] for chat in chats for r in c.execute("SELECT id FROM message WHERE chat = ?", (chat,))])
            c.executemany("DELETE FROM chat WHERE id = ?", [(chat,) for chat in chats])
        self._finish_purge()

    def _remove(self, c, ids: list[int]):
        _unlearn(c, ids)
        # Eine Zusammenfassung ganz ohne Nachrichten geht mit, die anderen über gelöschte Stellen werden neu geschrieben
        c.execute("DELETE FROM summary WHERE id IN (SELECT row FROM source WHERE tbl = 'summary' GROUP BY row HAVING SUM(message NOT IN (SELECT id FROM weg)) = 0)")
        c.execute("UPDATE summary SET stale = 1, text = '' WHERE EXISTS (SELECT 1 FROM weg JOIN message m ON m.id = weg.id WHERE m.chat = summary.chat AND m.id BETWEEN first AND last)")
        gone = [r[0] for r in c.execute("SELECT file FROM media WHERE id IN (SELECT media FROM message WHERE id IN (SELECT id FROM weg)) "
                                        "AND id NOT IN (SELECT media FROM message WHERE media IS NOT NULL AND id NOT IN (SELECT id FROM weg))")]
        c.execute("DELETE FROM media WHERE id IN (SELECT media FROM message WHERE id IN (SELECT id FROM weg)) "
                  "AND id NOT IN (SELECT media FROM message WHERE media IS NOT NULL AND id NOT IN (SELECT id FROM weg))")
        c.execute("DELETE FROM message WHERE id IN (SELECT id FROM weg)")
        # Wo der Inhalt sonst noch stehen könnte: vorgeschriebene Nachrichten, Anlässe, Gedanken der Figur
        c.execute("UPDATE impulse SET prepared = NULL WHERE prepared != ''")
        c.execute("UPDATE impulse SET reason = json_remove(reason, '$.text') WHERE CASE WHEN json_valid(reason) THEN json_type(reason, '$.text') IS NOT NULL ELSE 0 END")
        c.execute("UPDATE message SET extra = json_remove(extra, '$.gedanke') WHERE json_type(extra, '$.gedanke') IS NOT NULL")
        c.execute("DROP TABLE weg")
        # nach einem Absturz geht es hier weiter
        set_meta(c, "purge", {"files": sorted({*gone, *(meta(c, "purge") or {"files": []})["files"]})})

    def _finish_purge(self):
        if not self.get("purge"):
            return
        with self.exclusive():
            c = self._connect()
            try:
                if not (todo := meta(c, "purge")):  # Während des Wartens war ein anderer damit fertig
                    return
                old = [p for f in todo["files"] if self.media.resolve() in (p := (self.media / f).resolve()).parents]
                if not todo.get("clean"):
                    c.execute("INSERT INTO message_fts(message_fts) VALUES ('rebuild')")
                    c.execute("VACUUM")
                    if c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                        raise RuntimeError("Das Löschen ist noch nicht ganz fertig und wird gleich wiederholt.")
                    set_meta(c, "purge", todo | {"clean": True})
                stuck = 0
                old += self._strays(c)  # auch Bilder, die nur noch in den alten Sicherungen vorkamen
                bad = [d for d in self.dir.glob("defekt_*") if d.is_dir()]  # und was _rescue beiseitegelegt hat
                old += [p for d in bad for p in d.iterdir()] + [self.dir / "world.neu"]
                for p in old + (list(self.backups.iterdir()) if self.backups.is_dir() else []):  # ältere Sicherungen enthalten den Text noch
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        stuck += 1
                for d in bad:
                    try:
                        d.rmdir()
                    except OSError:  # Ein leerer Ordner verrät nichts
                        pass
                if stuck:
                    raise RuntimeError(f"{stuck} alte Dateien sind gerade gesperrt, das Löschen wird gleich wiederholt.")
                c.execute("DELETE FROM meta WHERE key = 'purge'")  # erst jetzt: Vorher ginge der Rest vergessen
            finally:
                c.close()
        self.backup("nach dem Löschen")

    def _strays(self, *cs) -> list[Path]:
        """Eigene Bilder im media-Ordner, die keiner dieser Stände kennt. Was gerade entsteht, steht schon unter „fotos.weg“ (photo._files)."""
        there = [p for p in self.media.glob("*.jpg") if _OWN.fullmatch(p.name)]  # zuerst der Ordner: Was jetzt darin liegt, kennt die Datenbank schon
        known = {n for c in cs for r in c.execute("SELECT file, json_extract(info, '$.klein') FROM media") for n in r}
        known |= {n for c in cs for n in (meta(c, "fotos") or {}).get("weg", [])}
        return [p for p in there if p.name not in known]

    def tidy_media(self):
        """Bilder entfernen, die weder jetzt noch in einer Sicherung vorkommen: Nach dem Wiederherstellen bleiben die neueren liegen, bis die letzte Sicherung mit ihnen abläuft."""
        there, cs = [], []
        try:
            with self.read() as c:
                there = self._strays(c)
                for f in self.list_backups() if there else []:
                    cs.append(sqlite3.connect(f"file:{f.as_posix()}?mode=ro", uri=True, timeout=5))
                there = {*there} & {*self._strays(c, *cs)}
        except sqlite3.Error:  # Lässt sich eine nicht lesen, bleibt alles, wie es ist
            return
        finally:
            for c in cs:
                c.close()
        for p in there:
            try:
                p.unlink(missing_ok=True)
            except OSError:  # gesperrt: beim nächsten Mal
                pass


def _behind(c) -> bool:
    have = c.execute("PRAGMA user_version").fetchone()[0]
    if have > VERSION:
        raise RuntimeError("Diese Chat-Daten stammen aus einer neueren Version von WAI Studio. Bitte zuerst das Programm aktualisieren.")
    return have < VERSION


def _lift(c):
    """Auf den neuesten Aufbau bringen."""
    for v in range(c.execute("PRAGMA user_version").fetchone()[0] + 1, VERSION + 1):
        c.execute("BEGIN IMMEDIATE")
        try:
            MIGRATIONS[v](c)
            c.execute(f"PRAGMA user_version = {v}")
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def _swap(src: Path, dst: Path):
    """Umbenennen; Virenscanner und Cloud-Ordner halten frische Dateien gern einen Augenblick fest."""
    for i in range(20):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.1)


def _statements(sql: str):
    """Trigger enthalten selbst Strichpunkte, deshalb nicht einfach daran trennen."""
    buf = ""
    for line in sql.strip().splitlines():
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""


def _healthy(file: Path, strict: bool = False) -> bool:
    """Lässt sich die Datei lesen und ist sie in Ordnung? strict: Eine nur gerade gesperrte Datei ist nicht kaputt (→ RuntimeError)."""
    try:
        c = sqlite3.connect(f"file:{file.as_posix()}?mode=rw", uri=True, timeout=10)
        try:
            return c.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
        finally:
            c.close()
    except sqlite3.DatabaseError as e:
        if strict and not re.search(r"malformed|not a database|corrupt", str(e)):
            raise RuntimeError(LOCKED) from e
        return False


def _parts(c) -> dict:
    """Aufbau einer Datei: Trigger, Sichten, Indizes und virtuelle Tabellen im Wortlaut, Tabellen mit ihren Spalten."""
    out = {}
    for kind, name, sql in c.execute("SELECT type, name, sql FROM sqlite_master").fetchall():
        plain = kind == "table" and not str(sql or "").upper().startswith("CREATE VIRTUAL") and re.fullmatch(r"\w+", str(name))
        out[kind, name] = [(r[1], r[2], r[3], r[5], r[6]) for r in c.execute(f'PRAGMA table_xinfo("{name}")')] if plain else sql
    return out


def foreign(file: Path) -> sqlite3.Connection:
    """Eine Datei von außen nur zum Lesen öffnen. ValueError, wenn sie beschädigt ist oder etwas enthält, das nicht von hier stammt
    (Trigger, Sichten, andere Tabellen). Ihr Aufbau wird nie benutzt, gelesen werden nur Zeilen."""
    if not _healthy(file):
        raise ValueError("Die Chat-Datei darin ist beschädigt.")
    c, ours = sqlite3.connect(file, isolation_level=None), sqlite3.connect(":memory:", isolation_level=None)
    try:
        for p in ("trusted_schema=OFF", "query_only=ON"):
            c.execute("PRAGMA " + p)
        have = c.execute("PRAGMA user_version").fetchone()[0]
        if have > VERSION:
            raise ValueError("Die Welt stammt aus einer neueren Version von WAI Studio. Bitte zuerst das Programm aktualisieren.")
        for stmt in _statements(SCHEMA):
            ours.execute(stmt)
        if have < VERSION or _parts(c) != _parts(ours):
            raise ValueError("Die Chat-Datei darin enthält Dinge, die nicht aus WAI Studio stammen.")
        return c
    except BaseException as e:
        c.close()
        if isinstance(e, sqlite3.Error):
            raise ValueError("Die Chat-Datei darin ist beschädigt.") from e
        raise
    finally:
        ours.close()


def meta(c, key: str, default=None):
    r = c.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return default if r is None else json.loads(r[0])


def set_meta(c, key: str, value):
    c.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
              (key, json.dumps(value, ensure_ascii=False)))


def insert(c, table: str, **v) -> int:
    v = {k: json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x for k, x in v.items()}
    return c.execute(f"INSERT INTO {table} ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid


def live(table: str) -> str:
    """Bedingung: Keine Nachricht, aus der der Eintrag entstand, ist gelöscht. So gilt er sofort nicht mehr, entfernt wird er erst von purge()."""
    return f"NOT EXISTS (SELECT 1 FROM source s JOIN message m ON m.id = s.message WHERE s.tbl = '{table}' AND s.row = {table}.id AND m.deleted IS NOT NULL)"


# Zusammenfassungen, die gelten: nicht veraltet, und keine ihrer Nachrichten ist gerade gelöscht
SUMMARY = "stale = 0 AND NOT EXISTS (SELECT 1 FROM message m WHERE m.chat = summary.chat AND m.deleted IS NOT NULL AND m.id BETWEEN summary.first AND summary.last)"

# … und nicht in einer größeren aufgegangen, die selbst noch gilt
TOP = SUMMARY + (" AND NOT EXISTS (SELECT 1 FROM summary p WHERE p.id = summary.replaced AND p.stale = 0 AND NOT EXISTS "
                 "(SELECT 1 FROM message m WHERE m.chat = p.chat AND m.deleted IS NOT NULL AND m.id BETWEEN p.first AND p.last))")


def open_conflict(c, a: int, b: int) -> str | None:
    """Worum es im offenen Streit geht: der jüngste Eintrag seit der letzten Versöhnung, der nicht nur aus Gelöschtem stammt."""
    r = c.execute(f"SELECT cause FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit' AND {live('relation_log')} AND id > "
                  "(SELECT COALESCE(MAX(id), 0) FROM relation_log WHERE a = ? AND b = ? AND what IN ('Streit beigelegt', 'Streit vorbei')) ORDER BY id DESC LIMIT 1", (a, b, a, b)).fetchone()
    return r[0] if r else None


def derived(c, table: str, messages: list[int], **v) -> int:
    """Eintrag, der aus diesen Nachrichten entstanden ist (verschwindet mit ihnen)."""
    row = insert(c, table, **v)
    c.executemany("INSERT OR IGNORE INTO source VALUES (?, ?, ?)", [(table, row, m) for m in messages])
    return row


def replace(c, table: str, row: int, message: int | list[int], by: int | None = None, **new):
    """Einen Eintrag wegen dieser Nachricht (oder mehrerer) ändern, abgelöst durch „by“. Wird eine davon gelöscht, gilt mit settle() wieder das Alte."""
    r = c.execute(f"SELECT {', '.join(new)} FROM {table} WHERE id = ?", (row,)).fetchone()
    if r is None or dict(r) == new:
        return
    for m in message if isinstance(message, list) else [message]:
        insert(c, "replaced", tbl=table, row=row, message=m, by=by, old=dict(r), new=new)
    _put(c, table, row, new)


def _put(c, table: str, row: int, v: dict):
    c.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in v)} WHERE id = ?", (*v.values(), row))


def settle(c):
    """Nach dem Löschen oder Zurückholen von Nachrichten: Was sie abgelöst haben, gilt wieder oder wieder nicht mehr."""
    for r in c.execute("SELECT r.* FROM replaced r JOIN message m ON m.id = r.message WHERE m.deleted IS NOT NULL AND r.undone = 0 ORDER BY r.id DESC").fetchall():
        if r["by"] and c.execute("SELECT 1 FROM replaced x JOIN message m ON m.id = x.message WHERE x.tbl = ? AND x.row = ? AND x.undone = 0 AND m.deleted IS NULL", (r["tbl"], r["by"])).fetchone():
            continue  # inzwischen gilt schon wieder etwas Neueres
        _put(c, r["tbl"], r["row"], json.loads(r["old"]))
        c.execute("UPDATE replaced SET undone = 1 WHERE id = ?", (r["id"],))
    for r in c.execute("SELECT r.* FROM replaced r JOIN message m ON m.id = r.message WHERE m.deleted IS NULL AND r.undone = 1 ORDER BY r.id").fetchall():
        if c.execute("SELECT 1 FROM replaced x JOIN message m ON m.id = x.message WHERE x.tbl = ? AND x.row = ? AND x.by IS ? AND m.deleted IS NOT NULL", (r["tbl"], r["row"], r["by"])).fetchone():
            continue  # Das Neue stammt aus mehreren Nachrichten, und eine davon fehlt noch
        _put(c, r["tbl"], r["row"], json.loads(r["new"]))
        c.execute("UPDATE replaced SET undone = 0 WHERE id = ?", (r["id"],))


def _unlearn(c, ids: list[int]):
    """Alles entfernen, was aus diesen Nachrichten entstanden ist, außer Zusammenfassungen. Ihre Nummern stehen danach in der Tabelle „weg“."""
    c.execute("CREATE TEMP TABLE weg (id INTEGER PRIMARY KEY)")
    c.executemany("INSERT INTO weg VALUES (?)", [(i,) for i in ids])
    # Bonn → Köln → Berlin: Geht „Köln“, hängt Bonn ab jetzt an „Berlin“, sonst käme es nie zurück
    while moved := c.execute("SELECT r.id, y.message, y.by FROM replaced r JOIN replaced y ON y.tbl = r.tbl AND y.row = r.by AND y.undone = 0 AND y.message NOT IN (SELECT id FROM weg) "
                             "WHERE r.undone = 0 AND r.message IN (SELECT id FROM weg) GROUP BY r.id").fetchall():
        c.executemany("UPDATE replaced SET message = ?, by = ? WHERE id = ?", [(m["message"], m["by"], m["id"]) for m in moved])
    for tbl, row in c.execute("SELECT DISTINCT tbl, row FROM source WHERE tbl != 'summary' AND message IN (SELECT id FROM weg)").fetchall():
        if tbl == "relation_log":  # Was sie nicht mehr weiß, kostet auch kein Vertrauen mehr (und bringt keins)
            r = c.execute("SELECT a, b, what FROM relation_log WHERE id = ?", (row,)).fetchone()
            if r and (back := {"Vertrauen gesunken": 6, "Vertrauen gestiegen": -3}.get(r["what"])):
                c.execute("UPDATE relation SET trust = MAX(0, MIN(100, trust + ?)) WHERE a = ? AND b = ?", (back, r["a"], r["b"]))
        if tbl in DERIVED:
            c.execute(f"DELETE FROM {tbl} WHERE id = ?", (row,))
    for r in c.execute("SELECT a, b FROM relation WHERE conflict IS NOT NULL").fetchall():
        c.execute("UPDATE relation SET conflict = ? WHERE a = ? AND b = ?", (open_conflict(c, r["a"], r["b"]), r["a"], r["b"]))


def forget(c, chat: int, mid: int):
    """Diese Nachricht lautet jetzt anders: Was aus dem alten Text gemerkt wurde, gilt nicht mehr, und was es abgelöst hat, gilt wieder.
    Neu ausgewertet wird ab der eigenen Nachricht davor, mit einer Antwort allein fängt digest.work nichts an. Also gilt auch deren Auswertung nicht mehr, sonst zählte sie doppelt."""
    first = c.execute("SELECT COALESCE(MAX(id), ?) FROM message WHERE chat = ? AND id <= ? AND kind = 'text' AND deleted IS NULL AND sender = (SELECT id FROM person WHERE kind = 'ich')", (mid, chat, mid)).fetchone()[0]
    ids = [r[0] for r in c.execute("SELECT id FROM message WHERE chat = ? AND id BETWEEN ? AND ? AND kind != 'hinweis' AND deleted IS NULL", (chat, first, mid))]
    c.executemany("UPDATE message SET deleted = ? WHERE id = ?", [(time.time(), i) for i in ids])
    settle(c)
    _unlearn(c, ids)
    c.execute("DELETE FROM replaced WHERE message IN (SELECT id FROM weg)")  # sonst gälte gleich wieder das Neue
    c.execute("UPDATE message SET deleted = NULL WHERE id IN (SELECT id FROM weg)")
    c.execute("DROP TABLE weg")
    c.execute("UPDATE chat SET digested = MIN(digested, ?) WHERE id = ?", (first - 1, chat))


# ------------------------------------------------------------------ Welten
_worlds: dict[str, World] = {}
_lock = threading.RLock()


def _index() -> dict:
    f = DIR / "welten.json"
    for i in range(20):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
            break
        except (FileNotFoundError, ValueError):
            break
        except OSError as e:
            if i == 19:
                raise RuntimeError(LOCKED) from e
            time.sleep(0.1)
    return _rebuild()


def _rebuild() -> dict:
    """Die Liste der Welten fehlt oder ist unlesbar (Stromausfall): aus den Ordnern neu aufbauen. Die jüngste je Art ist die aktive."""
    with _lock:
        out, lost = {}, []
        for folder in sorted(p for p in (DIR / "worlds").glob("*") if p.is_dir()):
            # Ist die Datei selbst auch kaputt, steht das Nötige in der neuesten Sicherung. Beim Öffnen holt _rescue sie dann zurück
            files = [folder / "world.db", *sorted((DIR / "backup" / folder.name).glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)]
            m = next((m for f in files if f.is_file() and (m := _about(f))), None)
            if m:
                out[folder.name] = {"kind": m["kind"], "title": m.get("title", ""), "created": m.get("created", 0)}
            elif any(folder.glob("world.db*")):
                lost.append(folder)
        for k, v in out.items():
            if v["kind"] != "test" and any(o["kind"] == v["kind"] and (o["created"], i) > (v["created"], k) for i, o in out.items()):
                v["archived"] = True
        if out:
            _save_index(out)
            for k, v in out.items():
                if not v.get("archived"):
                    (DIR / "worlds" / k / "hinweis.txt").write_text("Die Liste der Chats war nicht mehr lesbar und wurde aus den Chat-Dateien neu aufgebaut. "
                                                                        + (f"Nicht lesbar waren: {', '.join(map(str, lost))}." if lost else "Es fehlt nichts."), encoding="utf-8")
        return out


def _about(file: Path) -> dict | None:
    """Art, Titel und Alter einer Welt aus ihrer Datei. None: beschädigt. Nur gerade gesperrt: RuntimeError."""
    try:
        c = sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            m = {k: json.loads(v) for k, v in c.execute("SELECT key, value FROM meta WHERE key IN ('title', 'kind', 'created')")}
        finally:
            c.close()
        return m if "kind" in m else None
    except sqlite3.OperationalError as e:
        if re.search(r"locked|busy", str(e)):
            raise RuntimeError(LOCKED) from e
        return None
    except (sqlite3.Error, ValueError):
        return None


def _save_index(d: dict):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / "welten.json.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=1))
        f.flush()
        os.fsync(f.fileno())  # sonst kann die Datei nach einem Stromausfall leer sein
    _swap(tmp, DIR / "welten.json")


def world(wid: str) -> World:
    """Welt nach Kennung (öffnet und prüft sie beim ersten Mal)."""
    with _lock:
        if wid in _worlds:
            return _worlds[wid]
        info = _index().get(wid)
        if info is None or info.get("gone"):
            raise KeyError(wid)
        w = World(wid, DIR / "worlds" / wid)
        w.prepare(info.get("title", ""), info.get("kind", "alltag"))
        w.kind = info.get("kind", "alltag")
        _worlds[wid] = w
        return w


def worlds(kind: str | None = None, archived: bool = False) -> list[tuple[str, dict]]:
    return [(k, v) for k, v in _index().items() if not v.get("gone") and (kind is None or v["kind"] == kind) and bool(v.get("archived")) == archived]


def create(kind: str, title: str) -> World:
    if kind not in ("alltag", "rollenspiel", "test"):
        raise ValueError("Unbekannte Art von Welt")
    with _lock:
        d = _index()
        wid = new_id()
        d[wid] = {"kind": kind, "title": title, "created": time.time()}
        _save_index(d)
        return world(wid)


def new_id() -> str:
    return datetime.now().strftime("w%y%m%d%H%M%S") + os.urandom(2).hex()


def adopt(folder: Path, kind: str, title: str, wid: str | None = None, **more) -> str:
    """Einen fertig vorbereiteten Ordner (world.db und media) als eigene Welt aufnehmen. Bis hierher weiß niemand von ihr."""
    with _lock:
        d, wid = _index(), wid or new_id()
        home = DIR / "worlds" / wid
        home.parent.mkdir(parents=True, exist_ok=True)
        _swap(folder, home)
        try:
            _save_index(d | {wid: {"kind": kind, "title": title, "created": time.time()} | more})
        except BaseException:
            _swap(home, folder)
            raise
        return wid


def activate(wid: str):
    """Eine abgelegte Welt wieder benutzen. Die jetzige derselben Art wird im selben Schritt abgelegt."""
    with _lock:
        d = _index()
        for k, v in d.items():
            if k == wid or v["kind"] == d[wid]["kind"] and not v.get("gone"):
                v["archived"] = k != wid
        _save_index(d)


def main(kind: str) -> World:
    """Die eine Welt für alle Alltags-Figuren bzw. für das Rollenspiel (wird bei Bedarf angelegt)."""
    with _lock:
        have = worlds(kind)
        return world(have[0][0]) if have else create(kind, {"alltag": "Alltag", "rollenspiel": "Rollenspiel"}[kind])


def archive(wid: str, on: bool = True):
    """„Von vorn beginnen“: Die alte Welt bleibt erhalten, ist aber nicht mehr aktiv."""
    with _lock:
        d = _index()
        if on is False and any(v["kind"] == d[wid]["kind"] and not v.get("archived") and not v.get("gone") for k, v in d.items() if k != wid):
            raise ValueError("Erst die jetzige Welt ablegen, dann diese zurückholen.")
        d[wid]["archived"] = on
        _save_index(d)


def delete(wid: str) -> bool:
    """Welt endgültig löschen, samt Bildern und Sicherungen. False: Etwas ist gerade gesperrt, sweep() holt es nach.
    Zuerst gilt sie als gelöscht: Bricht danach etwas ab, darf sie nicht aus einer Sicherung wiederkommen."""
    with _lock:
        d = _index()
        if wid not in d:
            raise KeyError(wid)
        d[wid]["gone"] = True
        _save_index(d)
        w = _worlds.pop(wid, None)
    try:
        with w.exclusive() if w else nullcontext():
            pass  # wer noch darin las oder schrieb, ist jetzt fertig
    except RuntimeError:
        return False
    return not sweep()


def sweep() -> int:
    """Endgültig gelöschte Welten von der Platte nehmen. Rückgabe: wie viele noch gesperrt sind."""
    left = 0
    for wid in [k for k, v in _index().items() if v.get("gone")]:
        try:
            for folder in (DIR / "backup" / wid, DIR / "worlds" / wid):
                if folder.exists():
                    shutil.rmtree(folder)
        except OSError:
            left += 1
            continue
        with _lock:
            d = _index()
            d.pop(wid, None)
            _save_index(d)
    return left
