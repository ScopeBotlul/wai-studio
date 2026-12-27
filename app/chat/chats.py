"""Der Chat als Dienst: Nachrichten annehmen, Antworten anstoßen, Verlauf liefern. Darüber liegt nur noch api.py.

Ablauf einer Antwort: send() speichert die Nachricht und merkt in chat.turn „geplant“ vor. Der Taktgeber (ein Thread) startet
den Auftrag, sobald kurz nichts mehr nachkommt. chat.turn steht in der Datenbank, deshalb geht nach einem Neustart nichts verloren:
  geplant → läuft → (leer)      wartet: gerade kein Platz auf der Grafikkarte      fehler: „Nochmal versuchen“"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid as uuidlib

from ..engine import ENGINE
from . import clock, db, digest, guard, jobs, llm, mind, packages, people, turn

SETTLE = 1.2          # so lange nach der letzten Nachricht wartet die Antwort
SETTLE_TYPING = 2.5   # … wenn der Nutzer gerade weiterschreibt
SETTLE_MAX = 12
RETRY = 15            # Grafikkarte belegt: so oft wieder nachsehen
QUIET = 180           # nach so vielen ruhigen Sekunden wird das Gespräch ausgewertet
UNDO = 600            # so lange lassen sich gelöschte Nachrichten zurückholen
MAX_TEXT = 2000
PAGE = 60
BUSY_TEXT = "Die Antwort kommt, sobald auf der Grafikkarte Platz ist."

_wake = threading.Event()
_lock = threading.Lock()
_versions: dict[tuple, int] = {}
_boot = uuidlib.uuid4().hex[:6]
_running: dict[str, str] = {}      # Marke des Zuges -> Auftrag der Engine
_digests: dict[tuple, dict] = {}   # Chat -> {upto, at, tries}
_typing: dict[tuple, float] = {}
_warmed = 0.0
_started = False
blocked: str | None = None         # Grund, warum der Chat nicht startet


# ------------------------------------------------------------------ Hilfen
def key(wid: str, chat: int) -> str:
    return f"{wid}.{chat}"


def find(k: str) -> tuple[db.World, int]:
    wid, _, chat = k.partition(".")
    if not chat.isdigit():
        raise KeyError(k)
    w = db.world(wid)
    with w.read() as c:
        if not c.execute("SELECT 1 FROM chat WHERE id = ?", (int(chat),)).fetchone():
            raise KeyError(k)
    return w, int(chat)


def changed(wid: str, chat: int):
    """Es gibt etwas Neues zu zeigen (die Seite fragt nur nach dem Unterschied)."""
    with _lock:
        _versions[(wid, chat)] = _versions.get((wid, chat), 0) + 1
    _wake.set()


def _turn(c, chat: int) -> dict | None:
    r = c.execute("SELECT turn FROM chat WHERE id = ?", (chat,)).fetchone()
    return json.loads(r["turn"]) if r and r["turn"] else None


def _set_turn(c, chat: int, t: dict | None):
    c.execute("UPDATE chat SET turn = ? WHERE id = ?", (json.dumps(t, ensure_ascii=False) if t else None, chat))


def _partner(c, chat: int) -> int:
    return c.execute("SELECT m.person FROM chat_member m JOIN person p ON p.id = m.person WHERE m.chat = ? AND p.kind != 'ich'", (chat,)).fetchone()[0]


# ------------------------------------------------------------------ schreiben
def send(k: str, text: str, uid: str, reply: int | None = None) -> dict:
    """Nachricht des Nutzers. Dieselbe uid ein zweites Mal (schlechtes Netz) ändert nichts."""
    w, chat = find(k)
    text = re.sub(r"[^\S\n]+", " ", str(text or "")).strip()
    text = re.sub(r"\n{3,}", "\n\n", "".join(ch for ch in text if ch == "\n" or ch.isprintable()))
    if not text:
        raise ValueError("Die Nachricht ist leer.")
    if len(text) > MAX_TEXT:
        raise ValueError(f"Die Nachricht ist zu lang (höchstens {MAX_TEXT} Zeichen).")
    if not re.fullmatch(r"[\w-]{8,64}", str(uid or "")):
        raise ValueError("Die Nachricht hat keine gültige Kennung.")
    v = guard.scan(text)
    if v.level == "nein" and v.kind == "minderjährig":
        raise ValueError("Das geht hier nicht: Alle Figuren sind erwachsen, und dabei bleibt es.")
    extra = {} if v.level == "ok" else {"schutz": "prüfen" if v.level == "prüfen" else "sexuell"}
    with w.write() as c:
        old = c.execute("SELECT id FROM message WHERE uuid = ?", (uid,)).fetchone()
        if old:
            return {"id": old["id"], "neu": False}
        if clock.paused(c):
            raise ValueError("Die Welt ist angehalten. Lass sie zuerst weiterlaufen.")
        now, w_at, me = clock.real(), clock.touch(c), people.me(c)
        if reply:
            q = c.execute("SELECT text, extra FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind = 'text' AND visible <= ?", (reply, chat, now)).fetchone()
            if q and not json.loads(q["extra"]).get("schutz"):
                extra["zitat"] = q["text"][:120]
            else:
                reply = None
        # Was sie noch „tippt“, hat niemand gesehen: weg damit, sie überlegt neu
        c.execute("DELETE FROM message WHERE chat = ? AND visible > ? AND sender != ?", (chat, now, me["id"]))
        mid = db.insert(c, "message", chat=chat, sender=me["id"], text=text, uuid=uid, reply_to=reply, extra=extra, w_at=w_at, at=now, visible=now)
        c.execute("UPDATE chat_member SET seen = ? WHERE chat = ? AND person = ?", (mid, chat, me["id"]))
        c.execute("UPDATE chat SET rev = rev + 1, contact = 'offen' WHERE id = ?", (chat,))
        before = _plan(c, chat, now + SETTLE, first=now)
    _typing.pop((w.id, chat), None)
    _stop_job(before)
    changed(w.id, chat)
    return {"id": mid, "neu": True}


def _plan(c, chat: int, due: float, **more) -> dict | None:
    """Antwort vormerken. Rückgabe: was vorher lief (muss nach der Transaktion abgebrochen werden)."""
    before = _turn(c, chat)
    rev = c.execute("SELECT rev FROM chat WHERE id = ?", (chat,)).fetchone()["rev"]
    _set_turn(c, chat, {"state": "geplant", "rev": rev, "due": due, "mark": uuidlib.uuid4().hex[:12]} | more)
    return before


def _stop_job(t: dict | None):
    if t:
        with _lock:
            jid = _running.pop(t.get("mark", ""), None)
        if jid:
            ENGINE.cancel(jid)


def typing(k: str):
    """Der Nutzer tippt: mit der Antwort warten und das Modell schon einmal bereitstellen."""
    global _warmed
    w, chat = find(k)
    now = time.monotonic()
    _typing[(w.id, chat)] = now
    if now - _warmed > 60 and not llm.LLM.alive() and packages.ready() and not llm.fullscreen():
        _warmed = now
        with w.read() as c:
            who = _partner(c, chat)
        jobs.submit("wärmen", background=True, welt=w.id, chat=chat, person=who)


def _warm(job: dict, cancelled):
    """Modell laden und den bisherigen Verlauf schon einmal lesen lassen: Dann dauert die erste Antwort nur halb so lang."""
    p = job["params"]
    try:
        srv = jobs.load(turn.MODEL, cancelled)
    except llm.NoRoom:
        return  # dann eben nicht
    with db.world(p["welt"]).read() as c:
        x = mind.look(c, p["chat"], p["person"])
    srv.complete(srv.prompt(mind.messages(x["system"], x["turns"], "")), n=1, temp=0)


jobs.HANDLERS["wärmen"] = _warm


def ask_first(k: str):
    """„Mara soll anfangen“: ein Zug ohne Nachricht des Nutzers."""
    w, chat = find(k)
    with w.write() as c:
        if _turn(c, chat):
            return
        last = c.execute("SELECT sender, at FROM message WHERE chat = ? AND deleted IS NULL ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
        if last is not None:
            raise ValueError("Ihr schreibt schon.")
        clock.touch(c)
        c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
        _plan(c, chat, clock.real())
    changed(w.id, chat)


def retry(k: str):
    w, chat = find(k)
    with w.write() as c:
        t = _turn(c, chat)
        if t and t["state"] in ("fehler", "wartet"):
            _set_turn(c, chat, t | {"state": "geplant", "due": clock.real(), "try": t.get("try", 0) + 1, "mark": uuidlib.uuid4().hex[:12]})
    changed(w.id, chat)


def skip(k: str):
    """Fehlgeschlagene oder wartende Antwort fallen lassen."""
    w, chat = find(k)
    with w.write() as c:
        t = _turn(c, chat)
        _set_turn(c, chat, None)
    _stop_job(t)
    changed(w.id, chat)


# ------------------------------------------------------------------ Rückmeldungen des Auftrags
def turn_failed(w: db.World, chat: int, rev: int, text: str, retry: bool = True):
    _end(w, chat, rev, {"state": "fehler", "text": text, "again": retry})


def _end(w: db.World, chat: int, rev: int, new: dict | None, mark: str | None = None):
    with w.write() as c:
        t = _turn(c, chat)
        if t and t["rev"] == rev and (mark is None or t.get("mark") == mark):
            _set_turn(c, chat, t | new if new else None)
    changed(w.id, chat)


def _turn_over(job: dict):
    """Zug endgültig zu Ende. Hat er nichts gespeichert, steht hier, warum."""
    p = job["params"]
    with _lock:
        _running.pop(p["mark"], None)
    w = db.world(p["welt"])
    if job["status"] == "fehler":
        _end(w, p["chat"], p["rev"], {"state": "fehler", "text": job["error"] or "Unbekannter Fehler", "again": True}, p["mark"])
    elif job["status"] == "abgebrochen":
        _end(w, p["chat"], p["rev"], None, p["mark"])


def _turn_job(job: dict, cancelled):
    p = job["params"]
    try:
        turn.run(job, cancelled)
    except llm.NoRoom:
        _end(db.world(p["welt"]), p["chat"], p["rev"], {"state": "wartet", "due": clock.real() + RETRY, "text": BUSY_TEXT}, p["mark"])


jobs.HANDLERS["zug"] = _turn_job
jobs.FINISHED["zug"] = _turn_over


# ------------------------------------------------------------------ Taktgeber
def start():
    """Einmal beim Programmstart. Ohne eingerichteten Chat tut der Thread nichts."""
    global _started, blocked
    with _lock:
        if _started:
            return
        _started = True
    if not guard.selftest():
        blocked = "Der Chat startet nicht, weil sein fester Schutz verändert wurde. Bitte WAI Studio neu installieren."
        print("[Chat]", blocked)
        return
    threading.Thread(target=_loop, daemon=True, name="chat").start()


def _loop():
    fresh, bad = True, 0
    while True:
        try:
            wait = _round(fresh)
            fresh, bad = False, 0
        except Exception as e:  # noqa: BLE001 – der Taktgeber darf nie sterben
            bad += 1
            print("[Chat] Taktgeber:", type(e).__name__, e)
            wait = min(60, 5 * bad)
        _wake.wait(max(0.05, wait))
        _wake.clear()


def _round(fresh: bool) -> float:
    """Alles anstoßen, was fällig ist. Rückgabe: Sekunden bis zum nächsten Blick."""
    wait = 60.0
    for wid, _ in db.worlds():
        w = db.world(wid)
        if fresh:
            with w.write() as c:  # beim letzten Beenden mitten in einer Antwort? Dann noch einmal von vorn
                for r in c.execute("SELECT id FROM chat WHERE turn IS NOT NULL").fetchall():
                    t = _turn(c, r["id"])
                    if t["state"] == "läuft":
                        _set_turn(c, r["id"], t | {"state": "geplant", "due": clock.real(), "mark": uuidlib.uuid4().hex[:12]})
        with w.read() as c:
            chats = c.execute("SELECT c.id, c.digested, (SELECT MAX(id) FROM message WHERE chat = c.id) AS last, (SELECT MAX(visible) FROM message WHERE chat = c.id) AS shown, "
                              "c.turn FROM chat c WHERE c.archived = 0").fetchall()
        for r in chats:
            now = clock.real()
            t = json.loads(r["turn"]) if r["turn"] else None
            if t and t["state"] in ("geplant", "wartet"):
                wait = min(wait, _start_turn(w, r["id"], t, now))
            elif not t and r["last"]:
                wait = min(wait, _start_digest(w, r, now))
        wait = min(wait, _tidy(w))
    return wait


def _start_turn(w: db.World, chat: int, t: dict, now: float) -> float:
    due, typed = t["due"], _typing.get((w.id, chat))
    if t["state"] == "geplant" and t.get("first") and typed is not None:
        due = min(max(due, now + SETTLE_TYPING - (time.monotonic() - typed)), t["first"] + SETTLE_MAX)
    if due > now:
        return min(due - now, 60)
    if not packages.ready():
        return turn_failed(w, chat, t["rev"], "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).") or 60
    if t["state"] == "wartet" and not llm.LLM.alive():
        try:
            llm.plan(turn.MODEL, llm.vram_room(), llm.ram_free())
        except llm.NoRoom:  # noch nicht: gar nicht erst einen Auftrag anlegen
            with w.write() as c:
                if (n := _turn(c, chat)) and n.get("mark") == t["mark"]:
                    _set_turn(c, chat, n | {"due": now + RETRY})
            return RETRY
    with w.write() as c:
        n = _turn(c, chat)
        if not n or n.get("mark") != t["mark"]:
            return 0.05
        _set_turn(c, chat, n | {"state": "läuft"})
        who = _partner(c, chat)
    # Die Datenbank ist hier wieder frei: nie die Engine rufen, solange man schreibt
    with _lock:
        _running[t["mark"]] = jid = jobs.submit("zug", welt=w.id, chat=chat, person=who, rev=t["rev"], versuch=t.get("try", 0), mark=t["mark"])
    with w.read() as c:
        n = _turn(c, chat)
    if n is None or n.get("mark") != t["mark"]:  # genau dazwischen kam eine neue Nachricht
        ENGINE.cancel(jid)
    changed(w.id, chat)
    return 60


def _start_digest(w: db.World, r, now: float) -> float:
    k, idle = (w.id, r["id"]), now - r["shown"]
    if idle < QUIET:
        return QUIET - idle
    d = _digests.get(k)
    if d and d["upto"] == r["last"] and (d["done"] or d["tries"] >= 3 or now - d["at"] < 900):
        return 60
    if r["digested"] >= r["last"] and not digest.needs_compress(w, r["id"]):
        _digests[k] = {"upto": r["last"], "at": now, "tries": 0, "done": True}
        return 60
    if not packages.ready() or (not llm.LLM.alive() and (llm.fullscreen() or ENGINE.waiting("mode"))):
        return 60
    _digests[k] = {"upto": r["last"], "at": now, "tries": (d["tries"] if d and d["upto"] == r["last"] else 0) + 1, "done": False}
    jobs.submit("notiz", background=True, welt=w.id, chat=r["id"])
    return 60


def _digest_over(job: dict):
    d = _digests.get((job["params"]["welt"], job["params"]["chat"]))
    if d and job["status"] == "fertig":
        d["done"] = True


def _digest_job(job: dict, cancelled):
    try:
        digest.run(job, cancelled)
    except llm.NoRoom:
        job["status"], job["message"] = "abgebrochen", "Kein Platz"  # später noch einmal


jobs.HANDLERS["notiz"] = _digest_job
jobs.FINISHED["notiz"] = _digest_over


def _tidy(w: db.World) -> float:
    """Gelöschtes nach der Frist wirklich entfernen und einmal am Tag sichern."""
    now = time.time()
    with w.read() as c:
        first = c.execute("SELECT MIN(deleted) FROM message WHERE deleted IS NOT NULL").fetchone()[0]
        some = c.execute("SELECT 1 FROM message LIMIT 1").fetchone()
        done, today = db.meta(c, "backup"), time.strftime("%Y-%m-%d")
    if (first and first < now - UNDO) or w.get("purge"):
        w.purge(now - UNDO)
        first = None
    if some and done != today:
        w.backup()
        w.set("backup", today)
    return max(1.0, first + UNDO - now) if first else 60


# ------------------------------------------------------------------ lesen
def overview() -> dict:
    """Für die Chat-Liste und die Einrichtung."""
    out = {"blocked": blocked or packages.blocked(), "ready": packages.ready(), "me": None, "chats": [], "worlds": [], "unread": 0}
    for wid, info in db.worlds():
        w, now = db.world(wid), clock.real()
        with w.read() as c:
            me = people.me(c)
            if me is None:
                continue
            out["me"] = {"name": me["name"], "pron": me["pron"]}
            out["worlds"].append({"id": wid, "kind": info["kind"], "clock": _clock(c), "options": clock.options(c)})
            for r in c.execute("SELECT * FROM chat WHERE archived = 0").fetchall():
                fig = people.figure(c, _partner(c, r["id"]))
                last = c.execute("SELECT text, kind, sender, visible FROM message WHERE chat = ? AND deleted IS NULL AND visible <= ? AND kind IN ('text', 'bild', 'video') ORDER BY id DESC LIMIT 1",
                                 (r["id"], now)).fetchone()
                n = _unread(c, r["id"], me["id"], now)
                out["unread"] += n
                out["chats"].append({"key": key(wid, r["id"]), "world": wid, "kind": r["kind"], "title": r["title"] or fig["name"], "about": people.fill(fig["card"]["kurz"], fig["tok"]),
                                     "picture": fig["picture"], "unread": n, "at": last["visible"] if last else r["created"], "typing": _is_typing(c, r["id"], now),
                                     "last": {"text": last["text"][:120], "me": last["sender"] == me["id"]} if last else None})
        note = w.dir / "hinweis.txt"
        if note.is_file():
            out["note"] = note.read_text(encoding="utf-8")
    out["chats"].sort(key=lambda x: -x["at"])
    return out


def _unread(c, chat: int, me: int, now: float) -> int:
    return c.execute("SELECT COUNT(*) FROM message WHERE chat = ? AND sender != ? AND deleted IS NULL AND visible <= ? AND kind IN ('text', 'bild', 'video') "
                     "AND id > (SELECT seen FROM chat_member WHERE chat = ? AND person = ?)", (chat, me, now, chat, me)).fetchone()[0]


def _is_typing(c, chat: int, now: float) -> bool:
    t = _turn(c, chat)
    return bool(t and t["state"] == "läuft" or c.execute("SELECT 1 FROM message WHERE chat = ? AND visible > ?", (chat, now)).fetchone())


def _clock(c) -> dict:
    n = clock.now(c)
    return {"now": n, "label": clock.long_label(n), "lead": clock.lead(c), "paused": clock.paused(c)}


def _message(r, me: int, replies: dict) -> dict:
    x = json.loads(r["extra"])
    d = {"id": r["id"], "me": r["sender"] == me, "kind": r["kind"], "text": r["text"], "at": r["w_at"]}
    if r["reply_to"]:
        q = replies.get(r["reply_to"])
        d["reply"] = {"id": r["reply_to"], "text": q["text"][:120], "me": q["sender"] == me} if q else {"id": 0, "text": "Gelöschte Nachricht", "me": False}
    if x.get("schutz") == "minderjährig":
        d["blocked"] = True
    return d


def view(k: str, tag: str = "", before: int | None = None, around: int | None = None) -> dict:
    """Sichtbarer Verlauf. Kennt die Seite den Stand schon (tag), kommt nur zurück, was sich ständig ändert."""
    w, chat = find(k)
    now = clock.real()
    with w.read() as c:
        me, who = people.me(c), _partner(c, chat)
        t, last = _turn(c, chat), c.execute("SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ? AND visible <= ?", (chat, now)).fetchone()[0]
        seen = c.execute("SELECT seen FROM chat_member WHERE chat = ? AND person = ?", (chat, who)).fetchone()[0]
        new = f"{_boot}-{_versions.get((w.id, chat), 0)}-{last}-{seen}"
        out = {"tag": new, "typing": _is_typing(c, chat, now), "seen": seen, "clock": _clock(c), "unread": _unread(c, chat, me["id"], now),
               "status": {"state": t["state"], "text": t.get("text", ""), "again": t.get("again", True)} if t and t["state"] in ("wartet", "fehler") else None}
        if tag == new and before is None and around is None:
            return out | {"same": True}
        cond, args = "chat = ? AND deleted IS NULL AND visible <= ?", [chat, now]
        if around is not None:
            mid = c.execute(f"SELECT id FROM message WHERE {cond} AND id <= ? ORDER BY id DESC LIMIT 1 OFFSET 20", (*args, around)).fetchone()
            rs = c.execute(f"SELECT * FROM message WHERE {cond} AND id >= ? ORDER BY id", (*args, mid[0] if mid else 0)).fetchall()
        else:
            rs = c.execute(f"SELECT * FROM message WHERE {cond} AND id < ? ORDER BY id DESC LIMIT ?", (*args, before or 1 << 60, PAGE)).fetchall()[::-1]
        more = bool(rs) and c.execute(f"SELECT 1 FROM message WHERE {cond} AND id < ?", (*args, rs[0]["id"])).fetchone() is not None
        ids = {r["reply_to"] for r in rs if r["reply_to"]}
        replies = {r["id"]: r for r in c.execute(f"SELECT id, text, sender FROM message WHERE deleted IS NULL AND id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else {}
        fig = people.figure(c, who)
        undo = c.execute("SELECT COUNT(*) FROM message WHERE chat = ? AND deleted > ?", (chat, time.time() - UNDO)).fetchone()[0]
        return out | {"messages": [_message(r, me["id"], replies) for r in rs], "more": more, "options": clock.options(c), "undo": undo, "me": me["name"],
                      "person": {"id": who, "name": fig["name"], "about": people.fill(fig["card"]["kurz"], fig["tok"]), "picture": fig["picture"],
                                 "start": people.fill(fig["card"].get("anfang", {}).get("kurz", ""), me["tok"])}}


def seen(k: str, mid: int):
    w, chat = find(k)
    with w.write() as c:
        me = people.me(c)["id"]
        c.execute("UPDATE chat_member SET seen = MAX(seen, ?) WHERE chat = ? AND person = ?", (mid, chat, me))
    _wake.set()


def search(k: str, q: str) -> list[dict]:
    w, chat = find(k)
    q = str(q or "").strip()[:100]
    if len(q) < 2:
        return []
    with w.read() as c:
        me = people.me(c)["id"]
        base = "SELECT m.id, m.text, m.sender, m.w_at FROM message m WHERE m.chat = ? AND m.deleted IS NULL AND m.visible <= ? AND m.kind = 'text' AND "
        if len(q) >= 3:
            sql, arg = base + "m.id IN (SELECT rowid FROM message_fts WHERE message_fts MATCH ?)", '"' + q.replace('"', '""') + '"'
        else:
            sql, arg = base + "m.text LIKE ? ESCAPE '\\'", "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        rs = c.execute(sql + " ORDER BY m.id DESC LIMIT 60", (chat, clock.real(), arg)).fetchall()
        return [{"id": r["id"], "text": r["text"], "me": r["sender"] == me, "when": clock.long_label(r["w_at"])} for r in rs]


# ------------------------------------------------------------------ löschen, vorspulen, von vorn
def remove(k: str, ids: list[int]) -> int:
    """Ausblenden. Zehn Minuten lang geht „Rückgängig“, danach ist es endgültig weg."""
    w, chat = find(k)
    with w.write() as c:
        n = sum(c.execute("UPDATE message SET deleted = ? WHERE id = ? AND chat = ? AND deleted IS NULL AND visible <= ?", (time.time(), int(i), chat, clock.real())).rowcount for i in ids[:500])
        if n:  # eine laufende Antwort bezieht sich vielleicht darauf
            c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
            before = _turn(c, chat)
            if before:
                left = c.execute("SELECT sender FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text' ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
                if left and left["sender"] == people.me(c)["id"]:
                    _plan(c, chat, clock.real() + SETTLE)
                else:
                    _set_turn(c, chat, None)
    if n:
        _stop_job(before)
        changed(w.id, chat)
    return n


def undo(k: str) -> int:
    w, chat = find(k)
    with w.write() as c:
        n = c.execute("UPDATE message SET deleted = NULL WHERE chat = ? AND deleted > ?", (chat, time.time() - UNDO)).rowcount
        if n:
            c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
    changed(w.id, chat)
    return n


def jump(k: str, option: str) -> str:
    """Zeit vorspulen: für die ganze Welt, die Marke steht in diesem Chat."""
    w, chat = find(k)
    with w.write() as c:
        o = next((o for o in clock.options(c) if o["id"] == option), None)
        if o is None:
            raise ValueError("So weit lässt sich die Zeit gerade nicht vorspulen.")
        if _turn(c, chat) or c.execute("SELECT 1 FROM message WHERE chat = ? AND visible > ?", (chat, clock.real())).fetchone():
            raise ValueError("Es kommt gerade noch eine Antwort. Gleich noch einmal versuchen.")
        clock.jump(c, o["target"])
        n = clock.now(c)
        db.insert(c, "message", chat=chat, kind="zeit", text=clock.long_label(n), w_at=n, at=clock.real(), visible=clock.real())
        db.insert(c, "log", at=clock.real(), w_at=n, what="vorgespult", detail=o["label"])
    changed(w.id, chat)
    return o["text"]


def restart(wid: str, forever: bool = False):
    """Von vorn beginnen: Die alte Welt wird abgelegt oder endgültig gelöscht. Einrichten legt danach eine neue an."""
    w = db.world(wid)
    with w.write() as c:
        ts = [_turn(c, r["id"]) for r in c.execute("SELECT id FROM chat").fetchall()]
        c.execute("UPDATE chat SET turn = NULL, rev = rev + 1")
    for t in ts:
        _stop_job(t)
    if forever:
        db.delete(wid)
    else:
        db.archive(wid)
    _wake.set()


def dismiss_note(wid: str):
    f = db.world(wid).dir / "hinweis.txt"
    if f.is_file():
        os.replace(f, f.with_name("hinweis-gelesen.txt"))
