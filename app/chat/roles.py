"""Rollenspiel als Dienst: Figuren zur Auswahl, Geschichten beginnen, Beiträge neu schreiben lassen, ändern, zurückspulen.

Eine Geschichte ist ein Chat in der Welt „Rollenspiel“. Dieselbe Figur kann in mehreren Geschichten vorkommen und weiß in jeder
nur, was dort geschah. Antworten schreibt scene.py, den Ablauf (wer ist wann dran) steuert wie im Alltag chats.py."""
from __future__ import annotations

import json
import random
import sqlite3

from . import chats, clock, db, group, guard, meet, people, scene

MOST = 5          # so viele Figuren höchstens in einer Geschichte
LENGTHS = ("kurz", "mittel", "lang")
WATCH = (1, 2, 4, 6)
MAX_SCENE, MAX_ROLE = 1500, 600


# ------------------------------------------------------------------ Hilfen
def _world() -> db.World:
    for wid, _ in db.worlds("rollenspiel"):
        w = db.world(wid)
        with w.read() as c:
            if people.me(c):
                return w
    with db.main("alltag").read() as c:  # eingerichtet, bevor es das Rollenspiel gab
        me = people.me(c)
    if me is None:
        raise ValueError("Der Chat ist noch nicht eingerichtet.")
    return people.stage(me["name"], me["pron"])


def _find(k: str) -> tuple[db.World, int]:
    w, chat = chats.find(k)
    with w.read() as c:
        if not scene.is_tale(w, c, chat):
            raise ValueError("Das geht nur im Rollenspiel.")
        if (meet.of(c, chat) or {}).get("ende"):
            raise ValueError("Dieses Treffen ist vorbei.")
    return w, chat


_free_text, _quiet = chats.free_text, chats.quiet


def _last(c, chat: int):
    return c.execute("SELECT * FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text' ORDER BY id DESC LIMIT 1", (chat,)).fetchone()


# ------------------------------------------------------------------ Auswahl
def cast() -> dict:
    """Alle Figuren, die mitspielen können, und fertige Szenen für mehrere."""
    a, w, own, known = people.asset("rollen"), _world(), [], {}
    with w.read() as c:
        me = people.me(c)
        for r in c.execute("SELECT id FROM person WHERE kind = 'figur' AND archived = 0 ORDER BY id").fetchall():
            f = people.figure(c, r["id"])
            if str(f["card"].get("vorlage", "")).startswith("rollen/"):
                known[f["card"]["vorlage"][7:]] = f["picture"]
            else:
                own.append({"id": str(r["id"]), "name": f["name"], "about": f["card"]["kurz"], "genre": f["card"].get("genre", ""), "picture": f["picture"],
                            "scene": people.fill(f["card"].get("szene", ""), me["tok"]), "own": True})
    figs = own + [{"id": f["id"], "name": f["name"], "about": f["kurz"], "genre": f["genre"], "picture": known.get(f["id"]), "scene": people.fill(f["szene"], me["tok"]), "own": False} for f in a["figuren"]]
    return {"figures": figs, "rounds": [{"title": r["titel"], "figures": r["figuren"], "scene": people.fill(r["szene"], me["tok"])} for r in a["runden"]], "most": MOST, "me": me["name"],
            "model": scene.model()}


def _person(c, ref: str) -> int:
    """Nummer der Figur in der Welt. Eine Beispielfigur zieht beim ersten Mitspielen ein."""
    if ref.isdigit():
        r = c.execute("SELECT id FROM person WHERE id = ? AND kind = 'figur' AND archived = 0", (int(ref),)).fetchone()
        if r is None:
            raise ValueError("Diese Figur gibt es nicht mehr.")
        return r[0]
    f = next((f for f in people.asset("rollen")["figuren"] if f["id"] == ref), None)
    if f is None:
        raise ValueError("Diese Figur gibt es nicht.")
    for r in c.execute("SELECT id, card FROM person WHERE kind = 'figur'").fetchall():
        if json.loads(r["card"]).get("vorlage") == f"rollen/{ref}":
            return r["id"]
    rng, today = random.Random(f"{db.meta(c, 'seed')}:{ref}"), clock.local(clock.now(c)).date()
    return db.insert(c, "person", kind="figur", name=f["name"], born=people._born(rng, f["alter"], today), card={"vorlage": f"rollen/{ref}"}, origin={"vorlage": "rollen"}, created=int(clock.real()))


def start(figures: list, text: str = "", length: str = "mittel", role: str = "", title: str = "") -> str:
    """Neue Geschichte. Eine Figur in ihrer eigenen Szene beginnt mit ihrem geschriebenen Anfang, sonst schreibt das Modell den ersten Beitrag."""
    figures = list(dict.fromkeys(str(f) for f in figures or []))
    if not 1 <= len(figures) <= MOST:
        raise ValueError(f"Wähle eine bis {MOST} Figuren aus.")
    if length not in LENGTHS:
        raise ValueError("Unbekannte Länge")
    w, text = _world(), chats._clean(str(text or ""))
    role, title = _free_text(role, MAX_ROLE, "Deine Rolle"), _free_text(title, 60, "Der Titel")
    with w.write() as c:
        me, now, ids = people.me(c), clock.real(), [_person(c, f) for f in figures]
        figs = [people.figure(c, i) for i in ids]
        if me["name"].lower() in {n.lower() for f in figs for n in (f["name"], *f["name"].split())}:
            raise ValueError(f"Eine der Figuren heißt auch {me['name']}. Das bringt das Modell durcheinander.")
        own = people.fill(figs[0]["card"].get("szene", ""), me["tok"]) if len(figs) == 1 else ""
        # Ihre eigene Szene hat der Prüfer gelesen, bevor sie gespeichert wurde. Alles andere fragt hier niemand mehr nach
        text = own if text in ("", chats._clean(own)) else _free_text(text, MAX_SCENE, "Die Szene")
        if not text:
            raise ValueError("Beschreibe kurz, wo die Szene spielt und was gerade los ist.")
        chat = db.insert(c, "chat", kind="einzel" if len(ids) == 1 else "gruppe", title=title, settings={"szene": text, "länge": length, "rolle": role}, created=int(now))
        for i, p in enumerate([me["id"], *ids]):
            db.insert(c, "chat_member", chat=chat, person=p, joined=i)
        begin = figs[0]["card"].get("anfang") if text == own else None
        if begin:
            db.insert(c, "message", chat=chat, sender=ids[0], text=people.fill(begin, me["tok"]), w_at=clock.now(c), at=now, visible=now, pushed=1)
        else:
            chats._plan(c, chat, now, rest=1)
    chats.changed(w.id, chat)
    return chats.key(w.id, chat)


def story(k: str, text=None, length=None, role=None, title=None):
    """Szene, Länge der Antworten, eigene Rolle und Titel nachträglich ändern."""
    w, chat = _find(k)
    new = {}
    with w.read() as c:
        old = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0]).get("szene", "")
    if text is not None and chats._clean(str(text or "")) != chats._clean(old):  # die Seite schickt sie immer mit, auch unverändert
        new["szene"] = _free_text(text, MAX_SCENE, "Die Szene")
        if not new["szene"]:
            raise ValueError("Die Szene darf nicht leer sein.")
    if role is not None:
        new["rolle"] = _free_text(role, MAX_ROLE, "Deine Rolle")
    if length is not None:
        if length not in LENGTHS:
            raise ValueError("Unbekannte Länge")
        new["länge"] = length
    title = None if title is None else _free_text(title, 60, "Der Titel")
    with w.write() as c:
        if meet.of(c, chat) and new.keys() - {"länge"}:
            raise ValueError("Bei einem Treffen lässt sich nur die Länge der Antworten ändern.")
        s = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0]) | new
        c.execute("UPDATE chat SET settings = ?, title = COALESCE(?, title) WHERE id = ?", (json.dumps(s, ensure_ascii=False), title, chat))
    chats.changed(w.id, chat)


def drop(k: str) -> bool:
    """Einen Chat endgültig löschen: Einzelchat, Gruppe oder Geschichte. False: Der Rest (Sicherungen) verschwindet, sobald es geht."""
    w, chat = chats.find(k)
    with w.write() as c:
        if c.execute("SELECT archived FROM chat WHERE id = ?", (chat,)).fetchone()[0]:
            raise ValueError("Dieser Chat lässt sich nicht einzeln löschen.")
        if w.kind != "rollenspiel" and not group.is_group(c, chat):
            _strangers(c, chat)
        met = [r[0] for r in c.execute("SELECT id FROM chat WHERE archived = 2 AND json_extract(settings, '$.treffen.chat') = ?", (chat,))]  # gespielte Treffen gehen mit
        ts = [chats._turn(c, i) for i in (chat, *met)]
        c.executemany("UPDATE chat SET turn = NULL, rev = rev + 1 WHERE id = ?", [(i,) for i in (chat, *met)])
        c.executemany("UPDATE chat SET archived = 1 WHERE id = ?", [(i,) for i in (chat, *met)])
    for t in ts:
        chats._stop_job(t)
    try:
        w.drop_chat(chat, *met)
        return True
    except (RuntimeError, OSError, sqlite3.Error) as e:  # steht in der Welt vermerkt, der Taktgeber macht weiter
        print("[Chat] Geschichte löschen:", e)
        return False


def _strangers(c, chat: int):
    """Vor dem Löschen eines Einzelchats: Was sie darin erfahren hat, geht mit den Nachrichten. Wie nah ihr euch seid, steht aber für
    sich und fängt ebenfalls von vorn an, außer ihr kennt euch noch aus einer Gruppe."""
    from . import maker
    me = people.me(c)["id"]
    for pid in people.members(c, chat):
        if c.execute("SELECT 1 FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'gruppe' AND "
                     "(ch.archived = 0 OR ch.archived = 2 AND json_extract(ch.settings, '$.treffen.ende') IS NULL)", (pid,)).fetchone():
            continue
        stage = people.figure(c, pid)["card"].get("stufe")  # eigene Figuren kennen dich vielleicht von Anfang an
        stage = stage if stage in maker.STAGES else "fremd"
        c.execute("DELETE FROM relation_log WHERE a = ? AND b = ?", (pid, me))
        c.execute("UPDATE relation SET stage = ?, trust = ?, romance = 0, conflict = NULL, w_changed = ? WHERE a = ? AND b = ?", (stage, maker.STAGES[stage][1], clock.now(c), pid, me))


# ------------------------------------------------------------------ in der Geschichte
def go_on(k: str, who: int | None = None, n: int = 1):
    """Weiterschreiben, ohne selbst etwas zu sagen. who: diese Figur; n: so viele Beiträge hintereinander (Zuschauen)."""
    w, chat = _find(k)
    if n not in WATCH:
        raise ValueError("Unbekannte Anzahl")
    with w.write() as c:
        _quiet(c, chat)
        if who is not None and who not in people.members(c, chat):
            raise ValueError("Diese Figur spielt hier nicht mit.")
        c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
        chats._plan(c, chat, clock.real(), rest=n, **({"wer": who} if who else {}))
    chats.changed(w.id, chat)


def again(k: str):
    """Den letzten Beitrag einer Figur neu schreiben lassen. Die alte Fassung bleibt zum Zurückblättern."""
    w, chat = _find(k)
    with w.write() as c:
        _quiet(c, chat)
        m = _last(c, chat)
        if m is None or m["sender"] == people.me(c)["id"]:
            raise ValueError("Neu schreiben lässt sich nur der letzte Beitrag einer Figur.")
        c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
        chats._plan(c, chat, clock.real(), neu=m["id"], wer=m["sender"])
    chats.changed(w.id, chat)


def version(k: str, mid: int, n: int):
    """Zwischen den Fassungen des letzten Beitrags blättern."""
    w, chat = _find(k)
    with w.write() as c:
        _quiet(c, chat)
        m = _last(c, chat)
        v = c.execute("SELECT text FROM variant WHERE message = ? AND n = ?", (mid, n)).fetchone()
        if m is None or m["id"] != mid or v is None:
            raise ValueError("Blättern geht nur beim letzten Beitrag.")
        scene.show(c, m, n, v["text"])
        _touched(w, c, chat, mid)
    chats.changed(w.id, chat)


def edit(k: str, mid: int, text: str):
    """Einen Beitrag ändern, den eigenen oder den einer Figur. Geänderter Text wird geprüft wie eine Nachricht des Nutzers."""
    w, chat = _find(k)
    text = chats._clean(str(text or ""))
    if not text:
        raise ValueError("Der Beitrag ist leer. Zum Entfernen gibt es „Löschen“.")
    if len(text) > 2 * chats.MAX_TEXT:
        raise ValueError(f"Der Beitrag ist zu lang (höchstens {2 * chats.MAX_TEXT} Zeichen).")
    v = guard.scan(text)
    if v.level == "nein":
        raise ValueError("Das geht hier nicht: Alle Figuren sind erwachsen, und dabei bleibt es." if v.kind == "minderjährig" else "Das geht hier nicht: keine sexuellen Inhalte.")
    with w.write() as c:
        _quiet(c, chat)
        m = c.execute("SELECT * FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind = 'text'", (mid, chat)).fetchone()
        if m is None:
            raise ValueError("Diesen Beitrag gibt es nicht mehr.")
        extra = {k_: v_ for k_, v_ in json.loads(m["extra"]).items() if k_ != "schutz"}
        c.execute("UPDATE message SET text = ? WHERE id = ?", (text, mid))
        c.execute("UPDATE variant SET text = ? WHERE message = ? AND n = ?", (text, mid, extra.get("fassung", 1)))
        if v.level == "prüfen":
            extra["schutz"] = "prüfen"
        _touched(w, c, chat, mid, extra)
    chats.changed(w.id, chat)


def _touched(w: db.World, c, chat: int, mid: int, extra: dict | None = None):
    """Dieser Text kam nicht (mehr) direkt aus einem geprüften Entwurf: vor dem nächsten Beitrag prüfen, Zusammenfassungen darüber neu schreiben, Gemerktes vergessen."""
    if extra is None:
        extra = json.loads(c.execute("SELECT extra FROM message WHERE id = ?", (mid,)).fetchone()[0])
    c.execute("UPDATE message SET extra = ? WHERE id = ?", (json.dumps(extra | {"geändert": True}, ensure_ascii=False), mid))
    c.execute("UPDATE summary SET stale = 1, text = '' WHERE chat = ? AND ? BETWEEN first AND last", (chat, mid))
    scene.relearn(w, c, chat, mid)
    c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))


def rewind(k: str, mid: int) -> int:
    """Alles nach diesem Beitrag verwerfen (zehn Minuten lang geht „Rückgängig“). War es ein eigener, antwortet die Runde neu."""
    w, chat = _find(k)
    with w.write() as c:
        m = c.execute("SELECT * FROM message WHERE id = ? AND chat = ? AND deleted IS NULL AND kind = 'text'", (mid, chat)).fetchone()
        if m is None:
            raise ValueError("Diesen Beitrag gibt es nicht mehr.")
        before = chats._turn(c, chat)
        n = chats.cut(c, chat, mid)
        db.settle(c)
        c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
        if m["sender"] == people.me(c)["id"]:
            chats._plan(c, chat, clock.real(), rest=rounds(c, chat))
        else:
            chats._set_turn(c, chat, None)
    chats._stop_job(before)
    chats.changed(w.id, chat)
    return n


def rounds(c, chat: int) -> int:
    """So viele Figuren antworten auf eine Nachricht des Nutzers."""
    return min(scene.ROUND, len(people.members(c, chat)))
