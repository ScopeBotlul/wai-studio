"""Testwelt: eine Kopie des Alltags zum Ausprobieren (nur am PC). Sie hat eine eigene Uhr, die frei vorgestellt werden kann und nur läuft,
solange man in ihr schreibt. Nichts davon fließt zurück, und nach außen ist sie still: keine Mitteilungen, kein Zähler, nichts am Handy.

„Noch einmal beantworten“ (again) stellt die Lage von damals her, lässt die Figur neu antworten und legt die Antwort nur neben die
andere (Tabelle variant an der eigenen Nachricht). Der Verlauf selbst ändert sich dabei nicht."""
from __future__ import annotations

import json
import random
import re
import secrets
import threading
from datetime import datetime, timedelta

from ..engine import ENGINE
from . import clock, db, export, group, jobs, llm, meet, mind, packages, people, scene, turn

MOST = 2            # so viele Testwelten gleichzeitig
ANSWERS = 6         # so viele Antworten bleiben je Nachricht nebeneinander stehen
FAR, LEAP = 730, 60  # Tage: so weit darf eine Testwelt höchstens voraus sein, so weit springt sie auf einmal
_lock = threading.Lock()
_work: dict[str, dict] = {}  # Zettel -> {key, state, error, job}


# ------------------------------------------------------------------ anlegen, löschen
def create() -> dict:
    """Testwelt aus dem jetzigen Stand des Alltags."""
    from . import chats
    with _lock:
        have = [i.get("title") for _, i in db.worlds("test")]
        if len(have) >= MOST:
            raise ValueError(f"Mehr als {MOST} Testwelten gehen nicht. Lösch zuerst eine.")
        title, src = next(t for n in range(1, 9) if (t := f"Testwelt {n}") not in have), group._world()
        with export.workshop() as w:
            export.duplicate(src, w)
            with w.write() as c:
                now = clock.real()
                for k, v in {"title": title, "kind": "test", "created": now, "von": src.id, "clock": {"w": clock.now(c), "r": now, "paused": None, "own": 1}}.items():
                    db.set_meta(c, k, v)
                c.execute("UPDATE message SET pushed = 1")
                first = c.execute("SELECT id FROM chat WHERE archived = 0 ORDER BY (SELECT MAX(id) FROM message WHERE chat = chat.id) DESC, id LIMIT 1").fetchone()
            wid = db.adopt(w.dir, "test", title, w.id, von=src.id)
    chats._wake.set()
    return {"id": wid, "title": title, "key": chats.key(wid, first[0]) if first else None}


def delete(wid: str) -> bool:
    """Endgültig löschen. False: Dateien sind noch gesperrt und verschwinden, sobald es geht."""
    from . import chats
    if wid not in dict(db.worlds("test")):
        raise ValueError("Diese Testwelt gibt es nicht mehr.")
    for d in [d for d in _work.values() if d["key"][0] == wid]:
        ENGINE.cancel(d["job"])
    done = chats.restart(wid, True)
    export.forget(wid)
    return done


def copies(wid: str) -> list[str]:
    """Testwelten, die aus dieser Welt entstanden sind. Wer sie endgültig löscht, meint auch die Kopien."""
    return [t for t, _ in db.worlds("test") if db.world(t).get("von") == wid]


# ------------------------------------------------------------------ eigene Uhr
def awake(w: db.World) -> bool:
    """War der Nutzer eben noch hier? Sonst steht die Uhr, und niemand schreibt."""
    with w.read() as c:
        return clock.real() - clock._state(c)["r"] < clock.ACTIVE


def options(c, chat: int) -> list[dict]:
    """Knöpfe zum Vorstellen, auch mehrere Tage und bis zu einer Verabredung, die noch weit weg ist."""
    n = clock.now(c)
    d, out = clock.local(n), clock.options(c)
    for i, label, days in (("1t", "Einen Tag später", 1), ("3t", "Drei Tage später", 3), ("1w", "Eine Woche später", 7)):
        t = clock.stamp(d.date() + timedelta(days), d.hour, d.minute)
        out.append({"id": i, "label": label, "target": t, "text": clock.long_label(t)})
    r = c.execute(f"SELECT w_start FROM plan WHERE chat = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start > ? AND {db.live('plan')} ORDER BY w_start LIMIT 1", (chat, n + meet.EARLY)).fetchone()
    if r and r[0] - n < LEAP * 86400:
        out.append({"id": "treffen", "label": "Zum Treffen", "target": r[0], "text": clock.long_label(r[0])})
    return sorted([o for o in out if o["target"] - clock.real() <= FAR * 86400], key=lambda o: o["target"])


def at(w: db.World, c, option: str) -> dict | None:
    """Freies Ziel „2027-01-20T18:30“ (Berliner Zeit). None: kein Datum oder keine Testwelt."""
    if w.kind != "test" or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", option):
        return None
    try:
        d = datetime.fromisoformat(option)
        t = clock.stamp(d.date(), d.hour, d.minute)
    except (ValueError, OverflowError, OSError):
        raise ValueError("Dieses Datum gibt es nicht.") from None
    n = clock.now(c)
    if t <= n:
        raise ValueError("Die Zeit läuft nur vorwärts.")
    if t - n > LEAP * 86400:
        raise ValueError(f"Höchstens {LEAP} Tage auf einmal. Danach kannst du noch einmal weiterstellen.")
    if t - clock.real() > FAR * 86400:
        raise ValueError("Weiter als zwei Jahre kann die Testwelt nicht voraus sein.")
    return {"id": option, "label": "Datum", "target": t, "text": clock.long_label(t)}


def info(w: db.World) -> dict:
    """Für die Seite: Daran erkennt sie die Testwelt."""
    return {"world": w.id, "title": w.get("title") or "Testwelt"}


# ------------------------------------------------------------------ dieselbe Nachricht noch einmal beantworten
def _spot(c, chat: int, mid: int) -> tuple[int, list[dict], list[dict]]:
    """(letzte Nachricht des Nutzers vor der Antwort, alle, auf die geantwortet wurde, die Antwort im Chat)"""
    me = people.me(c)["id"]
    r = c.execute("SELECT id FROM message WHERE id = ? AND chat = ? AND sender = ? AND kind = 'text' AND deleted IS NULL", (mid, chat, me)).fetchone()
    if r is None:
        raise ValueError("Das geht nur mit einer eigenen Nachricht.")
    ms = [dict(m) for m in c.execute("SELECT id, sender, kind, text, turn FROM message WHERE chat = ? AND deleted IS NULL AND kind IN ('text', 'gelesen') ORDER BY id", (chat,)).fetchall()]
    i = next(i for i, m in enumerate(ms) if m["id"] == mid)
    lo = hi = i
    while lo and ms[lo - 1]["sender"] == me:
        lo -= 1
    while hi + 1 < len(ms) and ms[hi + 1]["sender"] == me:
        hi += 1
    after = ms[hi + 1:]
    reply = [m for m in after if (m["sender"], m["turn"]) == (after[0]["sender"], after[0]["turn"])] if after else []
    return ms[hi]["id"], ms[lo:hi + 1], reply


def _place(k: str, mid: int) -> tuple[db.World, int]:
    from . import chats
    w, chat = chats.find(k)
    if w.kind != "test":
        raise ValueError("Das geht nur in der Testwelt.")
    with w.read() as c:
        if scene.is_tale(w, c, chat):
            raise ValueError("In einer Szene gibt es dafür „Neu schreiben“.")
    return w, chat


def answers(k: str, mid: int) -> dict:
    """Die Frage, die Antwort aus dem Chat und alle Versuche."""
    w, chat = _place(k, mid)
    with w.read() as c:
        cut, asked, reply = _spot(c, chat, mid)
        names = mind.names(c, chat)
        out = [{"who": names.get(reply[0]["sender"], ""), "texts": [m["text"] for m in reply if m["kind"] == "text"], "chat": True}] if reply else []
        for r in c.execute("SELECT text FROM variant WHERE message = ? ORDER BY n", (cut,)).fetchall():
            d = json.loads(r["text"])
            out.append({"who": names.get(d["wer"], ""), "texts": d["msgs"], "chat": False})
    d = next((d for d in _work.values() if d["key"] == (w.id, chat, cut)), {"state": "fertig"})
    return {"asked": [m["text"] for m in asked], "answers": out, "state": d["state"], "wait": jobs.ahead(d.get("job")), "error": d.get("error", ""), "most": ANSWERS}


def again(k: str, mid: int):
    """Eine neue Antwort in Auftrag geben. Fertig ist sie, wenn answers() „fertig“ meldet."""
    from . import chats
    if chats.blocked or not packages.ready():
        raise ValueError(chats.blocked or "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    w, chat = _place(k, mid)
    with w.write() as c:
        cut = _spot(c, chat, mid)[0]
        clock.touch(c)
    with _lock:
        if any(d["state"] == "läuft" for d in _work.values()):
            raise ValueError("Es wird gerade schon eine Antwort geschrieben. Einen Moment noch.")
        _work.clear()  # fertige stehen in der Datenbank
        slip = secrets.token_urlsafe(9)
        _work[slip] = {"key": (w.id, chat, cut), "state": "läuft", "job": ""}
    try:
        _work[slip]["job"] = jobs.submit("probe", welt=w.id, chat=chat, zettel=slip)
    except BaseException:
        _work.pop(slip, None)
        raise


def stop(k: str):
    """Doch nicht: Das Fenster wurde geschlossen."""
    wid, _, chat = k.partition(".")
    for slip, d in list(_work.items()):
        if (d["key"][0], str(d["key"][1])) == (wid, chat) and d["state"] == "läuft":
            _work.pop(slip, None)
            ENGINE.cancel(d["job"])


class _Back(Exception):
    """Alles zurück: Es wurde nur nachgesehen."""


def _look(w: db.World, chat: int, cut: int) -> dict:
    """Die Lage, wie sie bei dieser Nachricht war: Was danach kam (in allen Chats), gibt es für einen Augenblick nicht. Gespeichert wird davon nichts."""
    try:
        with w.write() as c:
            m = c.execute("SELECT w_at FROM message WHERE id = ? AND chat = ? AND deleted IS NULL", (cut, chat)).fetchone()
            if m is None:
                raise ValueError("Die Nachricht gibt es nicht mehr.")
            reply, crowd = _spot(c, chat, cut)[2], group.is_group(c, chat)
            there = people.members(c, chat)
            who = reply[0]["sender"] if reply and reply[0]["sender"] in there else group.speaker(c, chat, {}) if crowd else there[0]
            c.execute("UPDATE message SET deleted = ? WHERE id > ? AND deleted IS NULL", (clock.real(), cut))
            db.settle(c)
            x = (group if crowd else mind).look(c, chat, who, None, m["w_at"] + 5)
            raise _Back
    except _Back:
        return x


def _run(job: dict, cancelled):
    """Auftrag „probe“: params welt, chat, zettel."""
    p = job["params"]
    d = _work.get(p["zettel"])
    if d is None:
        return
    try:
        w = db.world(p["welt"])
        chat, cut = d["key"][1:]
        x = _look(w, chat, cut)
        srv = jobs.load(turn.MODEL, cancelled)
        if turn.clear_up(srv, w, x):
            x = _look(w, chat, cut)
        if not x["new"]:
            raise ValueError("Auf diese Nachricht antwortet niemand.")
        r = turn.compose(srv, x, random.randrange(2 ** 24), cancelled)
        if cancelled():
            raise llm.Interrupted
        if r["msgs"] is None:
            raise ValueError("Diesmal kam keine passende Antwort heraus. Versuch es noch einmal.")
        with w.write() as c:
            n = c.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM variant WHERE message = ?", (cut,)).fetchone()[0]
            db.insert(c, "variant", message=cut, n=n, text={"wer": x["who"], "msgs": r["msgs"], "haltung": r["haltung"]})
            c.execute("DELETE FROM variant WHERE message = ? AND n <= ?", (cut, n - ANSWERS))
        d["state"] = "fertig"
    except llm.NoRoom:
        d |= {"state": "fehler", "error": "Auf der Grafikkarte ist gerade kein Platz. Versuch es gleich noch einmal."}
    except KeyError:  # die Testwelt wurde inzwischen gelöscht
        d |= {"state": "fehler", "error": "Diese Testwelt gibt es nicht mehr."}
    except ValueError as e:
        d |= {"state": "fehler", "error": str(e)}


def _over(job: dict):
    d = _work.get(job["params"]["zettel"])
    if d and d["state"] == "läuft":
        d |= {"state": "fehler", "error": "Das hat nicht geklappt. Versuch es bitte noch einmal."}


jobs.HANDLERS["probe"] = _run
jobs.FINISHED["probe"] = _over
