"""Der Chat als Dienst: Nachrichten annehmen, Antworten anstoßen, Verlauf liefern. Darüber liegt nur noch api.py.

Ablauf einer Antwort: send() speichert die Nachricht und merkt in chat.turn „geplant“ vor. Der Taktgeber (ein Thread) startet
den Auftrag, sobald kurz nichts mehr nachkommt. chat.turn steht in der Datenbank, deshalb geht nach einem Neustart nichts verloren:
  geplant → läuft → (leer)      wartet: gerade kein Platz auf der Grafikkarte      fehler: „Nochmal versuchen“"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import uuid as uuidlib

from .. import config, notify, nvml
from ..engine import ENGINE, is_chat
from ..jobqueue import LOW
from . import care, clock, db, digest, emoji, export, group, guard, jobs, lab, llm, meet, mind, packages, people, photo, scene, turn, world

SETTLE = 1.2          # so lange nach der letzten Nachricht wartet die Antwort
SETTLE_TYPING = 2.5   # … wenn der Nutzer gerade weiterschreibt
SETTLE_MAX = 12
RETRY = 15            # Grafikkarte belegt: so oft wieder nachsehen
QUIET = 180           # nach so vielen ruhigen Sekunden wird das Gespräch ausgewertet
QUIET_TALE = 20       # … beim Rollenspiel: Dort wird nur zusammengefasst, und eine lange Szene kennt keine Pausen (ein langes Treffen auch nicht)
UNDO = 600            # so lange lassen sich gelöschte Nachrichten zurückholen
MAX_TEXT = 2000
PAGE = 60
BUSY_TEXT = "Die Antwort kommt, sobald auf der Grafikkarte Platz ist."
# Mit einer kleinen Pause gespeicherte Nachrichten „tippt“ die Figur noch. at > jetzt: Die Windows-Uhr wurde zurückgestellt, das war längst zu sehen
SHOWN, HIDDEN = "(visible <= ? OR at > ?)", "(visible > ? AND at <= ?)"  # je zweimal die jetzige Zeit
_EMOJI = "\u2190-\u2bff\ufe0f\U0001f000-\U0001fbff"

_wake = threading.Event()
_lock = threading.Lock()
_versions: dict[tuple, int] = {}
_boot = uuidlib.uuid4().hex[:6]
_running: dict[str, str] = {}      # Marke des Zuges -> Auftrag der Engine
_digests: dict[tuple, dict] = {}   # Chat -> {upto, at, tries}
_typing: dict[tuple, float] = {}
_warmed = 0.0
_ticks: dict[str, float] = {}      # Welt -> wann ihr Leben zuletzt weitergerechnet wurde
_full: dict[str, float] = {}       # Welt -> bis dahin passt das Sprachmodell nicht auf die Karte
_rest: dict[str, float] = {}       # Welt -> bis dahin meldet sich niemand (nach dem Aufwachen)
_free_since: float | None = None   # seit wann der PC nichts Wichtiges zu tun hat
_started = False
_recovered: set[str] = set()       # Welten, deren unterbrochene Antworten nach dem Start schon wieder vorgemerkt sind
_lost: dict[str, float] = {}       # Zug ohne Auftrag -> seit wann (konnte er am Ende nicht speichern?)
_shelved: set[str] = set()         # abgelegte Welten, in denen nichts Gelöschtes mehr liegt
_said = ""                         # letzte Meldung des Taktgebers, damit das Protokoll nicht vollläuft
blocked: str | None = None         # Grund, warum der Chat nicht startet


# ------------------------------------------------------------------ Hilfen
def key(wid: str, chat: int) -> str:
    return f"{wid}.{chat}"


def find(k: str) -> tuple[db.World, int]:
    wid, _, chat = k.partition(".")
    if not chat.isdigit() or wid not in dict(db.worlds()):  # auch abgelegte Welten: Ein zweites Fenster soll nicht im alten Chat weiterschreiben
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


def _model(w: db.World) -> str:
    return scene.model() if w.kind == "rollenspiel" else turn.MODEL


def quiet(c, chat: int):
    """Beendet mit einem Fehler, wenn hier gerade jemand schreibt."""
    if (t := _turn(c, chat)) and t["state"] in ("geplant", "läuft"):
        raise ValueError("Es wird gerade geschrieben. Gleich noch einmal versuchen.")


def free_text(text, most: int, what: str) -> str:
    """Text des Nutzers, der später im Auftrag an das Modell steht. Eindeutiges wird abgelehnt, Mehrdeutiges auch:
    Hier fragt niemand mehr nach."""
    t = _clean(str(text or ""))
    if len(t) > most:
        raise ValueError(f"{what} ist zu lang (höchstens {most} Zeichen).")
    v = guard.scan(t)
    if v.level != "ok" and v.kind == "minderjährig":
        raise ValueError(f"{what}: Alle Figuren sind erwachsen. Bitte ohne Altersangaben unter 18 und ohne Schulkinder beschreiben.")
    if v.level != "ok":
        raise ValueError(f"{what}: Sexuelle Inhalte gehen hier nicht. Bitte anders beschreiben.")
    return t


# „lass mich in ruhe“ gilt: Danach schreibt sie nicht mehr von sich aus, bis er wieder schreibt
_LEAVE = re.compile(r"\b(?:lass|lasst) mich (?:(?:bitte|einfach|endlich|jetzt|mal|doch) )*in (?:ruhe|frieden)\b|\bschreib\w* mir (?:(?:bitte|einfach|jetzt) )*(?:nicht mehr|nie wieder|nie mehr)\b|"
                    r"\bmeld\w* dich (?:(?:bitte|einfach|jetzt) )*(?:nicht mehr|nie wieder|nicht wieder|nie mehr)\b|\b(?:will|möchte) kein\w* kontakt\b|\bkein kontakt mehr\b|\bhör auf,? mir zu schreiben\b", re.I)


_BACK = re.compile(r"\b(?:sorry|spaß|scherz|war nicht so gemeint|doch nicht|tut mir leid)\b", re.I)


# ------------------------------------------------------------------ schreiben
def _clean(text: str) -> str:
    """Unsichtbares und Steuerzeichen weg. Verbundene Emojis (🤷‍♂️) und solche, die Python noch nicht kennt, bleiben ganz."""
    t = "".join(ch for ch in text if ch in "\n\u200d" or ch.isprintable() or 0x1F000 <= ord(ch) <= 0x1FBFF)
    t = re.sub(rf"(?<![{_EMOJI}])\u200d|\u200d(?![{_EMOJI}])", "", t)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[^\S\n]+", " ", t)).strip()


def send(k: str, text: str, uid: str, reply: int | None = None) -> dict:
    """Nachricht des Nutzers. Dieselbe uid ein zweites Mal (schlechtes Netz) ändert nichts."""
    w, chat = find(k)
    text = _clean(str(text or ""))
    if not text:
        raise ValueError("Die Nachricht ist leer.")
    if len(text) > MAX_TEXT:
        raise ValueError(f"Die Nachricht ist zu lang (höchstens {MAX_TEXT} Zeichen).")
    if not re.fullmatch(r"[\w-]{8,64}", str(uid or "")):
        raise ValueError("Die Nachricht hat keine gültige Kennung.")
    v = guard.scan(text)
    if v.level == "nein" and v.kind == "minderjährig":
        raise ValueError(care.REFUSED if care.unclear(text, True) else "Das geht hier nicht: Alle Figuren sind erwachsen, und dabei bleibt es.")
    extra = {} if v.level == "ok" else {"schutz": "prüfen" if v.level == "prüfen" else "sexuell"}
    with w.write() as c:
        old = c.execute("SELECT id FROM message WHERE uuid = ?", (uid,)).fetchone()
        if old:
            return {"id": old["id"], "neu": False}
        tale = scene.is_tale(w, c, chat)
        if not tale and care.danger(text):  # Der Hinweis auf Hilfe wartet nicht auf das Modell. In Geschichten entscheidet es, wer gemeint ist
            extra["not"] = "gefahr"
        if (meet.of(c, chat) or {}).get("ende"):
            raise ValueError("Dieses Treffen ist vorbei. Schreib im Chat weiter.")
        if clock.paused(c):
            raise ValueError("Die Welt ist angehalten. Lass sie zuerst weiterlaufen.")
        now, w_at, me = clock.real(), clock.touch(c), people.me(c)
        if reply:
            q = c.execute(f"SELECT extra FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind = 'text' AND {SHOWN}", (reply, chat, now, now)).fetchone()
            if not q or not mind.usable(json.loads(q["extra"])):
                reply = None
        # Was sie noch „tippt“, hat niemand gesehen: weg damit, sie überlegt neu
        again = [r[0] for r in c.execute(f"SELECT sender FROM message m WHERE chat = ? AND {HIDDEN} AND sender != ? AND NOT EXISTS (SELECT 1 FROM message v WHERE v.chat = m.chat AND v.turn = m.turn AND v.id < m.id AND v.visible <= ?) GROUP BY sender ORDER BY MIN(id)",
                                         (chat, now, now, me["id"], now)).fetchall()]
        c.execute(f"DELETE FROM message WHERE chat = ? AND {HIDDEN} AND sender != ?", (chat, now, now, me["id"]))
        mid = db.insert(c, "message", chat=chat, sender=me["id"], text=text, uuid=uid, reply_to=reply, extra=extra, w_at=w_at, at=now, visible=now, pushed=1)
        c.execute("UPDATE chat_member SET seen = ? WHERE chat = ? AND person = ?", (mid, chat, me["id"]))
        c.execute("UPDATE chat SET rev = rev + 1, contact = ? WHERE id = ?", ("pause" if not tale and _left(c, chat, me["id"], w_at) else "offen", chat))
        more = {}
        if tale:
            more = {"rest": min(scene.ROUND, len(people.members(c, chat)))}
        elif group.is_group(c, chat):
            more = group.still(_turn(c, chat), group.answers(c, chat, text, reply) if v.level == "ok" else {"rest": 1}, again)
        if more is None:  # Dazu sagt gerade niemand etwas, gelesen haben es alle
            before = _turn(c, chat)
            _set_turn(c, chat, None)
            c.execute("UPDATE chat_member SET seen = ? WHERE chat = ?", (mid, chat))
        else:
            before = _plan(c, chat, now + SETTLE, first=now, **more)
    _typing.pop((w.id, chat), None)
    _stop_job(before)
    changed(w.id, chat)
    return {"id": mid, "neu": True}


def react(k: str, mid: int, mark: str | None):
    """Der Nutzer heftet ein Emoji an eine Nachricht oder nimmt es wieder weg. Darauf antwortet niemand, aber sie sieht es."""
    if mark is not None and not emoji.fine(mark):
        raise ValueError("Dieses Emoji geht hier nicht.")
    w, chat = find(k)
    with w.write() as c:
        me, now = people.me(c)["id"], clock.real()
        r = c.execute(f"SELECT id FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind IN ('text', 'bild') AND sender IS NOT NULL AND sender != ? AND {SHOWN}", (mid, chat, me, now, now)).fetchone()
        if r is None or scene.is_tale(w, c, chat):
            raise ValueError("Auf diese Nachricht kann man nicht reagieren.")
        emoji.put(c, mid, me, mark)
    changed(w.id, chat)


def _left(c, chat: int, me: int, n: float) -> bool:
    """Will er seine Ruhe? Das gilt auch, wenn er gleich danach noch etwas nachschiebt („ich mein das ernst“)."""
    for r in c.execute("SELECT text FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL AND kind = 'text' AND w_at > ? AND id > "
                       "(SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ? AND sender != ? AND deleted IS NULL AND kind IN ('text', 'gelesen')) ORDER BY id DESC", (chat, me, n - 600, chat, me)).fetchall():
        if _LEAVE.search(r[0]) and "?" not in r[0]:
            return True
        if _BACK.search(r[0]):
            return False
    return False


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
            who = people.members(c, chat)[0]
        jobs.submit("wärmen", background=True, welt=w.id, chat=chat, person=who)


def _warm(job: dict, cancelled):
    """Modell laden und den bisherigen Verlauf schon einmal lesen lassen: Dann dauert die erste Antwort nur halb so lang."""
    p = job["params"]
    typed = _typing.get((p["welt"], p["chat"]))
    if typed is None or time.monotonic() - typed > 30:
        return  # inzwischen abgeschickt oder gegangen: Dafür kommt kein Bild-Modell von der Karte
    try:
        srv = jobs.load(_model(w := db.world(p["welt"])), cancelled)
    except llm.NoRoom:
        return  # dann eben nicht
    with w.read() as c:
        x = scene.look(c, p["chat"], p["person"]) if scene.is_tale(w, c, p["chat"]) else None
    if x:
        srv.complete(srv.prompt(scene.messages(x, "")), n=1, temp=0)
        return
    with w.read() as c:
        x = (group if group.is_group(c, p["chat"]) else mind).look(c, p["chat"], p["person"])
    srv.complete(srv.prompt(mind.messages(x["system"], x["turns"], "")), n=1, temp=0)


jobs.HANDLERS["wärmen"] = _warm


def ask_first(k: str):
    """„Mara soll anfangen“: ein Zug ohne Nachricht des Nutzers."""
    w, chat = find(k)
    with w.write() as c:
        if _turn(c, chat):
            return
        if c.execute("SELECT 1 FROM message WHERE chat = ? AND deleted IS NULL AND kind IN ('text', 'bild', 'video') LIMIT 1", (chat,)).fetchone():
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
def turn_failed(w: db.World, chat: int, rev: int, text: str, retry: bool = True, mark: str | None = None):
    _end(w, chat, rev, {"state": "fehler", "text": text, "again": retry}, mark)


def _end(w: db.World, chat: int, rev: int, new: dict | None, mark: str | None = None):
    with w.write() as c:
        t = _turn(c, chat)
        if t and t["rev"] == rev and (mark is None or t.get("mark") == mark):
            _set_turn(c, chat, t | new if new else None)
    changed(w.id, chat)


KEEP = ("rest", "wer", "neu", "wen", "kette", "zusehen", "leise", "thema")  # davon hängt ab, wer noch drankommt


def _turn_over(job: dict):
    """Zug endgültig zu Ende. Hat er nichts gespeichert, steht hier, warum."""
    p = job["params"]
    with _lock:
        _running.pop(p["mark"], None)
    try:
        w = db.world(p["welt"])
    except KeyError:
        return  # diese Welt wurde inzwischen gelöscht
    if job["status"] == "fertig":  # Der Verlauf hat sich währenddessen geändert, ohne dass jemand neu geplant hat: noch einmal
        with w.write() as c:
            t = _turn(c, p["chat"])
            if t and t["state"] == "läuft" and t.get("mark") == p["mark"]:
                _plan(c, p["chat"], clock.real(), **{k: t[k] for k in KEEP if k in t})
        changed(w.id, p["chat"])
    elif job["status"] == "fehler":
        _end(w, p["chat"], p["rev"], {"state": "fehler", "text": job["error"] or "Unbekannter Fehler", "again": True}, p["mark"])
    elif job["status"] == "abgebrochen":
        _end(w, p["chat"], p["rev"], None, p["mark"])


def _turn_job(job: dict, cancelled):
    p = job["params"]
    try:
        (scene if p["kind"] == "szene" else turn).run(job, cancelled)
    except llm.NoRoom:  # Unterhalten sich die Figuren von selbst, hört das Gespräch eben auf
        _end(db.world(p["welt"]), p["chat"], p["rev"], None if job["prio"] == LOW else {"state": "wartet", "due": clock.real() + RETRY, "text": BUSY_TEXT}, p["mark"])


for _k in ("zug", "szene"):
    jobs.HANDLERS[_k], jobs.FINISHED[_k] = _turn_job, _turn_over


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
    _guarded(export.sweep, 0)
    while True:
        _wake.wait(max(0.05, _guarded(_round, 5.0)))
        _wake.clear()


def _guarded(f, wait: float, *a) -> float:
    """Der Taktgeber darf nie sterben, und ein Fehler in einer Welt hält die anderen nicht auf."""
    global _said
    try:
        return f(*a)
    except Exception as e:  # noqa: BLE001
        if (said := f"{type(e).__name__} {e}") != _said:
            _said = said
            print("[Chat] Taktgeber:", said)
        return wait


def _round() -> float:
    """Alles anstoßen, was fällig ist. Rückgabe: Sekunden bis zum nächsten Blick."""
    wait = 60.0
    if db.sweep():
        wait = 10
    for wid, _ in db.worlds():
        wait = min(wait, _guarded(_look_after, 10.0, wid), _guarded(_tidy, 30.0, wid))
    for wid, _ in db.worlds(archived=True):
        if wid not in _shelved:
            wait = min(wait, _guarded(_tidy, 30.0, wid, False))
    return wait


def _look_after(wid: str) -> float:
    w, wait = db.world(wid), 60.0
    if wid not in _recovered:
        with w.write() as c:  # beim letzten Beenden mitten in einer Antwort? Dann noch einmal von vorn
            for r in c.execute("SELECT id FROM chat WHERE turn IS NOT NULL").fetchall():
                t = _turn(c, r["id"])
                if t["state"] == "läuft" and t["mark"] not in _running:
                    _set_turn(c, r["id"], t | {"state": "geplant", "due": clock.real(), "mark": uuidlib.uuid4().hex[:12]})
            c.execute("UPDATE impulse SET state = 'offen' WHERE state = 'eingereiht'")
        _recovered.add(wid)
    wait = min(wait, _guarded(photo.look_after, 30.0, w))
    if w.kind == "alltag" or w.kind == "test" and lab.awake(w):
        wait = min(wait, _guarded(_live, 30.0, w))
    if w.kind != "rollenspiel":
        wait = min(wait, _guarded(meet.look_after, 30.0, w, clock.real()))
    if w.kind != "test":  # Aus der Testwelt kommt keine Mitteilung
        wait = min(wait, _guarded(_announce, 10.0, w))
    with w.read() as c:
        now = clock.real()  # ging die Windows-Uhr einmal vor, zählt das für die Ruhe nicht
        chats = c.execute("SELECT c.id, c.archived, c.digested, (SELECT MAX(id) FROM message WHERE chat = c.id) AS last, (SELECT MAX(CASE WHEN at > ? THEN 0 ELSE visible END) FROM message WHERE chat = c.id) AS shown, "
                          "(SELECT MAX(deleted) FROM message WHERE chat = c.id AND id > c.digested) AS gone, c.turn FROM chat c WHERE c.archived = 0 OR c.archived = 2 AND json_extract(c.settings, '$.treffen.ende') IS NULL", (now + 60,)).fetchall()
    for r in chats:
        now = clock.real()
        t = json.loads(r["turn"]) if r["turn"] else None
        if t and t["state"] in ("geplant", "wartet"):
            wait = min(wait, _start_turn(w, r["id"], t, now))
        elif t and t["state"] == "läuft" and t["mark"] not in _running:
            if now - _lost.setdefault(t["mark"], now) > 8:  # Speichern schlug fehl (Laufwerk voll?): nicht ewig „schreibt …“
                _lost.pop(t["mark"], None)
                turn_failed(w, r["id"], t["rev"], "Die Antwort konnte nicht gespeichert werden.", mark=t["mark"])
            wait = min(wait, 9)
        elif not t and r["last"]:
            wait = min(wait, _start_digest(w, r, now))
    return wait


def _start_turn(w: db.World, chat: int, t: dict, now: float) -> float:
    due, typed = t["due"], _typing.get((w.id, chat))
    if t["state"] == "geplant" and t.get("first") and typed is not None:
        due = min(max(due, now + SETTLE_TYPING - (time.monotonic() - typed)), t["first"] + SETTLE_MAX)
    if due > now:
        return min(due - now, 60)
    if not packages.ready():
        return turn_failed(w, chat, t["rev"], "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).", mark=t["mark"]) or 60
    if t.get("leise") and not llm.LLM.alive() and (llm.fullscreen() or _images_lately()):
        _end(w, chat, t["rev"], None, t["mark"])
        return 0.05
    if t["state"] == "wartet" and not llm.LLM.alive():
        try:
            llm.plan(_model(w), llm.vram_room(), llm.ram_free())
        except llm.NoRoom:  # noch nicht: gar nicht erst einen Auftrag anlegen
            with w.write() as c:
                if (n := _turn(c, chat)) and n.get("mark") == t["mark"]:
                    _set_turn(c, chat, n | {"due": now + RETRY})
            return RETRY
    with w.write() as c:
        n = _turn(c, chat)
        if not n or n.get("mark") != t["mark"]:
            return 0.05
        kind, who = ("szene", scene.speaker(c, chat, n)) if scene.is_tale(w, c, chat) else ("zug", group.speaker(c, chat, n) if group.is_group(c, chat) else people.members(c, chat)[0])
        _set_turn(c, chat, n | {"state": "läuft", "wer": who})
    # Die Datenbank ist hier wieder frei: nie die Engine rufen, solange man schreibt
    with _lock:
        _running[t["mark"]] = jid = jobs.submit(kind, background=bool(t.get("leise")), welt=w.id, chat=chat, person=who, rev=t["rev"], versuch=t.get("try", 0), mark=t["mark"])
    with w.read() as c:
        n = _turn(c, chat)
    if n is None or n.get("mark") != t["mark"]:  # genau dazwischen kam eine neue Nachricht
        ENGINE.cancel(jid)
    changed(w.id, chat)
    return 60


# ------------------------------------------------------------------ sie schreibt von sich aus
def when() -> str:
    """„frei“: nur, wenn der PC nichts zu tun hat. „immer“: auch beim Spielen (dann mit vorher geschriebenen Nachrichten)."""
    d = config.load_config().get("chat")
    return "immer" if isinstance(d, dict) and d.get("when") == "immer" else "frei"


def _pc_free() -> bool:
    """Eine knappe Minute lang kein Vollbild, seit zehn Minuten kein Bild oder Video, die Karte wenig beschäftigt und genug Platz."""
    global _free_since
    ok = not (llm.fullscreen() and not notify.in_front()) and time.time() - ENGINE.worked > 600 and not ENGINE.waiting("mode")
    if ok and not llm.LLM.alive():
        g = nvml.info()
        ok = not g or (g["load"] or 0) <= 60
        try:
            llm.plan(turn.MODEL, llm.vram_room(), llm.ram_free())
        except llm.NoRoom:
            ok = False
    _free_since = (_free_since or time.monotonic()) if ok else None
    return ok and time.monotonic() - _free_since >= 45


def _live(w: db.World) -> float:
    """Das Leben der Welt weiterrechnen und fällige Anlässe anstoßen."""
    now, wait, ready = clock.real(), 60.0, []
    with w.write() as c:
        me = people.me(c)
        if me is None or clock.paused(c):
            return 60
        n, old = clock.now(c), db.meta(c, "tick") or now
        gap = max(0.0, now - max(old, _ticks.get(w.id, 0))) if w.kind != "test" else 0.0  # Ihre Uhr stand solange still
        _ticks[w.id] = now
        if now - old > 240 or db.meta(c, "tick") is None:
            db.set_meta(c, "tick", now)
        if gap > 300:  # der PC war aus oder im Standby
            _rest[w.id] = now + 60
        world.advance(c, n)
        for r in c.execute("SELECT id FROM chat WHERE archived = 0").fetchall():
            world.upkeep(c, r["id"], n, gap if gap > 300 else 0)
        for i in c.execute("SELECT * FROM impulse WHERE state = 'offen' AND w_from <= ? ORDER BY w_from", (n,)).fetchall():
            h = world.hold(c, i, n)
            if isinstance(h, str):
                c.execute("UPDATE impulse SET state = 'verfallen' WHERE id = ?", (i["id"],))
            elif h is None:
                ready.append(dict(i))
            else:
                wait = min(wait, max(2.0, h))
        nxt = c.execute("SELECT MIN(w_from) FROM impulse WHERE state = 'offen' AND w_from > ?", (n,)).fetchone()[0]
    if nxt:
        wait = min(wait, max(1.0, nxt - n))
    if packages.ready():
        for i in ready[:1]:
            wait = min(wait, _reach_out(w, i, now))
        if when() == "immer" and w.kind != "test" and not ready and nxt and nxt - n < 10 * 3600 and _pc_free():
            wait = min(wait, _write_ahead(w, n))
    return wait


def _reach_out(w: db.World, i: dict, now: float) -> float:
    typed, urgent = _typing.get((w.id, i["chat"])), i["reason"] == "sprung"
    if now < _full.get(w.id, 0):
        return max(1.0, _full[w.id] - now)
    if typed is not None and time.monotonic() - typed < 20:
        return 20
    if i["reason"] == "nachtrag" and not llm.LLM.alive():  # für einen Nachsatz wird kein Modell geladen
        with w.write() as c:
            c.execute("UPDATE impulse SET state = 'verfallen' WHERE id = ?", (i["id"],))
        return 1
    if not urgent:
        if now < _rest.get(w.id, 0):
            return max(1.0, _rest[w.id] - now)
        if not _pc_free():
            if when() == "frei":
                return 20
            if i["prepared"]:
                if turn.deliver(w, i["id"], json.loads(i["prepared"]), "offen"):
                    changed(w.id, i["chat"])
                return 1
            if not llm.LLM.alive() and _images_lately():
                return 60
    if not llm.LLM.alive():
        try:
            llm.plan(turn.MODEL, llm.vram_room(), llm.ram_free())
        except llm.NoRoom:
            return 60
    with w.write() as c:
        if not c.execute("UPDATE impulse SET state = 'eingereiht' WHERE id = ? AND state = 'offen'", (i["id"],)).rowcount:
            return 1
    jobs.submit("impuls", background=not urgent, welt=w.id, chat=i["chat"], person=i["person"], impuls=i["id"])
    return 60


def _write_ahead(w: db.World, n: float) -> float:
    """Für „auch beim Spielen“: die nächste Nachricht schon schreiben, solange Platz ist."""
    with w.read() as c:
        i = c.execute("SELECT i.* FROM impulse i JOIN chat ch ON ch.id = i.chat WHERE i.state = 'offen' AND i.reason IN ('frei', 'nachholen') AND i.w_from > ? AND i.w_from < ? AND ch.turn IS NULL "
                      "AND (i.prepared IS NULL OR (i.prepared != '' AND json_extract(i.prepared, '$.rev') != ch.rev)) "
                      # immer nur eine je Chat: Die zweite wüsste nichts von der ersten und erzählte dasselbe
                      "AND NOT EXISTS (SELECT 1 FROM impulse o WHERE o.chat = i.chat AND o.state = 'offen' AND o.prepared != '' AND json_extract(o.prepared, '$.rev') = ch.rev) ORDER BY i.w_from LIMIT 1", (n, n + 10 * 3600)).fetchone()
        last = c.execute("SELECT MAX(w_at) FROM message WHERE chat = ?", (i["chat"],)).fetchone()[0] if i else None
    if i is None or last and n - last < world.TALKING or ENGINE.waiting("impuls"):
        return 60
    jobs.submit("impuls", background=True, welt=w.id, chat=i["chat"], person=i["person"], impuls=i["id"], vorab=1)
    return 60


def _own_job(job: dict, cancelled):
    p = job["params"]
    if job["prio"] == LOW and not llm.LLM.alive() and _images_lately():
        _full[p["welt"]] = clock.real() + 60
        job["status"], job["message"] = "abgebrochen", "Erst die Bilder"
        return
    try:
        turn.own(job, cancelled)
    except llm.NoRoom:
        _full[p["welt"]] = clock.real() + 120
        job["status"], job["message"] = "abgebrochen", "Kein Platz"


def _own_over(job: dict):
    """Abgebrochen: später noch einmal. Fehler: diesmal eben nicht."""
    p = job["params"]
    if job["status"] == "fertig" or p.get("vorab"):
        return
    try:
        w = db.world(p["welt"])
    except KeyError:
        return
    with w.write() as c:
        c.execute("UPDATE impulse SET state = ? WHERE id = ? AND state = 'eingereiht'", ("offen" if job["status"] == "abgebrochen" else "verfallen", p["impuls"]))
    _wake.set()


jobs.HANDLERS["impuls"] = _own_job
jobs.FINISHED["impuls"] = _own_over


def _announce(w: db.World) -> float:
    """Neue Nachrichten melden: nur der Name, nie der Text. Eine Meldung, wenn alle Nachrichten eines Zuges da sind."""
    now, names = clock.real(), []
    with w.read() as c:
        rs = c.execute("SELECT m.chat, (SELECT kind FROM chat WHERE id = m.chat) AS kind, p.name, MAX(m.id) AS last, MAX(m.visible) AS shown, MAX(CASE WHEN m.deleted IS NULL AND m.id > (SELECT seen FROM chat_member WHERE chat = m.chat AND person = "
                       "(SELECT id FROM person WHERE kind = 'ich')) THEN 1 ELSE 0 END) AS unread FROM message m JOIN person p ON p.id = m.sender "
                       "WHERE m.pushed = 0 AND p.kind != 'ich' AND m.kind IN ('text', 'bild', 'video') GROUP BY m.chat, p.name").fetchall()
    wait = 60.0
    for r in rs:
        late = max(q["shown"] for q in rs if q["chat"] == r["chat"])  # in Gruppen eine Meldung für alle, die geschrieben haben
        if late > now - 3:
            wait = min(wait, max(0.3, late + 3 - now))
            continue
        with w.write() as c:
            c.execute("UPDATE message SET pushed = 1 WHERE chat = ? AND id <= ? AND pushed = 0", (r["chat"], r["last"]))
        if r["unread"] and now - r["shown"] < 600:
            names.append((r["chat"], r["name"], r["kind"] == "gruppe"))
    for chat in dict.fromkeys(q[0] for q in names):
        from . import phone
        threading.Thread(target=phone.announce, args=(w, chat, max(r["shown"] for r in rs if r["chat"] == chat)), daemon=True).start()
        threading.Thread(target=notify.chat, args=([q[1] for q in names if q[0] == chat], any(q[2] for q in names if q[0] == chat)), daemon=True).start()
    return wait


def set_options(k: str, initiative: str | None = None, pause: bool | None = None, emojis: str | None = None):
    """Wie oft sie von sich aus schreibt und wie oft mit Emojis; Kontakt pausieren oder wieder aufnehmen."""
    w, chat = find(k)
    with w.write() as c:
        if emojis is not None:
            if emojis not in emoji.LEVELS:
                raise ValueError("Unbekannte Einstellung")
            c.execute("UPDATE chat SET settings = json_set(settings, '$.emojis', ?) WHERE id = ?", (emojis, chat))
        if initiative is not None:
            if initiative not in world.LEVELS:
                raise ValueError("Unbekannte Einstellung")
            s = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0])
            c.execute("UPDATE chat SET settings = ? WHERE id = ?", (json.dumps(s | {"initiative": initiative}, ensure_ascii=False), chat))
            st = db.meta(c, "welt") or {}  # heute neu auslosen
            st.get("kontakt", {}).pop(str(chat), None)
            db.set_meta(c, "welt", st)
            c.execute("UPDATE impulse SET state = 'verfallen', w_to = 0 WHERE chat = ? AND state = 'offen'", (chat,))
        if pause is not None:
            c.execute("UPDATE chat SET contact = ? WHERE id = ?", ("pause" if pause else "offen", chat))
    changed(w.id, chat)


def set_when(value: str):
    if value not in ("frei", "immer"):
        raise ValueError("Unbekannte Einstellung")
    config.update(lambda cfg: cfg.update(chat={**(cfg.get("chat") or {}), "when": value}))
    _wake.set()


# ------------------------------------------------------------------ auswerten
def _start_digest(w: db.World, r, now: float) -> float:
    k, idle = (w.id, r["id"]), max(0, now - r["shown"])
    quiet = QUIET_TALE if w.kind == "rollenspiel" or r["archived"] == 2 and digest.needs_compress(w, r["id"]) else QUIET
    if idle < quiet:
        return quiet - idle
    if r["gone"] and now - r["gone"] < UNDO:  # Was noch zurückkommen kann, fehlte sonst für immer in der Auswertung
        return min(60, UNDO - now + r["gone"])
    d = _digests.get(k)
    if d and d["upto"] == r["last"] and (d["done"] or d["tries"] >= 3 or now - d["at"] < 900):
        return 60
    if (r["digested"] >= r["last"] or w.kind == "rollenspiel") and not digest.needs_compress(w, r["id"]):
        _digests[k] = {"upto": r["last"], "at": now, "tries": 0, "done": True}
        return 60
    if not packages.ready() or (not llm.LLM.alive() and (llm.fullscreen() or _images_lately())):
        return 60
    _digests[k] = {"upto": r["last"], "at": now, "tries": (d["tries"] if d and d["upto"] == r["last"] else 0) + 1, "done": False}
    jobs.submit("notiz", background=True, welt=w.id, chat=r["id"])
    return 60


def _digest_over(job: dict):
    d = _digests.get((job["params"]["welt"], job["params"]["chat"]))
    if d and job["status"] == "fertig":
        d["done"] = True


def _images_lately() -> bool:
    """Wer gerade Bilder macht, dem nimmt niemand zwischen zwei Bildern das Bild-Modell von der Karte."""
    with ENGINE._lock:  # der eigene Auftrag und andere des Chats zählen nicht
        busy = any(j["status"] in ("wartet", "läuft") and not j.get("cancel") and not is_chat(j) for j in ENGINE.jobs.values())
    return busy or time.time() - ENGINE.worked < 600


def _digest_job(job: dict, cancelled):
    if not llm.LLM.alive() and _images_lately():  # auch wenn er schon lief und für ein Bild Platz machen musste
        if d := _digests.get((job["params"]["welt"], job["params"]["chat"])):
            d["tries"] -= 1
        job["status"], job["message"] = "abgebrochen", "Erst die Bilder"
        return
    try:
        digest.run(job, cancelled)
    except llm.NoRoom:
        job["status"], job["message"] = "abgebrochen", "Kein Platz"  # später noch einmal


jobs.HANDLERS["notiz"] = _digest_job
jobs.FINISHED["notiz"] = _digest_over


def _tidy(wid: str, active: bool = True) -> float:
    """Gelöschtes nach der Frist wirklich entfernen (auch in abgelegten Welten) und einmal am Tag sichern."""
    w, now = db.world(wid), time.time()
    with w.read() as c:
        first, latest = c.execute("SELECT MIN(deleted), MAX(deleted) FROM message WHERE deleted IS NOT NULL").fetchone()
        some = c.execute("SELECT 1 FROM message LIMIT 1").fetchone()
        done, today = db.meta(c, "backup"), time.strftime("%Y-%m-%d")
        # Beim Löschen einer Gruppe, Geschichte oder Figur kam etwas dazwischen (Platte voll, Programm beendet)
        left = [r[0] for r in c.execute("SELECT id FROM chat WHERE archived = 1 AND (json_extract(settings, '$.eingriffe') IS NULL OR "
                                        "EXISTS (SELECT 1 FROM chat_member m JOIN person p ON p.id = m.person WHERE m.chat = chat.id AND p.archived = 1))")]
    if left:
        w.drop_chat(*left)
    if latest and latest > now + 60:  # damals ging die Windows-Uhr vor: Die Frist läuft ab jetzt
        with w.write() as c:
            c.execute("UPDATE message SET deleted = ? WHERE deleted > ?", (now, now))
    if first is not None and first < now - UNDO or w.get("purge"):  # 0 heißt: ohne Frist
        w.purge(now - UNDO)
        first = None
        for k in [k for k in _digests if k[0] == wid]:  # vielleicht ist jetzt eine Zusammenfassung neu zu schreiben
            _digests.pop(k)
        meet.sweep(w)
    if not active:
        if first is None:
            _shelved.add(wid)
    elif some and done != today and w.kind != "test":
        meet.sweep(w)  # falls beim letzten Löschen etwas dazwischenkam
        w.backup()
        w.set("backup", today)
        w.tidy_media()
    return max(1.0, first + UNDO - now) if first is not None else 60


# ------------------------------------------------------------------ lesen
def overview(tests: bool = False) -> dict:
    """Für die Chat-Liste und die Einrichtung. tests: auch die Testwelten (nur am PC, ihr Ungelesenes zählt nie mit)."""
    out = {"blocked": blocked or packages.blocked(), "ready": packages.ready(), "me": None, "chats": [], "worlds": [], "unread": 0}
    for wid, info in db.worlds():
        if info["kind"] == "test" and not tests:
            continue
        w, now = db.world(wid), clock.real()
        note = w.dir / "hinweis.txt"
        if "note" not in out and note.is_file():
            out |= {"note": note.read_text(encoding="utf-8"), "note_world": wid}
        with w.read() as c:
            me = people.me(c)
            if me is None:
                continue
            if w.kind == "alltag":
                out["me"] = {"name": me["name"], "pron": me["pron"]}
            out["worlds"].append({"id": wid, "kind": info["kind"], "clock": _clock(c), "options": clock.options(c)})
            for r in c.execute("SELECT * FROM chat WHERE archived = 0").fetchall():
                figs = [people.figure(c, i) for i in people.members(c, r["id"])]
                fig, names = figs[0], ", ".join(people.short(f["name"]) for f in figs)
                last = c.execute(f"SELECT text, kind, sender, visible FROM message WHERE chat = ? AND deleted IS NULL AND {SHOWN} AND kind IN ('text', 'bild', 'video') ORDER BY id DESC LIMIT 1",
                                 (r["id"], now, now)).fetchone()
                n = _unread(c, r["id"], me["id"], now)
                out["unread"] += n if w.kind != "test" else 0
                out["chats"].append({"key": key(wid, r["id"]), "world": wid, "kind": r["kind"], "mode": w.kind, "title": r["title"] or (fig["name"] if len(figs) == 1 else names),
                                     "about": people.fill(fig["card"]["kurz"], fig["tok"]) if len(figs) == 1 else names, "names": [f["name"] for f in figs], "picture": fig["picture"], "pictures": [f["picture"] for f in figs[:2]], "unread": n, "at": last["visible"] if last else r["created"], "typing": _is_typing(c, r["id"], now),
                                     "last": {"text": last["text"][:120] if last["kind"] == "text" else "📷 Foto", "me": last["sender"] == me["id"], "who": mind.names(c, r["id"]).get(last["sender"], "").split(" ")[0]} if last else None}
                                    | ({"lab": info.get("title") or "Testwelt"} if w.kind == "test" else {}))
    out["chats"].sort(key=lambda x: -x["at"])
    return out


def _unread(c, chat: int, me: int, now: float) -> int:
    return c.execute(f"SELECT COUNT(*) FROM message WHERE chat = ? AND sender != ? AND deleted IS NULL AND {SHOWN} AND kind IN ('text', 'bild', 'video') "
                     "AND id > (SELECT seen FROM chat_member WHERE chat = ? AND person = ?)", (chat, me, now, now, chat, me)).fetchone()[0]


def _is_typing(c, chat: int, now: float) -> bool:
    t = _turn(c, chat)
    return bool(t and t["state"] == "läuft" and not _behind(t) or c.execute(f"SELECT 1 FROM message WHERE chat = ? AND {HIDDEN}", (chat, now, now)).fetchone())


def _behind(t: dict) -> str | None:
    """Steht die Antwort hinter einem Bild, Video oder Training an? Dann der Satz dazu statt „schreibt …“."""
    with _lock:
        jid = _running.get(t.get("mark", ""))
    return jobs.ahead(jid)


def _clock(c) -> dict:
    n = clock.now(c)
    return {"now": n, "label": clock.long_label(n), "lead": clock.lead(c), "paused": clock.paused(c)}


def _message(r, me: int, replies: dict, wid: str = "") -> dict:
    x = json.loads(r["extra"])
    d = {"id": r["id"], "me": r["sender"] == me, "who": r["sender"], "kind": r["kind"], "text": r["text"], "at": r["w_at"]}
    if r["reply_to"]:
        q = replies.get(r["reply_to"])
        d["reply"] = {"id": r["reply_to"], "text": q["text"][:120], "me": q["sender"] == me, "who": q["sender"]} if q else {"id": 0, "text": "Gelöschte Nachricht", "me": False}
    if r["uuid"]:  # daran erkennt die Seite, was von „noch nicht gesendet“ doch angekommen ist
        d["uuid"] = r["uuid"]
    if x.get("schutz") == "minderjährig":
        d["blocked"] = True
    if x.get("geändert"):
        d["edited"] = True
    if marks := emoji.of(x):
        d["react"] = [{"mark": e, "me": i == me, "who": i} for i, e in marks.items()]
    if mt := x.get("treffen"):
        d["meet"] = {"how": mt["art"], "title": mt["kurz"], "when": clock.label(mt["zeit"]), "scene": key(wid, mt["szene"]) if mt.get("szene") else None}
    return d


def view(k: str, tag: str = "", before: int | None = None, around: int | None = None, since: int | None = None) -> dict:
    """Sichtbarer Verlauf. Kennt die Seite den Stand schon (tag), kommt nur zurück, was sich ständig ändert.
    since: alles ab dieser Nummer, mindestens die letzte Seite (dann stimmen auch schon geladene ältere Seiten wieder)."""
    w, chat = find(k)
    now = clock.real()
    with w.read() as c:
        me, there, mt = people.me(c), people.members(c, chat), meet.of(c, chat)
        who = there[0]
        t, last = _turn(c, chat), c.execute(f"SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ? AND {SHOWN}", (chat, now, now)).fetchone()[0]
        seen = c.execute("SELECT MIN(seen) FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchone()[0]  # in Gruppen: von allen gelesen
        hidden = c.execute(f"SELECT sender FROM message WHERE chat = ? AND {HIDDEN} ORDER BY id LIMIT 1", (chat, now, now)).fetchone()
        new = f"{_boot}-{_versions.get((w.id, chat), 0)}-{last}-{seen}"
        behind = _behind(t) if t and t["state"] == "läuft" else None
        out = {"tag": new, "typing": _is_typing(c, chat, now), "seen": seen, "clock": _clock(c), "unread": _unread(c, chat, me["id"], now), "options": _options(c, chat), **meet.state(c, w.id, chat, clock.now(c)), **photo.state(c, w, chat),
               "paused": c.execute("SELECT contact FROM chat WHERE id = ?", (chat,)).fetchone()[0] == "pause", "initiative": world.settings(c, chat)["initiative"], "when": when(),
               "undo": 0 if mt and mt.get("ende") else len(_back(c, chat)),
               "busy": {"who": t.get("wer"), "again": t.get("neu")} if t and t["state"] in ("geplant", "läuft") else None, "writer": hidden["sender"] if hidden else t.get("wer") if t and t["state"] == "läuft" else None,
               "loading": bool(t and t["state"] == "läuft" and not behind and getattr(llm.LLM, "loading", False)),
               "status": {"state": "wartet", "text": behind, "again": False} if behind else
               {"state": t["state"], "text": t.get("text", ""), "again": t.get("again", True)} if t and t["state"] in ("wartet", "fehler") else None}
        if tag == new and before is None and around is None:
            return out | {"same": True}
        cond, args = f"chat = ? AND deleted IS NULL AND {SHOWN}", [chat, now, now]
        if around is not None:
            mid = c.execute(f"SELECT id FROM message WHERE {cond} AND id <= ? ORDER BY id DESC LIMIT 1 OFFSET 20", (*args, around)).fetchone()
            rs = c.execute(f"SELECT * FROM message WHERE {cond} AND id >= ? ORDER BY id", (*args, mid[0] if mid else 0)).fetchall()
        else:
            rs = c.execute(f"SELECT * FROM message WHERE {cond} AND id < ? ORDER BY id DESC LIMIT ?", (*args, before or 1 << 60, PAGE)).fetchall()[::-1]
            if since is not None and before is None and rs and since < rs[0]["id"]:
                rs = c.execute(f"SELECT * FROM message WHERE {cond} AND id >= ? ORDER BY id", (*args, since)).fetchall()
        more = bool(rs) and c.execute(f"SELECT 1 FROM message WHERE {cond} AND id < ?", (*args, rs[0]["id"])).fetchone() is not None
        ids = {r["reply_to"] for r in rs if r["reply_to"]}
        replies = {r["id"]: r for r in c.execute(f"SELECT id, text, sender FROM message WHERE deleted IS NULL AND id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else {}
        fig, ch = people.figure(c, who), c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone()
        tale, pics = scene.is_tale(w, c, chat), photo.pictures(c, w, rs)
        if mt:
            out["meet"] = {"home": key(w.id, mt["chat"]), "when": clock.label(mt["zeit"]), "ended": bool(mt.get("ende"))}
        if w.kind == "test":
            out["lab"] = lab.info(w)
        out |= {"mode": "rollenspiel" if tale else "alltag", "group": ch["kind"] == "gruppe", "title": ch["title"]} | ({} if tale or ch["kind"] == "gruppe" else {"emojis": emoji.level(c, fig)})
        worry = next((r["id"] for r in reversed(rs) if r["sender"] == me["id"] and care.box(json.loads(r["extra"]))), 0)  # einmal, unter der letzten Nachricht, die danach klingt
        if tale or out["group"]:
            gone = [i for i in mind.names(c, chat) if i not in there and i != me["id"]]  # wer nicht mehr dabei ist, behält an seinen Nachrichten den Namen
            out["people"] = [{"id": f["id"], "name": f["name"], "about": people.fill(f["card"]["kurz"], f["tok"]), "picture": f["picture"], "gone": f["id"] in gone} for f in (people.figure(c, i) for i in there + gone)]
        if tale:
            s = json.loads(ch["settings"])
            out |= {"scene": s.get("szene", ""), "length": s.get("länge", "mittel"), "role": s.get("rolle", "")}
            v = c.execute("SELECT message, MAX(n) AS n FROM variant WHERE message = (SELECT MAX(id) FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text') GROUP BY message", (chat,)).fetchone()
            if v:
                now_at = json.loads(c.execute("SELECT extra FROM message WHERE id = ?", (v["message"],)).fetchone()[0]).get("fassung", 1)
                out["versions"] = {"id": v["message"], "n": now_at, "of": v["n"]}
        return out | {"messages": [_message(r, me["id"], replies, w.id) | pics.get(r["id"], {}) | ({"help": care.box(json.loads(r["extra"]), tale)} if r["id"] == worry else {}) for r in rs], "more": more, "me": me["name"],
                      "person": {"id": who, "name": fig["name"], "about": people.fill(fig["card"]["kurz"], fig["tok"]), "picture": fig["picture"],
                                 "start": "" if tale else people.fill(fig["card"].get("anfang", {}).get("kurz", ""), me["tok"])}}


def helped(k: str):
    """Hinweis auf Hilfe ausblenden. Bei der nächsten Nachricht, die nach Not klingt, ist er wieder da."""
    w, chat = find(k)
    with w.write() as c:
        c.execute("UPDATE message SET extra = json_set(extra, '$.not_weg', 1) WHERE chat = ? AND (json_extract(extra, '$.not') != '' OR json_extract(extra, '$.schutz') = 'minderjährig')", (chat,))
    changed(w.id, chat)


def seen(k: str, mid: int):
    w, chat = find(k)
    with w.write() as c:
        me = people.me(c)["id"]
        c.execute("UPDATE chat_member SET seen = MAX(seen, MIN(?, (SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ?))) WHERE chat = ? AND person = ?", (mid, chat, chat, me))
    _wake.set()


def search(k: str, q: str) -> list[dict]:
    w, chat = find(k)
    q = str(q or "").strip()[:100]
    if len(q) < 2:
        return []
    with w.read() as c:
        me = people.me(c)["id"]
        base = "SELECT m.id, m.text, m.sender, m.w_at FROM message m WHERE m.chat = ? AND m.deleted IS NULL AND (m.visible <= ? OR m.at > ?) AND m.kind = 'text' AND "
        if len(q) >= 3:
            sql, arg = base + "m.id IN (SELECT rowid FROM message_fts WHERE message_fts MATCH ?)", '"' + q.replace('"', '""') + '"'
        else:
            sql, arg = base + "m.text LIKE ? ESCAPE '\\'", "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        rs = c.execute(sql + " ORDER BY m.id DESC LIMIT 60", (chat, clock.real(), clock.real(), arg)).fetchall()
        who = mind.names(c, chat)
        return [{"id": r["id"], "text": r["text"], "me": r["sender"] == me, "who": who.get(r["sender"], ""), "when": clock.long_label(r["w_at"])} for r in rs]


# ------------------------------------------------------------------ löschen, vorspulen, von vorn
def remove(k: str, ids: list[int]) -> int:
    """Ausblenden. Zehn Minuten lang geht „Rückgängig“, danach ist es endgültig weg."""
    w, chat = find(k)
    with w.write() as c:
        _open(c, chat)
        now, at = clock.real(), time.time()
        n = sum(c.execute(f"UPDATE message SET deleted = ? WHERE id = ? AND chat = ? AND deleted IS NULL AND {SHOWN}", (at, int(i), chat, now, now)).rowcount for i in ids[:500])
        if n:  # eine laufende Antwort bezieht sich vielleicht darauf
            # Mit dem Eintrag „Treffen“ geht seine Szene, sonst wüssten alle noch zehn Minuten lang davon
            c.execute("UPDATE message SET deleted = ? WHERE deleted IS NULL AND chat IN (SELECT json_extract(extra, '$.treffen.szene') FROM message WHERE chat = ? AND deleted = ?)", (at, chat, at))
            db.settle(c)
            c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
            before = _turn(c, chat)
            if before:
                left = c.execute("SELECT sender FROM message WHERE chat = ? AND deleted IS NULL AND kind IN ('text', 'gelesen') ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
                if left and left["sender"] == people.me(c)["id"]:
                    _plan(c, chat, clock.real() + SETTLE)
                else:
                    _set_turn(c, chat, None)
    if n:
        _stop_job(before)
        changed(w.id, chat)
    return n


def cut(c, chat: int, mid: int) -> int:
    """Alles nach diesem Beitrag ausblenden. Am Vermerk erkennt „Rückgängig“, was zusammengehört und wo es weiterging."""
    return c.execute("UPDATE message SET deleted = ?, extra = json_set(extra, '$.verworfen', ?) WHERE chat = ? AND id > ? AND deleted IS NULL", (time.time(), mid, chat, mid)).rowcount


def _back(c, chat: int) -> list:
    """Was „Rückgängig“ als Nächstes zurückholt: das letzte Zurückspulen oder alles, was seitdem einzeln gelöscht wurde."""
    rs = c.execute("SELECT id, deleted, json_extract(extra, '$.verworfen') AS cut FROM message WHERE chat = ? AND deleted > ? ORDER BY deleted DESC, id", (chat, time.time() - UNDO)).fetchall()
    if rs and rs[0]["cut"] is not None:
        return [r for r in rs if (r["deleted"], r["cut"]) == (rs[0]["deleted"], rs[0]["cut"])]
    return rs[:next((i for i, r in enumerate(rs) if r["cut"] is not None), None)]


def _open(c, chat: int):
    if (meet.of(c, chat) or {}).get("ende"):  # Die Erinnerung daran ist schon geschrieben
        raise ValueError("Dieses Treffen ist vorbei.")


def undo(k: str) -> int:
    w, chat = find(k)
    with w.write() as c:
        _open(c, chat)
        rs, before = _back(c, chat), None
        ids = [r["id"] for r in rs]
        if ids:
            if rs[0]["cut"] is not None:  # Was nach dem Zurückspulen neu dazukam, weicht der alten Fassung. Noch einmal „Rückgängig“ tauscht zurück
                cut(c, chat, rs[0]["cut"])
            # Zu einem Eintrag „Treffen“ gehört, was von seiner Szene mit ihm verschwand
            c.executemany("UPDATE message SET deleted = NULL WHERE (chat, deleted) = (SELECT json_extract(extra, '$.treffen.szene'), deleted FROM message WHERE id = ?)", [(i,) for i in ids])
            c.executemany("UPDATE message SET deleted = NULL, extra = json_remove(extra, '$.verworfen') WHERE id = ?", [(i,) for i in ids])
            db.settle(c)
            c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
            before = _turn(c, chat)
            last = c.execute("SELECT id, sender FROM message WHERE chat = ? AND deleted IS NULL AND kind IN ('text', 'gelesen') ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
            if last and last["sender"] == people.me(c)["id"] and (before or last["id"] in ids):  # hat sie bewusst geschwiegen, steht dort „gelesen“
                _plan(c, chat, clock.real() + SETTLE)
            elif before:
                _set_turn(c, chat, None)
    if ids:
        _stop_job(before)
        changed(w.id, chat)
    return len(ids)


def _options(c, chat: int) -> list[dict]:
    """Ziele zum Vorspulen, auch die nächste Verabredung aus diesem Chat."""
    if db.meta(c, "kind") == "test":
        return lab.options(c, chat)
    out = clock.options(c)
    date = meet.upcoming(c, chat, clock.now(c)) if not clock.paused(c) else None
    return sorted([*out, date], key=lambda o: o["target"]) if date else out


def jump(k: str, option: str) -> str:
    """Zeit vorspulen: für die ganze Welt, die Marke steht in diesem Chat."""
    w, chat = find(k)
    with w.write() as c:
        o = next((o for o in _options(c, chat) if o["id"] == option), None) or lab.at(w, c, option)
        if o is None:
            raise ValueError("So weit lässt sich die Zeit gerade nicht vorspulen.")
        t, now = _turn(c, chat), clock.real()
        if t and (t["state"] in ("wartet", "fehler") or _behind(t)):
            raise ValueError("Eine Antwort steht noch aus. Lass sie zuerst kommen oder fallen.")
        if t or c.execute(f"SELECT 1 FROM message WHERE chat = ? AND {HIDDEN}", (chat, now, now)).fetchone():
            raise ValueError("Es kommt gerade noch eine Antwort. Gleich noch einmal versuchen.")
        clock.jump(c, o["target"])
        n = clock.now(c)
        db.insert(c, "message", chat=chat, kind="zeit", text=clock.long_label(n), w_at=n, at=clock.real(), visible=clock.real(), pushed=1)
        db.insert(c, "log", at=clock.real(), w_at=n, what="vorgespult", detail=o["label"])
        world.advance(c, n)
        world.after_jump(c, chat, random.Random())
    changed(w.id, chat)
    return o["text"]


def restart(wid: str, forever: bool = False) -> bool:
    """Von vorn beginnen: Die alte Welt wird abgelegt oder endgültig gelöscht. Einrichten legt danach eine neue an.
    False: Dateien sind gerade gesperrt und verschwinden, sobald es geht."""
    done = True
    w = db.world(wid)
    export._halt(w)  # auch Bilder, Prüfungen und Tagebuch
    if forever:
        twins = lab.copies(wid)
        done = all([db.delete(wid), *(restart(t, True) for t in twins)])
    else:
        try:
            w.purge(time.time())  # Gelöschtes kommt nicht mit in die Ablage
            meet.sweep(w)
        except Exception as e:  # noqa: BLE001 – dann holt es der Taktgeber nach
            print("[Chat] Aufräumen vor dem Ablegen:", type(e).__name__, e)
        db.archive(wid)
    export.forget(wid)
    _wake.set()
    return done


def dismiss_note(wid: str):
    f = db.world(wid).dir / "hinweis.txt"
    if f.is_file():
        os.replace(f, f.with_name("hinweis-gelesen.txt"))
