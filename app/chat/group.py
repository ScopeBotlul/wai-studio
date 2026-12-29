"""Gruppen im Alltag: dieselben Figuren wie in den Einzelchats, mit demselben Leben und Gedächtnis, nur lesen hier alle mit.

Wer antwortet, entscheiden Regeln (answers, speaker, follow). Geschrieben wird wie im Einzelchat (turn.compose), jede Figur mit ihrem
eigenen Blick auf denselben Verlauf (look). Was der Nutzer jemandem einzeln erzählt hat, bleibt dort: Heikles steht gar nicht erst im
Text, der Rest ist als privat markiert, und flaw() verwirft jeden Entwurf, der davon anfängt."""
from __future__ import annotations

import random
import re

from . import care, check, clock, db, emoji, mind, people, photo, scene, world

MOST = 5            # so viele Figuren höchstens
HISTORY = 3500      # Tokens Verlauf: Bei jedem Wechsel liest das Modell alles neu
WATCH = (1, 2, 4, 6)
MILD = ("beruf", "wohnort", "hobby", "vorliebe", "haustier", "besitz", "geburtstag", "freunde")  # steht als „privat“ im Text; alles andere fehlt dort ganz
_ALL = re.compile(r"\b(?:ihr|euch|eu(?:er|re\w*)|alle|jemand|irgendwer|wer|leute|zusammen|beide)\b", re.I)
_LOW = re.compile(r"^\W*(?:(?:ok\w*|oke\w*|(?:ha|hi|he){2,}\w*|lol|jo|jup|ja|nee?|nein|gut|cool|nice|danke|stimmt|eben|genau|gute nacht|nacht|bis (?:dann|morgen|später))\W*){0,2}$", re.I)


# ------------------------------------------------------------------ Hilfen
def is_group(c, chat: int) -> bool:
    return c.execute("SELECT kind FROM chat WHERE id = ?", (chat,)).fetchone()["kind"] == "gruppe"


def called(name: str, text: str) -> int | None:
    """An welcher Stelle steht der Vorname im Text?"""
    return people.spot(name, text)


def listing(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " und " + names[-1]


def _bond(c, who: int, other: dict) -> str:
    """„deine beste Freundin“, „kennst du über Mara“ – was die beiden miteinander zu tun haben"""
    if label := people.relation(c, who, other["id"])["label"]:
        return ("dein " if other["card"].get("geschlecht") == "m" else "deine ") + label
    r = c.execute("SELECT p.name FROM relation a JOIN relation b ON a.b = b.b JOIN person p ON p.id = a.b WHERE a.a = ? AND b.a = ? AND p.kind = 'figur' LIMIT 1", (who, other["id"])).fetchone()
    return f"kennst du über {r['name']}" if r else "kennst du nur aus dieser Gruppe"


# ------------------------------------------------------------------ was die Figur sieht
def _facts(c, fig: dict, me: dict, chat: int, first: int, since: int, asks: str) -> tuple[str, list[dict], list[dict], list[str]]:
    """(Text, was alle wissen, was nur sie weiß, wonach er gerade selbst fragt)"""
    here, fs = f"gruppe:{chat}", [f for f in mind.facts_about(c, fig["id"], me["id"]) if f["via"] != "vorlage"]
    shared, private = [f for f in fs if f["via"] == here], [f for f in fs if f["via"] != here]
    out, a, met = [], fig["card"].get("anfang"), mind._met(c, fig["id"])
    if a and met:
        out.append("WOHER DU {me} KENNST\n" + people.fill(a["text"], me["tok"] | {"Wann": "Am " + clock.date_label(met)}))
    if shared:
        out.append("WAS HIER ALLE ÜBER {me} WISSEN\n" + "\n".join("- " + mind._dated(f) for f in shared[-12:]))
    if dates := mind.meetings(c, fig["id"], chat, (chat, first)):
        out.append("SO WAREN EURE TREFFEN\n" + "\n".join("- " + t for t in dates))
    if mild := [f for f in private if f["slot"] in MILD][-8:]:
        out.append("WAS NUR DU ÜBER {me} WEISST (nicht aus der Gruppe; hier behältst du es für dich)\n" + "\n".join("- " + f["text"] for f in mild))
    old = c.execute(f"SELECT text FROM summary WHERE chat = ? AND {db.TOP} AND last < ? AND first > ? ORDER BY last", (chat, first, since)).fetchall()
    if old:
        out.append("WAS IN DER GRUPPE BISHER WAR\n" + "\n".join(r["text"] for r in old))
    names = check.topics(me["name"] + " " + fig["name"])
    own = [f["text"] for f in private if check.is_question(asks) and check.topics(f["text"]) & check.topics(asks) - names][:2]  # fragt er selbst danach, darf sie es sagen
    return "\n\n".join(out), shared, private, own


def look(c, chat: int, who: int, own: dict | None = None, at: float | None = None) -> dict:
    """Wie mind.look, nur für die Gruppe: Vor fremden Nachrichten steht der Name, und Privates bleibt draußen."""
    ch, me = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), people.me(c)
    figs = {i: people.figure(c, i) for i in people.members(c, chat)}
    fig, n = figs[who], at or clock.now(c)
    rel = people.relation(c, who, me["id"])
    fig["tok"], fig["emojis"] = fig["tok"] | {"seit": clock.since(rel["w_since"] or n, n)}, emoji.level(c, fig)
    since = c.execute("SELECT joined FROM chat_member WHERE chat = ? AND person = ?", (chat, who)).fetchone()[0]
    cut = max(since, c.execute(f"SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ? AND {db.SUMMARY}", (chat,)).fetchone()[0])
    ms = [m for m in mind._fit(mind.rows(c, chat, cut), HISTORY) if m["kind"] == "text" or mind.is_meeting(m) or photo.is_photo(m)]
    names = mind.names(c, chat)
    turns, used = mind.to_turns(ms, me, who, n, names)
    ms = [m for m in ms if m["kind"] == "text"]
    mine = [m for m in ms if m["sender"] == who]
    fresh = [(m, t) for m in ms if m["sender"] != who and m["id"] > (mine[-1]["id"] if mine else 0) and (t := mind.shown(m, me["name"]) if m["sender"] == me["id"] else m["text"])][-6:]
    asks, last = "\n".join(t for m, t in fresh if m["sender"] == me["id"]), "\n".join(t for _, t in fresh[-3:])
    facts_text, shared, private, answer = _facts(c, fig, me, chat, used[0] if used else cut + 1, since, asks)
    others = [f for i, f in figs.items() if i != who]
    a, card, tok = people.asset("alltag"), fig["card"], mind.own_tokens(fig, me) | {"gruppe": f" „{ch['title']}“" if ch["title"] else "", "leute": listing([me["name"], *(f["name"] for f in others)])}
    g = a["gruppe"]
    parts = [g["kopf"], "WER DU BIST\n" + people.sheet(card) + "\n\nDu und {me}: " + (card.get("stufen") or a["stufen"])[rel["stage"]],
             "WER NOCH DABEI IST\n" + "\n".join(f"- {f['name']}, {_bond(c, who, f)}: {people.fill(f['card']['kurz'], f['tok'])}" for f in others),
             "SO SCHREIBST DU\n" + "\n".join("- " + r for r in mind.rules(fig) + g["regeln"]), mind._examples(card, rel["stage"], a["beispielkopf"]), facts_text, g["format"]]
    system = people.fill("\n\n".join(p for p in parts if p), tok)

    # Lage: was sie gerade tut, wie es ihr geht. Warum, geht die anderen nichts an
    doing = world.doing(c, fig, me, n, chat)
    busy = doing.startswith("Genau jetzt")
    s = [doing if own or busy else "Nebenbei, und nur wichtig, wenn jemand danach fragt: " + doing]
    if rel.get("conflict"):
        s.append(people.fill("Zwischen dir und {me} war Streit, {er} hat sich aber bei dir entschuldigt. Hier vor allen sagst du nichts dazu und gehst wieder normal mit {ihm} um.", me["tok"]) if rel.get("sorry") else
                 f"Zwischen dir und {me['name']} ist noch Streit offen. Das klärst du nicht hier vor allen, aber man merkt es dir an.")
    if f := mind.feeling(c, who, n):
        s.append(f"Du bist gerade {f['text']}.")
    about = re.sub(rf"\b(?:{'|'.join(re.escape(x) for x in names.values())})s?\b", " ", last, flags=re.I)
    extra = [people.fill(t, me["tok"]) for t in mind.recall(c, fig, me, "fremd", about, shared, {f["id"] for f in shared[-12:]}, chat, used[0] if used else cut + 1, n)]
    life, lived = world.lines(c, fig, about, n)
    extra += life + [f"Das hat {me['name']} dir selbst erzählt: {t}" for t in answer]
    if mt := mind.meeting(c, chat, who, about, n):
        extra.append(mt)
    if own and own.get("event"):
        lived = [own["event"]]
    if serious := care.talk([m for m in ms if m["sender"] == me["id"] and m["w_at"] > n - mind.SERIOUS]):
        extra.insert(0, people.fill(serious, me["tok"]))
    said = "\n".join(m["text"] for m in ms if m["sender"] == me["id"] and mind.usable(m["extra"]))
    name = lambda m: names.get(m["sender"], "Jemand")  # noqa: E731
    to_her = [m for m, t in fresh[-3:] if called(fig["name"], t) is not None]
    cue = "" if own or not fresh else f"{name(to_her[-1])} hat dich angesprochen." if to_her else f"{name(fresh[-1][0])} hat gerade geschrieben." if fresh[-1][0]["sender"] != me["id"] else ""
    since_his = [m for m in ms if m["id"] > max((q["id"] for q in ms if q["sender"] == me["id"]), default=0)]
    knows = {f["slot"]: f["text"] for f in private + shared if f["slot"] in ("beruf", "alter", "wohnort") and (f in shared or f["slot"] in check.asked(asks))}  # Privates nur, wenn er selbst danach fragt
    return {"chat": chat, "who": who, "rev": ch["rev"], "me": me, "fig": fig, "stage": rel["stage"], "rel": rel, "turns": turns, "new": [t for _, t in fresh], "asks": asks, "last": last,
            "last_id": max((m["id"] for m in ms if m["sender"] == me["id"]), default=0), "system": system, "state": " ".join(s), "calm": doing, "doing": "" if busy else doing, "extra": extra, "knows": knows, "said": said,
            "now": n, "thread": None, "lived": lived, "own": people.fill(own["text"], me["tok"] | fig["tok"]) if own else None, "told": "\n".join([facts_text, *(f["text"] for f in shared + private), said]),
            "may_be_silent": bool(since_his) and not to_her and not own,  # Es hat schon jemand geantwortet: Dann muss sie nicht
            "fresh": [m["id"] for m in ms if m["sender"] == me["id"] and "schutz" not in m["extra"]],
            "check_ids": [m["id"] for m in ms if m["sender"] == me["id"] and m["extra"].get("schutz") == "prüfen"], "last_mine": mine[-1]["id"] if mine else 0, "care": care.open_ids(ms, me["id"]),
            "names": names, "cue": cue, "ernst": bool(serious), "group": {"names": [f["name"] for f in others], "title": ch["title"], "answered": bool(since_his), "all": listing([me["name"], *(f["name"] for f in figs.values())]),
                                                  "private": [f["text"] for f in private if f["text"] not in answer] + [f["text"] for f in mind.open_threads(c, who, me["id"]) if f["via"] != f"gruppe:{chat}"]
                                                             + mind.alone(c, who, chat, n)}}


def flaw(x: dict, msgs: list[str], context: str) -> str | None:
    """Was nur in Gruppen schiefgeht: für andere schreiben oder ausplaudern, was sie einzeln erfahren hat."""
    t = "\n".join(msgs)
    if re.search(rf"^\W*(?:{'|'.join(re.escape(n) for n in x['names'].values())})\s*:", t, re.I | re.M):
        return "schreibt für andere"
    known = check.topics(context) | {w[:7] for n in x["names"].values() for w in (n.lower(), people.genitive(n).lower())} | check._TOO_PLAIN | {w.lower()[:7] for w in (*clock.DAYS, *clock.MONTHS)}
    mine = check.topics(t)
    return "verrät Privates" if any((world._nouns(f) - known) & mine for f in x["group"]["private"]) else None


# ------------------------------------------------------------------ wer antwortet
def answers(c, chat: int, text: str, reply: int | None = None) -> dict | None:
    """Wie viele antworten auf diese Nachricht des Nutzers, und wer zuerst? None: Heute sagt dazu niemand etwas."""
    figs = [people.figure(c, i) for i in people.members(c, chat)]
    rev = c.execute("SELECT rev FROM chat WHERE id = ?", (chat,)).fetchone()[0]
    rng = random.Random(f"{db.meta(c, 'seed')}:{chat}:{rev}:antwort")
    spots = {f["id"]: called(f["name"], text) for f in figs}
    named = sorted((i for i, p in spots.items() if p is not None), key=spots.get)
    if reply and (r := c.execute("SELECT sender FROM message WHERE id = ?", (reply,)).fetchone()) and r["sender"] in [f["id"] for f in figs] and r["sender"] not in named:
        named.insert(0, r["sender"])
    if named:
        return {"rest": min(3, len(named) + (len(figs) > len(named) and rng.random() < 0.3)), "wen": named[:3]}
    if _LOW.match(text) and "?" not in text:
        return {"rest": 1} if rng.random() < 0.45 else None
    if _ALL.search(text):
        return {"rest": min(len(figs), 2 + (rng.random() < 0.4))}
    return {"rest": 1 if rng.random() < 0.4 else 2}


def still(t: dict | None, more: dict | None, again: list[int]) -> dict | None:
    """Wer noch antworten sollte, soll das weiterhin: Ein „haha“ hinterher nimmt die Frage davor nicht zurück.
    again: Deren Antwort war schon fertig, aber noch nicht zu sehen, sie überlegen neu."""
    if t and (t.get("zusehen") or t.get("leise")):
        return more
    left, more_ = t if t and t["state"] in ("geplant", "läuft", "wartet") else {}, more or {}
    if not left and not again:
        return more
    wen = list(dict.fromkeys([*again, *left.get("wen", []), *more_.get("wen", [])]))[:3]
    return {"rest": min(3, max(len(again) + left.get("rest", 0), more_.get("rest", 1), len(wen)))} | ({"wen": wen} if wen else {})


def speaker(c, chat: int, t: dict) -> int:
    """Angeklickt → mit Namen angesprochen → wer gern redet, länger still war und das Handy in der Hand hat."""
    there = people.members(c, chat)
    if t.get("wer") in there:
        return t["wer"]
    if wen := [i for i in t.get("wen", []) if i in there]:
        return wen[0]
    n = clock.now(c)
    return scene.speaker(c, chat, {"mark": t.get("mark")}, lambda f: -0.9 if world.away(c, f, n) else 0)


def follow(c, x: dict, msgs: list[str], t: dict) -> dict | None:
    """Kommt nach dieser Nachricht noch jemand dran? Höchstens so viele wie geplant, dazu, wer direkt gefragt wurde."""
    text, rest = " ".join(msgs), (t.get("rest") or 1) - 1
    there, keep = people.members(c, x["chat"]), {k: t[k] for k in ("zusehen", "leise", "kette") if k in t}
    wen = [i for i in t.get("wen", []) if i != x["who"]]
    if not msgs:  # Sie hat nichts zu sagen. Wen er sonst noch angesprochen hat, der antwortet trotzdem
        return {"rest": len(wen), "wen": wen} | keep if wen else None
    asked = [i for i in there if i != x["who"] and called(people.figure(c, i)["name"], text) is not None]
    if rest > 0 and not wen and "?" in text and called(x["me"]["name"], text) is not None and not t.get("zusehen"):
        return None  # Jetzt ist er gefragt
    if rest > 0:
        return {"rest": rest, "wen": wen or asked[:1]} | keep
    if asked and "?" in text and t.get("kette", 0) < 2:
        return keep | {"rest": 1, "wen": asked[:1], "kette": t.get("kette", 0) + 1}
    return None


def begin(c, chat: int, who: int, t: dict) -> dict | None:
    """Womit sie anfängt, wenn gerade niemand etwas geschrieben hat: vorgegebenes Thema oder etwas aus ihrem Leben."""
    if t.get("thema"):
        return {"key": "thema", "text": f"Dir geht gerade durch den Kopf: {t['thema']} Du fängst in der Gruppe davon an."}
    n, last = clock.now(c), c.execute("SELECT w_at FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text' ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
    if last and (n - last["w_at"] < world.TALKING or not t.get("zusehen")):
        return None
    me, fig = people.me(c), people.figure(c, who)
    return world.reason(c, chat, fig, me, people.relation(c, who, me["id"]) | {"conflict": None}, n, random.Random(f"{chat}:{t.get('mark')}"), jump=True)


def commit(c, x: dict, msgs: list[str]):
    """Nach dem Speichern: Alle haben mitgelesen, und vielleicht ist gleich die Nächste dran."""
    from . import chats
    t = chats._turn(c, x["chat"]) or {}
    c.execute("UPDATE chat_member SET seen = ? WHERE chat = ? AND person != ?", (x["last_id"], x["chat"], x["me"]["id"]))
    chats._set_turn(c, x["chat"], None)
    if nxt := follow(c, x, msgs, t):
        chats._plan(c, x["chat"], clock.real(), **nxt)


# ------------------------------------------------------------------ für die Seite
def _world() -> db.World:
    for wid, _ in db.worlds("alltag"):
        w = db.world(wid)
        with w.read() as c:
            if people.me(c):
                return w
    raise ValueError("Der Chat ist noch nicht eingerichtet.")


def _find(k: str) -> tuple[db.World, int]:
    from . import chats
    w, chat = chats.find(k)
    with w.read() as c:
        if w.kind == "rollenspiel" or not is_group(c, chat) or scene.is_tale(w, c, chat):
            raise ValueError("Das geht nur in einer Gruppe.")
    return w, chat


def choice() -> dict:
    """Wer schon mitschreibt und wer dazukommen könnte."""
    from . import chats
    w = _world()
    with w.read() as c:
        figs = [people.figure(c, r["id"]) for r in c.execute("SELECT id FROM person WHERE kind = 'figur' AND archived = 0 ORDER BY id").fetchall()]
        own = dict(c.execute("SELECT m.person, ch.id FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE ch.kind != 'gruppe' AND ch.archived = 0").fetchall())
        return {"figures": [{"id": f["id"], "name": f["name"], "about": people.fill(f["card"]["kurz"], f["tok"]), "picture": f["picture"], "own": bool(f["card"].get("eigene")), "key": chats.key(w.id, own[f["id"]]) if f["id"] in own else None} for f in figs],
                "friends": [{k: f[k] for k in ("id", "name", "about", "open", "why")} for f in people.friends(c)], "most": MOST}


def join(pid: int) -> str:
    """Jemand aus dem Umfeld bekommt einen eigenen Chat."""
    from . import chats
    w = _world()
    with w.write() as c:
        chat = people.join(c, pid)
        world.advance(c, clock.now(c))
    chats.changed(w.id, chat)
    return chats.key(w.id, chat)


def _come(c, pid: int) -> int:
    """Figur, die in die Gruppe soll. Wer noch nicht selbst mitschreibt, zieht dafür ein."""
    r = c.execute("SELECT kind FROM person WHERE id = ? AND archived = 0", (pid,)).fetchone()
    if r is None or r["kind"] == "ich":
        raise ValueError("Diese Figur gibt es nicht mehr.")
    if r["kind"] == "neben":
        people.join(c, pid)
    return pid


def _note(c, chat: int, text: str) -> int:
    now = clock.real()
    return db.insert(c, "message", chat=chat, kind="hinweis", text=text, w_at=clock.now(c), at=now, visible=now, pushed=1)


def create(ids: list[int], title: str = "") -> str:
    from . import chats
    ids, title = list(dict.fromkeys(ids)), chats.free_text(title, 40, "Der Name der Gruppe")
    if not 2 <= len(ids) <= MOST:
        raise ValueError(f"Für eine Gruppe braucht es zwei bis {MOST} Figuren.")
    w = _world()
    with w.write() as c:
        ids = [_come(c, i) for i in ids]
        chat = db.insert(c, "chat", kind="gruppe", title=title, created=int(clock.real()))
        for p in (people.me(c)["id"], *ids):
            db.insert(c, "chat_member", chat=chat, person=p)
        _note(c, chat, "Du hast die Gruppe erstellt.")
        world.advance(c, clock.now(c))
    chats.changed(w.id, chat)
    return chats.key(w.id, chat)


def change(k: str, title: str | None = None, add: int | None = None, remove: int | None = None):
    """Gruppe umbenennen, jemanden dazuholen oder herausnehmen. Wer dazukommt, sieht nur, was danach geschrieben wird."""
    from . import chats
    w, chat = _find(k)
    title = None if title is None else chats.free_text(title, 40, "Der Name der Gruppe")
    before = None
    with w.write() as c:
        there = people.members(c, chat)
        if title is not None:
            c.execute("UPDATE chat SET title = ? WHERE id = ?", (title, chat))
        if add is not None:
            if add in there:
                raise ValueError("Diese Figur ist schon dabei.")
            if len(there) >= MOST:
                raise ValueError(f"Mehr als {MOST} Figuren gehen nicht.")
            _come(c, add)
            db.insert(c, "chat_member", chat=chat, person=add, joined=_note(c, chat, f"{people.figure(c, add)['name']} ist jetzt dabei."))
        if remove is not None:
            if remove not in there:
                raise ValueError("Diese Figur ist nicht in der Gruppe.")
            if len(there) <= 2:
                raise ValueError("Zwei Figuren braucht eine Gruppe mindestens.")
            c.execute("DELETE FROM chat_member WHERE chat = ? AND person = ?", (chat, remove))
            c.execute("UPDATE impulse SET state = 'verfallen' WHERE chat = ? AND person = ? AND state IN ('offen', 'eingereiht')", (chat, remove))
            _note(c, chat, f"{people.figure(c, remove)['name']} ist nicht mehr dabei.")
            before = chats._turn(c, chat)
            if before:
                c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
                chats._set_turn(c, chat, None)
    chats._stop_job(before)
    chats.changed(w.id, chat)


def go_on(k: str, who: int | None = None, n: int = 1, topic: str = ""):
    """Zusehen: Die Figuren schreiben miteinander, n Nachrichten lang. who: diese Figur ist dran; topic: worum es gehen soll."""
    from . import chats
    w, chat = _find(k)
    topic = chats.free_text(topic, 200, "Das Thema")
    if n not in WATCH:
        raise ValueError("Unbekannte Anzahl")
    with w.write() as c:
        if clock.paused(c):
            raise ValueError("Die Welt ist angehalten. Lass sie zuerst weiterlaufen.")
        chats.quiet(c, chat)
        if who is not None and who not in people.members(c, chat):
            raise ValueError("Diese Figur ist nicht in der Gruppe.")
        clock.touch(c)
        c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (chat,))
        more = {"zusehen": 1} | ({"wer": who} if who else {}) | ({"thema": topic.rstrip(".") + "."} if topic else {})
        chats._plan(c, chat, clock.real(), rest=n, **more)
    chats.changed(w.id, chat)
