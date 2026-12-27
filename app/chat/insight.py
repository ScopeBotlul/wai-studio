"""Einblick in eine Alltagsfigur: was sie heute tut und vorhat, was sie weiß und woher, und was sie verheimlicht. Nur am PC.

Lesen ändert in der Welt nichts, auch das Aufdecken eines Geheimnisses nicht. Geheimnisse und Merkmale schickt view() nur als
Kennung, den Inhalt gibt erst card() heraus. Der Tagebucheintrag steht nur hier im Speicher (_work) und wird nie zu ihrem Wissen.

Eingreifen (change) läuft über dieselben Wege wie das Merken aus dem Chat: Zu jedem Eingriff gehört eine leere Nachricht in einem
versteckten Chat (archived = 1, settings.eingriffe), und db.replace/derived hängen daran. Wird sie zurückgenommen, gilt mit
db.settle wieder das Alte. Im Protokoll (log) stehen nur Nummern, nie Text: Sonst überlebte dort, was im Chat gelöscht wurde."""
from __future__ import annotations

import json
import random
import re
import secrets
import time
from datetime import timedelta

from ..engine import ENGINE
from . import chats, check, clock, db, digest, group, guard, jobs, llm, maker, meet, mind, packages, people, turn, world

HOUR, DAY = 3600, 86400
MAX_FACT = 200         # so lang darf ein berichtigter Satz sein
KNOWN = ("fakt", "glaube", "faden")
TOPICS = {"beruf": "Beruf", "alter": "Alter", "geburtstag": "Geburtstag", "wohnort": "Wohnort", "familie": "Familie", "freunde": "Freunde", "haustier": "Haustier", "hobby": "Hobby", "vorliebe": "Mag",
          "abneigung": "Mag nicht", "gesundheit": "Gesundheit", "besitz": "Besitz", "vorhaben": "Vorhaben", "erlebnis": "Erlebt"}
DID = {"berichtigen": "Berichtigt", "vergessen": "Vergessen lassen", "stimmung": "Stimmung beendet", "absagen": "Verabredung abgesagt", "streit": "Streit beigelegt"}
# Merkmal → (Name, Satz für niedrig, mittel, hoch). Bei den Merkmalen aus dem Formular (maker.TRAITS) passt es zu den Grenzen in alltag.json
TRAITS = {
    "analyse": ("Durchblick", "Entscheidet aus dem Bauch heraus.", "Denkt nach, wenn es wichtig ist.", "Rechnet alles nach und merkt, wenn etwas nicht zusammenpasst."),
    "strategie": ("Bluffen", "Sagt, was Sache ist.", "Flunkert höchstens im Spaß.", "Blufft eiskalt und verrät nichts."),
    "introvertiert": ("Rückzug", "Braucht Leute um sich.", "Mag Gesellschaft, aber nicht jeden Tag.", "Ist am liebsten allein oder zu zweit."),
    "beherrschung": ("Beherrschung", "Platzt sofort mit allem heraus.", "Hat sich meistens im Griff.", "Lässt sich fast nie anmerken, was los ist."),
    "humor": ("Humor", "Nimmt Witze, wie sie kommen.", "Macht gern Spaß mit.", "Legt bei jedem Witz einen drauf, gern auch schwarz."),
    "sarkasmus": ("Spott", "Meint, was dasteht.", "Stichelt ab und zu.", "Meint oft das Gegenteil von dem, was dasteht."),
    "schlagfertig": ("Schlagfertigkeit", "Die beste Antwort kommt erst am nächsten Tag.", "Kann kontern, wenn es darauf ankommt.", "Hat auf alles sofort eine Antwort."),
    "misstrauen": ("Misstrauen", "Glaubt erst einmal alles.", "Fragt nach, wenn etwas komisch klingt.", "Glaubt nichts, nur weil es jemand sagt."),
    "unabhängig": ("Unabhängigkeit", "Lässt sich gern helfen.", "Fragt um Hilfe, wenn es sein muss.", "Will alles allein schaffen."),
    "stolz": ("Stolz", "Sagt ruhig, wenn etwas verletzt.", "Schluckt manches herunter.", "Wird kühl, wenn etwas verletzt, und bleibt erst mal sauer."),
    "nachtragend": ("Nachtragend", "Hat morgen vergessen, worum es ging.", "Braucht ein paar Tage.", "Merkt sich lange, wer was gesagt hat."),
    "eifersucht": ("Eifersucht", "Gönnt dir andere Leute.", "Fragt schon mal nach, mit wem du unterwegs bist.", "Wird spitz, wenn es um andere geht, und streitet es ab."),
    "romantik": ("Romantik", "Kann mit Kerzen und Rosen nichts anfangen.", "Freut sich über kleine Gesten.", "Ist heimlich sehr romantisch."),
    "nähe": ("Nähe", "Hält lieber Abstand.", "Lässt Nähe langsam zu.", "Wünscht sich mehr Nähe, als es scheint."),
    "konflikt": ("Streitlust", "Geht Streit aus dem Weg.", "Streitet, wenn es sein muss.", "Trägt Streit sofort und offen aus."),
    "durchsetzung": ("Durchsetzung", "Tut Gefallen auch einfach so.", "Sagt auch mal Nein.", "Verhandelt um jeden Gefallen."),
    "fehler": ("Mist bauen", "Macht selten etwas falsch.", "Baut ab und zu Mist und macht es wieder gut.", "Baut öfter Mist und macht ihn mit Aufschlag wieder gut."),
    "offenheit": ("Offenheit", "Gibt fast nichts von sich preis.", "Erzählt von sich, wenn du fragst.", "Erzählt von selbst, was los ist."),
    "initiative": ("Erster Schritt", "Meldet sich selten zuerst und wartet lieber auf dich.", "Schreibt mal zuerst, mal nicht.", "Schreibt gern zuerst."),
}
_ASLEEP = re.compile(r"geweckt|aufgewacht")  # So steht es im Tagesablauf für den Fall, dass gerade jemand schreibt
_work: dict[str, dict] = {}


# ------------------------------------------------------------------ wen wir uns ansehen
def _find(w: db.World, c, chat: int, pid: int | None) -> dict:
    ch = c.execute("SELECT kind, archived FROM chat WHERE id = ?", (chat,)).fetchone()
    if w.kind == "rollenspiel" or ch["archived"]:
        raise ValueError("Einblick gibt es nur bei Figuren aus dem Alltag.")
    there = people.members(c, chat)
    if pid is not None and pid not in there:
        raise ValueError("Diese Figur ist nicht mehr in diesem Chat.")
    fig, me, n = people.figure(c, pid or there[0]), people.me(c), clock.now(c)
    home = next((r[0] for r in maker._single(c, fig["id"])), chat)
    return {"w": w, "fig": fig, "me": me, "n": n, "chat": chat, "home": home, "there": there, "name": _short(fig["name"]), "rel": people.relation(c, fig["id"], me["id"]), "tok": me["tok"] | fig["tok"]}


def _short(name: str) -> str:
    return name.split()[0]


def _say(x: dict, text: str) -> str:
    return people.fill(text, x["tok"])


def _day_label(t: float, n: float) -> str:
    """„heute, 13:05“, „gestern, 9:10“, sonst mit Datum"""
    d = (clock.local(n).date() - clock.local(t).date()).days
    return f"{ {0: 'heute', 1: 'gestern', -1: 'morgen'}[d]}, {clock.local(t):%H:%M}" if abs(d) < 2 else clock.long_label(t)


# ------------------------------------------------------------------ Herkunft
def _where(r) -> str:
    return "beim Treffen" if r["archived"] == 2 else (f"in der Gruppe „{r['title']}“" if r["title"] else "in der Gruppe") if r["kind"] == "gruppe" else "im Chat"


_SOURCE = ("SELECT m.id, m.chat, m.sender, m.kind AS art, m.text, m.extra, m.w_at, ch.kind, ch.title, ch.archived, p.name FROM source s JOIN message m ON m.id = s.message JOIN chat ch ON ch.id = m.chat "
           "LEFT JOIN person p ON p.id = m.sender WHERE s.tbl = ? AND s.row = ? AND m.deleted IS NULL AND json_extract(ch.settings, '$.eingriffe') IS NULL ORDER BY m.id LIMIT 3")


def _origin(c, x: dict, table: str, row: int, quote: str = "") -> list[dict]:
    """Die Nachrichten, aus denen ein Eintrag entstand. quote: die Stelle, auf die es ankam (sonst der Anfang der Nachricht)."""
    out, rs = [], c.execute(_SOURCE, (table, row)).fetchall()
    for r in rs:
        text = r["text"] if r["art"] == "text" and mind.usable(json.loads(r["extra"])) else ""
        text = quote if quote and len(rs) == 1 else text if len(text) <= 160 else text[:160].rstrip() + " …"
        out.append({"id": r["id"], "key": "" if r["archived"] else chats.key(x["w"].id, r["chat"]), "who": "Du" if r["sender"] == x["me"]["id"] else _short(r["name"] or "–"), "text": text, "when": _day_label(r["w_at"], x["n"]), "where": _where(r)})
    return out


def _fixed(c, table: str, row: int) -> bool:
    """Stammt dieser Eintrag aus einem Eingriff?"""
    return c.execute("SELECT 1 FROM source s JOIN message m ON m.id = s.message JOIN chat ch ON ch.id = m.chat WHERE s.tbl = ? AND s.row = ? AND json_extract(ch.settings, '$.eingriffe') = 1", (table, row)).fetchone() is not None


def _fact(c, x: dict, i: int, seen: set[int] | None = None) -> dict:
    """Ein Eintrag aus „knowledge“ mit Herkunft und allem, was er abgelöst hat."""
    seen = (seen or set()) | {i}
    r = c.execute("SELECT * FROM knowledge WHERE id = ?", (i,)).fetchone()
    old = c.execute(f"SELECT id FROM knowledge WHERE id IN (SELECT row FROM replaced WHERE tbl = 'knowledge' AND by = ? AND undone = 0) AND {db.live('knowledge')} ORDER BY id DESC", (i,)).fetchall()
    fixed = _fixed(c, "knowledge", i)
    hidden = _hidden(c, r["owner"])
    return {"id": i, "topic": TOPICS.get(r["slot"], ""), "text": _say(x, r["text"]), "guess": r["kind"] == "glaube", "fixed": fixed, "start": r["via"] == "vorlage", "when": _day_label(r["w_at"], x["n"]), "origin": [] if fixed else _origin(c, x, "knowledge", i, r["quote"]),
            "before": [f for o in old if o["id"] not in seen | hidden for f in [_fact(c, x, o["id"], seen)]]}


def _hidden(c, pid: int) -> set[int]:
    """Was nur auf einer zugedeckten Karte stehen darf"""
    return {r[0] for r in c.execute("SELECT id FROM knowledge WHERE owner = ? AND (hidden = 1 OR kind = 'geheimnis')", (pid,))}


# ------------------------------------------------------------------ Heute
def _routine(c, x: dict, d) -> list[tuple]:
    """Ihr gewöhnlicher Tag aus dem Tagesablauf (people.doing nimmt für dieselbe Zeit immer dasselbe)."""
    card, n, out = x["fig"]["card"], x["n"], []
    days = people.asset("leben_allgemein")["tage"]
    for kind, lo, hi, choice in sorted(card.get("tag") or days.get(card.get("rhythmus")) or days["tags"], key=lambda s: s[1]):
        if kind != "immer" and (kind == "frei") != world._free(d):
            continue
        s, e = world._at(d, lo), world._at(d, hi)
        text = "Du schläfst." if all(_ASLEEP.search(t) for t in choice) else people.doing(card, f"{x['fig']['id']}", n if s <= n < e else s + 60)
        if out and out[-1][2] == text:
            out[-1] = (out[-1][0], e, text)
        else:
            out.append((s, e, text))
    return out


def _plan(c, x: dict) -> list[dict]:
    """Der heutige Tag. Was erst noch passiert, verrät er nicht: Kleine Vorfälle stehen erst da, wenn sie vorbei sind."""
    n, d = x["n"], clock.local(x["n"]).date()
    t0, t1, rows = clock.stamp(d), clock.stamp(d + timedelta(1)), []
    for r in c.execute(f"SELECT * FROM plan WHERE person = ? AND kind IN ('alltag', 'treffen') AND w_start >= ? AND w_start < ? AND status != 'vorgeschlagen' AND {db.live('plan')} ORDER BY w_start", (x["fig"]["id"], t0, t1)).fetchall():
        over, off = r["w_end"] <= n, r["status"] == "abgelehnt"
        if r["kind"] == "treffen":
            if not off:
                rows.append((r["w_start"], r["w_end"], r["short"] or r["title"], "", "treffen", False))
        elif r["title"]:
            rows.append((r["w_start"], r["w_end"], _say(x, r["title"]), _say(x, r["after"]) if over and not off else "", "termin", off))
        elif over and r["after"] and not off:
            rows.append((r["w_start"], None, _say(x, r["after"]), "", "erlebnis", False))
    busy = any(s <= n < (e or s) and not off for s, e, *_, off in rows)
    rows += [(s, e, t, "", "alltag", False) for s, e, t in _routine(c, x, d)]
    return [{"from": f"{clock.local(s):%H:%M}", "to": f"{clock.local(round(e / 300) * 300):%H:%M}" if e and kind != "treffen" else "", "text": t, "after": after, "kind": kind,
             "state": "aus" if off else "vorbei" if (e or s) <= n else "jetzt" if s <= n and not (busy and kind == "alltag") else "kommt"} for s, e, t, after, kind, off in sorted(rows, key=lambda r: (r[0], r[4] != "alltag"))]


def _now(c, x: dict) -> dict:
    fig, n = x["fig"], x["n"]
    text = _say(x, world.doing(c, fig, x["me"], n))
    r = c.execute(f"SELECT place FROM plan WHERE person = ? AND status = 'angenommen' AND place != '' AND w_start <= ? AND w_end > ? AND {db.live('plan')} ORDER BY w_start DESC LIMIT 1", (fig["id"], n, n)).fetchone()
    town = fig["card"].get("wohnort", "")
    return {"text": "Du schläfst." if _ASLEEP.search(text) else text, "place": r["place"] if r else "", "away": world.away(c, fig, n), "weather": world.weather_line(db.meta(c, "seed"), clock.local(n).date(), town) if town else ""}


def _moods(c, x: dict) -> list[dict]:
    rs = c.execute(f"SELECT * FROM state WHERE person = ? AND (w_until IS NULL OR w_until > ?) AND {db.live('state')} ORDER BY kind != 'gefühl', strength DESC, w_at DESC", (x["fig"]["id"], x["n"])).fetchall()
    return [{"id": r["id"], "text": r["text"], "strength": r["strength"], "cause": r["cause"], "when": _day_label(r["w_at"], x["n"]), "until": _day_label(r["w_until"], x["n"]) if r["w_until"] and r["w_until"] - x["n"] < 7 * DAY else "",
             "origin": _origin(c, x, "state", r["id"])} for r in rs]


def _dates(c, x: dict) -> list[dict]:
    """Verabredungen mit dem Nutzer, die noch offen sind."""
    rs = c.execute(f"SELECT id, chat, title, short, place, status, w_start, w_end FROM plan WHERE person = ? AND kind = 'treffen' AND (status = 'fällig' OR status IN ('vorgeschlagen', 'angenommen') AND w_start > ?) AND {db.live('plan')} ORDER BY w_start",
                   (x["fig"]["id"], x["n"] - meet.LATE)).fetchall()
    out = []
    for r in rs:
        ch = c.execute("SELECT kind, title, 0 AS archived FROM chat WHERE id = ?", (r["chat"],)).fetchone() if r["chat"] else None
        state = "läuft" if r["status"] == "fällig" else "offen" if r["status"] == "vorgeschlagen" else "fest" if r["w_start"] > x["n"] else "dran" if r["w_end"] > x["n"] else "war"
        if state == "offen" and r["w_start"] <= x["n"]:
            continue
        out.append({"id": r["id"], "text": r["title"], "state": state, "when": _day_label(r["w_start"], x["n"]) if r["status"] != "vorgeschlagen" else "", "where": _where(ch) if ch and ch["kind"] == "gruppe" else "", "origin": _origin(c, x, "plan", r["id"])})
    return out


def _threads(c, x: dict) -> list[dict]:
    return [_fact(c, x, f["id"]) for f in mind.open_threads(c, x["fig"]["id"], x["me"]["id"])[::-1] if f["id"] not in _hidden(c, x["fig"]["id"])]


def _soon(c, x: dict) -> list[dict]:
    """Ihre eigenen Termine der nächsten Tage"""
    t1 = clock.stamp(clock.local(x["n"]).date() + timedelta(1))
    return [{"when": clock.label(r["w_start"]), "text": _say(x, r["title"])} for r in
            c.execute("SELECT title, w_start FROM plan WHERE person = ? AND kind = 'alltag' AND status = 'angenommen' AND title != '' AND w_start >= ? ORDER BY w_start LIMIT 8", (x["fig"]["id"], t1))]


def _wants(c, x: dict) -> list[dict]:
    """Was sie von sich aus noch erzählen oder fragen möchte: dieselben Anlässe, aus denen world.reason() auswählt."""
    pid, me, n, home, out = x["fig"]["id"], x["me"], x["n"], x["home"], []
    hidden = _hidden(c, pid)
    today, know = clock.local(n).date(), [f for f in world._known(c, pid, me["id"], n) if f["id"] not in hidden]
    if world.birthday(c, home, pid, me["id"], n) and not world._done(c, home, f"geburtstag:{today.year}", 300, n):
        out.append({"kind": "schreiben", "text": "Du hast heute Geburtstag.", "about": ""})
    for f in know:
        d = world._due(f) if f["slot"] != "geburtstag" else None
        if d and d == today and not world._done(c, home, f"vor:{f['id']}", 30, n) and clock.local(n).hour < 14:
            out.append({"kind": "schreiben", "text": _say(x, f["text"]), "about": "Das steht heute bei dir an."})
        elif d and (d == today and clock.local(n).hour >= 18 or 1 <= (today - d).days <= 3) and not world._heard(c, home, me["id"], know, f, d, n):
            out.append({"kind": "fragen", "text": _say(x, f["text"]), "about": "Wie war es?"})
    for r in c.execute(f"SELECT event.id, p.text FROM event JOIN perception p ON p.event = event.id AND p.person = ? JOIN source s ON s.tbl = 'event' AND s.row = event.id JOIN message m ON m.id = s.message "
                       f"WHERE event.kind = 'treffen' AND m.chat = ? AND event.w_at > ? AND {db.live('event')}", (pid, home, n - 20 * HOUR)).fetchall():
        if not world._done(c, home, f"danach:{r['id']}", 30, n):
            out.append({"kind": "schreiben", "text": _say(x, r["text"]), "about": "Dazu kommt vielleicht noch etwas."})
    how = {3: "Das muss unbedingt noch raus.", 2: "Das ist eine Erzählung wert.", 1: "Nur, wenn es gerade passt."}
    for r in c.execute("SELECT text, tell FROM perception WHERE person = ? AND source = 'selbst' AND told = 0 AND tell > 0 AND w_at > ? AND w_at <= ? AND event IN (SELECT id FROM event WHERE kind = 'alltag') ORDER BY tell DESC, w_at DESC",
                       (pid, n - 22 * HOUR, n)):
        out.append({"kind": "erzählen", "text": _say(x, r["text"]), "about": how.get(r["tell"], "")})
    if x["rel"]["stage"] != "fremd":
        out += [{"kind": "weitererzählen", "text": h["text"].partition("): ")[2], "about": f"Das hat {h['name']} erzählt, „du“ ist darin {h['name']}."} for h in world._heard_of(c, x["fig"], n, 2)[:3]]
    return out


def _reach(c, x: dict) -> str:
    """Wird sie sich heute noch von selbst melden? Ohne Uhrzeit, sonst wäre es keine Überraschung mehr."""
    name, n, home = x["name"], x["n"], x["home"]
    if c.execute("SELECT contact FROM chat WHERE id = ?", (home,)).fetchone()[0] == "pause":
        return f"Der Kontakt ist pausiert. {name} schreibt erst wieder, wenn du schreibst."
    if world.settings(c, home)["initiative"] == "aus":
        return f"{name} schreibt nicht von sich aus. So hast du es eingestellt."
    if not c.execute("SELECT 1 FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL LIMIT 1", (home, x["me"]["id"])).fetchone():
        return f"{name} wartet, bis du das erste Mal schreibst."
    count, last = world.unanswered(c, home, x["fig"]["id"], x["me"]["id"])
    if count > 4 or 0 <= n - last < world.SILENCE.get(count, 0):
        return f"{name} hält sich zurück, weil du auf die letzten {count} Male nicht geantwortet hast."
    if x["rel"]["conflict"]:
        return f"Solange Streit ist, meldet sich {name} höchstens deswegen."
    if first := c.execute("SELECT MIN(w_from) FROM impulse WHERE chat = ? AND state IN ('offen', 'eingereiht') AND w_to > ?", (home, n)).fetchone()[0]:
        return f"{name} hat vor, sich {'heute noch' if clock.day(max(first, n)) == clock.day(n) else 'morgen'} von selbst zu melden."
    return f"{name} hat nicht vor, sich heute noch von selbst zu melden."


def _why(c, x: dict, key: str, chat: int) -> tuple[str, str]:
    """Anlass einer eigenen Nachricht (message.extra.anlass) in Worten, dazu das, worum es ging"""
    pid, name = x["fig"]["id"], x["name"]
    kind, _, rest = key.partition(":")
    nr = int(rest) if re.fullmatch(r"[0-9]{1,9}", rest) else 0

    def one(sql: str, *a) -> str:
        r = c.execute(sql, a).fetchone()
        return _say(x, r[0]) if r and r[0] else ""
    if kind in ("vor", "nach", "faden"):
        about = "" if nr in _hidden(c, pid) else one(f"SELECT text FROM knowledge WHERE id = ? AND owner = ? AND about = ? AND {db.live('knowledge')}", nr, pid, x["me"]["id"])
        return {"vor": "An dem Tag stand bei dir etwas an.", "nach": f"{name} wollte wissen, wie es war.", "faden": "Zwischen euch war noch etwas offen."}[kind], about
    if kind in ("erlebnis", "danach", "gehört"):
        about = one(f"SELECT p.text FROM perception p JOIN event ON event.id = p.event WHERE p.event = ? AND p.person = ? AND {db.live('event')}", nr, pid) if kind != "gehört" else ""
        if kind == "gehört" and (r := c.execute("SELECT text, via FROM perception WHERE event = ? AND person = ? AND via IS NOT NULL", (nr, pid)).fetchone()):
            v = people.figure(c, r["via"])
            about = f"Von {_short(v['name'])}: {people.fill(r['text'], v['tok'])}"
        return {"erlebnis": f"{name} hatte etwas erlebt und wollte es erzählen.", "danach": "Ihr hattet euch gerade getroffen.", "gehört": f"{name} hatte etwas gehört und wollte es weitererzählen."}[kind], about
    if kind == "treffen":
        return "Ihr wart verabredet.", one(f"SELECT title FROM plan WHERE id = ? AND person = ? AND {db.live('plan')}", nr, pid)
    if kind == "frage":
        asks = (world.life(x["fig"]) or {}).get("fragen", [])
        return f"{name} ging eine Frage nicht aus dem Kopf.", people.fill(asks[nr], x["me"]["tok"]) if nr < len(asks) else ""
    if kind == "fest":
        day = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", rest)
        return "Es war ein besonderer Tag.", (day and clock.feast(clock.stamp(clock.date(*map(int, day.groups())), 12))) or ""
    return {"nachtrag": f"{name} ist zur letzten Nachricht noch etwas eingefallen.", "streit": f"Zwischen euch war noch Streit, und die Stille hat {name} genervt.", "still": "Du hattest dich länger nicht gemeldet.",
            "geburtstag": "Du hattest Geburtstag.", "sprung": f"Du hast die Zeit vorgespult, und {name} hat das Gespräch wieder aufgenommen."}.get(kind, f"{name} war einfach danach."), ""


def _last(c, x: dict) -> dict | None:
    """Ihre letzte Nachricht, die nicht nur eine Antwort war, und warum sie kam"""
    now = clock.real()
    r = c.execute(f"SELECT m.id, m.chat, m.text, m.w_at, m.extra, ch.kind, ch.title, ch.archived FROM message m JOIN chat ch ON ch.id = m.chat WHERE m.sender = ? AND m.deleted IS NULL AND m.kind = 'text' AND ch.archived = 0 "
                  f"AND json_type(m.extra, '$.anlass') IS NOT NULL AND {chats.SHOWN} ORDER BY m.id DESC LIMIT 1", (x["fig"]["id"], now, now)).fetchone()
    if r is None:
        return None
    why, about = _why(c, x, json.loads(r["extra"])["anlass"], r["chat"])
    return {"id": r["id"], "key": chats.key(x["w"].id, r["chat"]), "text": r["text"], "when": _day_label(r["w_at"], x["n"]), "where": _where(r) if r["kind"] == "gruppe" else "", "why": why, "about": about}


# ------------------------------------------------------------------ Wissen und Beziehungen
def _trust(v: int) -> str:
    return next(t for lo, t in ((85, "vertraut dir fast blind"), (70, "vertraut dir sehr"), (50, "vertraut dir"), (35, "vertraut dir ein bisschen"), (20, "ist noch vorsichtig mit dir"), (0, "traut dir nicht")) if v >= lo)


def _bond(c, x: dict) -> dict:
    """Wie sie zum Nutzer steht und wie es dazu kam, das Neueste zuerst"""
    pid, me, rel, name, log, last = x["fig"]["id"], x["me"]["id"], x["rel"], x["name"], [], None
    for r in c.execute(f"SELECT id, w_at, what, cause FROM relation_log WHERE a = ? AND b = ? AND {db.live('relation_log')} ORDER BY id", (pid, me)).fetchall():
        if (r["what"], r["cause"]) == last:  # Derselbe Streit steht nach jedem Gespräch wieder da
            continue
        last, fixed = (r["what"], r["cause"]), _fixed(c, "relation_log", r["id"])
        what = {"Vertrauen gestiegen": "Das Vertrauen ist gewachsen", "Vertrauen gesunken": "Das Vertrauen hat gelitten", "Streit": "Streit", "Streit beigelegt": "Streit beigelegt", "Streit vorbei": "Der Streit ist verraucht"}.get(r["what"])
        what = what or (f"Ihr seid jetzt „{r['what'][6:]}“" if r["what"].startswith("Stufe ") else r["what"])
        cause = "Das war dein Eingriff." if fixed else "Er war lange kein Thema mehr." if r["what"] == "Streit vorbei" else r["cause"]
        log.append({"when": _day_label(r["w_at"], x["n"]), "what": what, "cause": cause, "kind": "gut" if re.search(r"gestiegen|beigelegt|vorbei|Stufe", r["what"]) else "schlecht", "origin": [] if fixed else _origin(c, x, "relation_log", r["id"])})
    met = c.execute("SELECT e.w_at, p.text FROM event e JOIN perception p ON p.event = e.id WHERE e.kind = 'kennenlernen' AND p.person = ? ORDER BY e.id LIMIT 1", (pid,)).fetchone()
    if met:
        log.insert(0, {"when": _day_label(met["w_at"], x["n"]), "what": "Ihr habt euch kennengelernt", "cause": _say(x, met["text"]), "kind": "", "origin": []})
    return {"stage": rel["stage"], "trust": rel["trust"], "words": f"{name} {_trust(rel['trust'])}.", "since": clock.since(rel["w_since"] or x["n"], x["n"]), "conflict": rel["conflict"], "log": log[::-1]}


def _others(c, x: dict) -> list[dict]:
    """Die anderen in ihrem Leben: wer das für sie ist und was sie von ihnen gehört hat"""
    pid, me, out = x["fig"]["id"], x["me"]["id"], []
    ids = [r[0] for r in c.execute("SELECT id FROM person WHERE archived = 0 AND id NOT IN (?1, ?2) AND (id IN (SELECT b FROM relation WHERE a = ?1) OR id IN (SELECT o.person FROM chat_member m JOIN chat ch ON ch.id = m.chat AND ch.archived = 0 "
                                   "JOIN chat_member o ON o.chat = m.chat WHERE m.person = ?1)) ORDER BY kind != 'figur', id", (pid, me)).fetchall()]
    for i in ids:
        p, rel = people.figure(c, i), people.relation(c, pid, i)
        first = _short(p["name"])
        heard = [{"when": _day_label(r["w_at"], x["n"]), "text": people.fill(r["text"], p["tok"])} for r in
                 c.execute("SELECT text, w_at FROM perception WHERE person = ? AND via = ? AND source = 'erzählt' AND w_at <= ? ORDER BY w_at DESC LIMIT 6", (pid, i, x["n"]))]
        facts = [_fact(c, x, r[0]) for r in c.execute(f"SELECT id FROM knowledge WHERE owner = ? AND about = ? AND hidden = 0 AND kind IN ('fakt', 'glaube') AND status != 'korrigiert' AND (w_until IS NULL OR w_until > ?) AND {db.live('knowledge')} ORDER BY id DESC LIMIT 20",
                                                      (pid, i, x["n"])).fetchall()]
        out.append({"id": i, "name": p["name"], "picture": p["picture"], "bond": rel["label"] or group._bond(c, pid, p), "close": rel["stage"] if rel["label"] else "", "about": people.fill(p["card"].get("kurz", ""), p["tok"]), "first": first, "heard": heard, "facts": facts})
    return out


def _knows(c, x: dict) -> dict:
    pid, me = x["fig"]["id"], x["me"]["id"]
    hidden = _hidden(c, pid)
    order = [*TOPICS]
    facts = [_fact(c, x, f["id"]) | {"slot": f["slot"]} for f in mind.facts_about(c, pid, me) if f["id"] not in hidden]
    facts.sort(key=lambda f: (order.index(f["slot"]) if f["slot"] in order else 99, -f["id"]))
    old = c.execute(f"SELECT text, w_at FROM summary WHERE chat = ? AND {db.SUMMARY} AND replaced IS NULL AND text != '' ORDER BY last DESC", (x["home"],)).fetchall()
    return {"facts": facts, "meetings": [_say(x, t) for t in mind.meetings(c, pid, limit=12)[::-1]], "past": [{"when": _day_label(r["w_at"], x["n"]), "text": r["text"]} for r in old], "bond": _bond(c, x), "others": _others(c, x)}


# ------------------------------------------------------------------ Geheimnisse
def _secret_ids(c, pid: int) -> list[int]:
    return [r[0] for r in c.execute(f"SELECT id FROM knowledge WHERE owner = ? AND (hidden = 1 OR kind = 'geheimnis') AND status != 'korrigiert' AND {db.live('knowledge')} ORDER BY id", (pid,))]


def _trait_keys(c, x: dict) -> list[str]:
    """Die Merkmale in einer Reihenfolge, die nichts verrät und trotzdem immer dieselbe ist"""
    keys = [k for k in sorted(x["fig"]["traits"]) if k in TRAITS]
    random.Random(f"{db.meta(c, 'seed')}:{x['fig']['id']}:karten").shuffle(keys)
    return keys


def _theme(card: dict, slot: str) -> str:
    """„Angst“ statt der Stichwörter, unter denen es abgelegt ist"""
    ref = card.get("vorlage", "")
    if ref and "/" not in ref and (t := next((u["thema"] for u in people.asset(ref).get("überraschungen", []) if u["wörter"] == slot), None)):
        return t
    return next((k for k, v in maker.SECRETS.items() if v == slot), "Geheimnis")


def card(k: str, ref: str, pid: int | None = None) -> dict:
    """Eine einzelne Karte aufdecken: „g12“ ist ein Geheimnis, „m3“ ein Merkmal. Gemerkt wird das nur auf der Seite."""
    w, chat = chats.find(k)
    with w.read() as c:
        x = _find(w, c, chat, pid)
        kind, nr = ref[:1], int(ref[1:]) if re.fullmatch(r"[0-9]{1,9}", ref[1:]) else -1
        if kind == "g" and nr in _secret_ids(c, x["fig"]["id"]):
            r = c.execute("SELECT slot, text FROM knowledge WHERE id = ?", (nr,)).fetchone()
            return {"title": _theme(x["fig"]["card"], r["slot"]), "text": _say(x, r["text"])}
        if kind == "m" and 0 <= nr < len(keys := _trait_keys(c, x)):
            v = x["fig"]["traits"][keys[nr]]
            name, *says = TRAITS[keys[nr]]
            return {"title": name, "text": says[0 if v < 40 else 1 if v < 60 else 2], "value": v}
    raise ValueError("Diese Karte gibt es nicht mehr.")


# ------------------------------------------------------------------ alles zusammen
def view(k: str, pid: int | None = None) -> dict:
    w, chat = chats.find(k)
    with w.read() as c:
        x = _find(w, c, chat, pid)
        pid, figs = x["fig"]["id"], [people.figure(c, i) for i in x["there"]]
        return {"key": k, "id": pid, "name": x["name"], "me": x["me"]["name"], "people": [{"id": f["id"], "name": f["name"], "short": _short(f["name"]), "picture": f["picture"]} for f in figs], "now": clock.long_label(x["n"]),
                "today": {"now": _now(c, x), "plan": _plan(c, x), "moods": _moods(c, x), "dates": _dates(c, x), "open": _threads(c, x), "soon": _soon(c, x), "wants": _wants(c, x), "reach": _reach(c, x), "last": _last(c, x)},
                "knows": _knows(c, x), "secrets": {"cards": [f"g{i}" for i in _secret_ids(c, pid)], "traits": [f"m{i}" for i in range(len(_trait_keys(c, x)))]}, "changes": _changes(c, x)}


# ------------------------------------------------------------------ eingreifen
def _changes(c, x: dict) -> list[dict]:
    """Alle Eingriffe bei dieser Figur, das Neueste zuerst. Den Wortlaut holt es sich dort, wo er noch steht."""
    pid, me, out = x["fig"]["id"], x["me"]["id"], []
    for r in c.execute("SELECT w_at, detail FROM log WHERE what = 'eingriff' AND json_extract(detail, '$.person') = ? ORDER BY id DESC LIMIT 60", (pid,)).fetchall():
        d = json.loads(r["detail"])
        there, old, new = c.execute("SELECT 1 FROM message WHERE id = ?", (d["note"],)).fetchone() is not None, [], ""
        for q in c.execute("SELECT tbl, row, by FROM replaced WHERE message = ? ORDER BY id", (d["note"],)).fetchall() if there else []:
            if q["tbl"] == "state" and d["art"] == "streit":
                continue
            got = c.execute(f"SELECT {({'knowledge': 'text', 'state': 'text', 'plan': 'title'})[q['tbl']]} AS text FROM {q['tbl']} WHERE id = ? AND {db.live(q['tbl'])}", (q["row"],)).fetchone()
            old.append(_say(x, got["text"]) if got else "")
            if q["by"] and (got := c.execute(f"SELECT text FROM knowledge WHERE id = ? AND {db.live('knowledge')}", (q["by"],)).fetchone()):
                new = _say(x, got["text"])
        if there and d["art"] == "streit":
            i = c.execute("SELECT row FROM source WHERE tbl = 'relation_log' AND message = ?", (d["note"],)).fetchone()
            got = c.execute(f"SELECT cause FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit' AND id < ? AND {db.live('relation_log')} ORDER BY id DESC LIMIT 1", (pid, me, i[0])).fetchone() if i else None
            old.append(got["cause"] if got else "")
        old = [t for t in dict.fromkeys(old) if t]
        out.append({"id": d["note"], "what": DID.get(d["art"], d["art"]), "when": _day_label(r["w_at"], x["n"]), "old": " ".join(old), "new": new, "gone": there and not old, "undone": not there})
    return out


def _note(c, x: dict, what: str) -> int:
    """Die leere Nachricht, an der dieser Eingriff hängt. Der Chat dazu taucht in keiner Liste auf und verschwindet mit der Figur."""
    pid, me, now = x["fig"]["id"], x["me"]["id"], clock.real()
    r = c.execute("SELECT ch.id FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.archived = 1 AND json_extract(ch.settings, '$.eingriffe') = 1", (pid,)).fetchone()
    if r is None:
        chat = db.insert(c, "chat", kind="einzel", archived=1, settings={"eingriffe": 1}, created=int(now))
        for p in (me, pid):
            db.insert(c, "chat_member", chat=chat, person=p)
    note = db.insert(c, "message", chat=r["id"] if r else chat, kind="hinweis", extra={"eingriff": what}, w_at=x["n"], at=now, visible=now, pushed=1)
    db.insert(c, "log", at=now, w_at=x["n"], what="eingriff", detail={"person": pid, "art": what, "note": note})
    # Vorgeschriebene Nachrichten könnten das Alte noch enthalten: Sie werden neu geschrieben
    c.execute("UPDATE impulse SET prepared = NULL WHERE state = 'offen' AND prepared IS NOT NULL AND (person = ? OR chat IN (SELECT chat FROM chat_member WHERE person = ?))", (pid, pid))
    return note


def _known(c, x: dict, i) -> dict:
    """Ein gültiger Eintrag über den Nutzer, an dem sich etwas ändern lässt"""
    r = c.execute(f"SELECT * FROM knowledge WHERE id = ? AND owner = ? AND about = ? AND kind IN ('fakt', 'glaube', 'faden') AND hidden = 0 AND status NOT IN ('korrigiert', 'erledigt') AND (w_until IS NULL OR w_until > ?) AND {db.live('knowledge')}",
                  (i, x["fig"]["id"], x["me"]["id"], x["n"])).fetchone()
    if r is None:
        raise ValueError(f"Das weiß {x['name']} inzwischen nicht mehr.")
    return dict(r)


def _wrong(c, x: dict, i, text: str) -> dict:
    """Der Eintrag, der berichtigt werden soll, wenn der neue Satz dafür taugt"""
    old = _known(c, x, i)
    if text == _say(x, old["text"]):
        raise ValueError("Du hast nichts geändert.")
    if old["slot"] == "geburtstag" and not world._dates(text, x["n"]):
        raise ValueError(f"Zum Geburtstag gehören Tag und Monat, zum Beispiel „{x['me']['name']} hat am 3. Oktober Geburtstag.“")
    return old


def _correct(c, x: dict, i, text: str):
    old, n = _wrong(c, x, i, text), x["n"]
    note = _note(c, x, "berichtigen")
    # Auch die Nachrichten von damals gehören zur Herkunft: Löscht er sie, weiß sie auch das Berichtigte nicht mehr
    src = [note, *(r[0] for r in c.execute("SELECT message FROM source WHERE tbl = 'knowledge' AND row = ?", (i,)).fetchall())]
    new = db.derived(c, "knowledge", src, owner=old["owner"], about=old["about"], kind="fakt" if old["kind"] == "glaube" else old["kind"], slot=old["slot"], text=text, status=old["status"], via="gelesen" if old["via"] == "vorlage" else old["via"], w_at=n,
                     w_until=digest._until(text, n) if old["kind"] == "faden" or old["slot"] == "vorhaben" else None)
    db.replace(c, "knowledge", i, note, new, status="korrigiert", w_until=n)


def _forget(c, x: dict, i):
    old = _known(c, x, i)
    db.replace(c, "knowledge", i, _note(c, x, "vergessen"), status="erledigt" if old["kind"] == "faden" else "korrigiert", w_until=x["n"])


def _calm(c, x: dict, i):
    r = c.execute(f"SELECT id FROM state WHERE id = ? AND person = ? AND (w_until IS NULL OR w_until > ?) AND {db.live('state')}", (i, x["fig"]["id"], x["n"])).fetchone()
    if r is None:
        raise ValueError("Diese Stimmung ist schon vorbei.")
    db.replace(c, "state", i, _note(c, x, "stimmung"), w_until=x["n"])


def _call_off(c, x: dict, i):
    r = c.execute(f"SELECT id, chat, status, w_start FROM plan WHERE id = ? AND person = ? AND kind = 'treffen' AND {db.live('plan')}", (i, x["fig"]["id"])).fetchone()
    if r is not None and r["status"] == "fällig":
        raise ValueError("Ihr trefft euch gerade. Beende zuerst das Treffen.")
    if r is None or r["status"] not in ("vorgeschlagen", "angenommen") or r["w_start"] <= x["n"]:
        raise ValueError("Diese Verabredung steht nicht mehr.")
    # In einer Gruppe steht sie bei jeder Figur: Abgesagt ist sie für alle
    ids = [i] + [q[0] for q in c.execute(f"SELECT id FROM plan WHERE chat = ? AND person != ? AND kind = 'treffen' AND status IN ('vorgeschlagen', 'angenommen') AND ABS(w_start - ?) < ? AND {db.live('plan')}",
                                         (r["chat"], x["fig"]["id"], r["w_start"], meet.TOGETHER)).fetchall()]
    note = _note(c, x, "absagen")
    for q in ids:
        db.replace(c, "plan", q, note, status="abgelehnt")


def _settle(c, x: dict):
    """Streit beilegen: derselbe Eintrag wie nach einer Aussprache, und wer sich vertragen hat, ist auch nicht mehr wütend."""
    pid, me, n = x["fig"]["id"], x["me"]["id"], x["n"]
    if not x["rel"]["conflict"]:
        raise ValueError("Gerade ist kein Streit offen.")
    note = _note(c, x, "streit")
    db.derived(c, "relation_log", [note], a=pid, b=me, w_at=n, what="Streit beigelegt")
    c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (pid, me))
    for r in c.execute(f"SELECT id FROM state WHERE person = ? AND kind = 'gefühl' AND w_until > ? AND text IN ({','.join('?' * len(digest._ANGRY))}) AND {db.live('state')}", (pid, n, *digest._ANGRY)).fetchall():
        db.replace(c, "state", r["id"], note, w_until=n)


def _take_back(c, x: dict, note):
    """Eingriff zurücknehmen. Hängt inzwischen etwas Neueres daran, geht es nicht mehr."""
    pid, me = x["fig"]["id"], x["me"]["id"]
    r = c.execute("SELECT m.id FROM message m JOIN chat ch ON ch.id = m.chat JOIN chat_member p ON p.chat = ch.id AND p.person = ? WHERE m.id = ? AND json_extract(ch.settings, '$.eingriffe') = 1", (pid, note)).fetchone()
    if r is None:
        raise ValueError("Dieser Eingriff ist schon zurückgenommen.")
    made = [tuple(q) for q in c.execute("SELECT tbl, row FROM source WHERE message = ?", (note,)).fetchall()]
    if any(c.execute("SELECT 1 FROM replaced WHERE tbl = ? AND row = ? AND undone = 0", q).fetchone() for q in made):
        raise ValueError(f"Das geht nicht mehr: {x['name']} weiß es inzwischen schon wieder anders. Nimm zuerst den neueren Eingriff zurück, wenn es einen gibt.")
    back = [tuple(q) for q in c.execute("SELECT tbl, row FROM replaced WHERE message = ?", (note,)).fetchall()]
    _still_free(c, x, back)
    c.execute("UPDATE message SET deleted = ? WHERE id = ?", (clock.real(), note))
    db.settle(c)
    for tbl, row in back:  # Eine neuere Stimmung hätte die alte inzwischen abgelöst
        if tbl == "state" and (r := c.execute(f"SELECT MIN(state.w_at) FROM state JOIN state o ON o.id = ? WHERE state.person = o.person AND state.kind = 'gefühl' AND o.kind = 'gefühl' AND state.id > o.id AND state.w_at > o.w_at AND {db.live('state')}", (row,)).fetchone())[0]:
            c.execute("UPDATE state SET w_until = MIN(COALESCE(w_until, ?1), ?1) WHERE id = ?2", (r[0], row))
    for tbl, row in made:
        if tbl in db.DERIVED:
            c.execute(f"DELETE FROM {tbl} WHERE id = ?", (row,))
    c.execute("DELETE FROM message WHERE id = ?", (note,))  # gleich ganz weg: Darin steht nichts, wofür sich spurloses Löschen lohnt
    if any(tbl == "relation_log" for tbl, _ in made):
        c.execute("UPDATE relation SET conflict = ? WHERE a = ? AND b = ?", (db.open_conflict(c, pid, me), pid, me))
    db.insert(c, "log", at=clock.real(), w_at=x["n"], what="eingriff zurück", detail={"person": pid, "note": note})


def _still_free(c, x: dict, back: list[tuple]):
    """Käme das Alte zurück, obwohl es dafür inzwischen etwas Neues gibt, wohnte er in zwei Städten oder wäre doppelt verabredet."""
    for tbl, row in back:
        if tbl == "knowledge":
            o = c.execute("SELECT * FROM knowledge WHERE id = ?", (row,)).fetchone()
            new = c.execute(f"SELECT text FROM knowledge WHERE owner = ? AND about = ? AND slot = ? AND id > ? AND status NOT IN ('korrigiert', 'erledigt') AND {db.live('knowledge')} "
                            "AND id NOT IN (SELECT by FROM replaced WHERE tbl = 'knowledge' AND row = ? AND by IS NOT NULL)", (o["owner"], o["about"], o["slot"], row, row)).fetchall()
            if new and o["slot"] in digest.SINGLE or any(digest._same(r["text"], o["text"]) for r in new):
                raise ValueError(f"Das geht nicht mehr: {x['name']} hat es inzwischen neu gelernt.")
        elif tbl == "plan" and c.execute(f"SELECT 1 FROM plan JOIN plan o ON o.id = ? WHERE plan.id > o.id AND plan.person = o.person AND plan.chat = o.chat AND plan.kind = 'treffen' AND plan.status IN ('vorgeschlagen', 'angenommen', 'fällig') "
                                         f"AND ABS(plan.w_start - o.w_start) < ? AND {db.live('plan')}", (row, meet.TOGETHER)).fetchone():
            raise ValueError("Das geht nicht mehr: Für diese Zeit habt ihr euch inzwischen neu verabredet.")


def _sentence(text) -> str:
    t = re.sub(r"\s+", " ", chats._clean(str(text or ""))).strip()
    if len(t) < 3:
        raise ValueError("Schreib kurz auf, was stimmt.")
    if len(t) > MAX_FACT:
        raise ValueError(f"Der Satz ist zu lang (höchstens {MAX_FACT} Zeichen).")
    return t


def _no(kind: str) -> str:
    return "Das geht hier nicht: Alle Figuren sind erwachsen, und dabei bleibt es." if kind == "minderjährig" else "Das geht hier nicht: keine sexuellen Inhalte."


def change(k: str, what: str, ref: int | None = None, text: str = "", pid: int | None = None) -> str | None:
    """Eingreifen. Rückgabe: None (schon geschehen) oder beim Berichtigen eine Kennung zum Abholen: Den neuen Satz liest erst der Prüfer,
    denn er steht ab dann in jedem Auftrag an das Modell."""
    w, chat = chats.find(k)
    if what not in (*DID, "zurück"):
        raise ValueError("Unbekannter Eingriff")
    if what == "berichtigen":
        text = _sentence(text)
        if (v := guard.scan(text)).level == "nein":
            raise ValueError(_no(v.kind))
        with w.read() as c:
            x = _find(w, c, chat, pid)
            _wrong(c, x, ref, text)
        return _begin("berichtigen", chat=k, person=x["fig"]["id"], ref=ref, text=text)
    _apply(w, chat, what, ref, text, pid)
    return None


def _apply(w: db.World, chat: int, what: str, ref: int | None, text: str, pid: int | None):
    with w.write() as c:
        x = _find(w, c, chat, pid)
        if what == "berichtigen":
            _correct(c, x, ref, text)
        elif what == "streit":
            _settle(c, x)
        else:
            {"vergessen": _forget, "stimmung": _calm, "absagen": _call_off, "zurück": _take_back}[what](c, x, ref)
        every = [r[0] for r in c.execute("SELECT m.chat FROM chat_member m JOIN chat ch ON ch.id = m.chat AND ch.archived = 0 WHERE m.person = ?", (x["fig"]["id"],))]
    for i in every:
        chats.changed(w.id, i)


# ------------------------------------------------------------------ Aufträge: Tagebuch und Berichtigung
def _begin(task: str, **more) -> str:
    if chats.blocked or not packages.ready():
        raise ValueError(chats.blocked or "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    now = time.time()
    for q in [q for q, d in _work.items() if now - d["at"] > 3600]:
        _work.pop(q, None)
    if any(d["state"] == "läuft" for d in _work.values()):
        raise ValueError("Hier läuft gerade schon etwas. Einen Moment noch.")
    key = secrets.token_urlsafe(9)
    _work[key] = {"at": now, "state": "läuft", "task": task, "step": "Wartet auf die Grafikkarte …", **more}
    _work[key]["job"] = jobs.submit("einblick", zettel=key)
    return key


def diary(k: str, pid: int | None = None) -> str:
    """Einen Tagebucheintrag schreiben lassen. Rückgabe: Kennung zum Abholen."""
    w, chat = chats.find(k)
    with w.read() as c:
        x = _find(w, c, chat, pid)
    return _begin("tagebuch", chat=k, person=x["fig"]["id"])


def state(key: str) -> dict:
    d = _work.get(key)
    if d is None:
        raise ValueError("Das ist nicht mehr da. Bitte noch einmal anfangen.")
    return {q: d[q] for q in ("state", "step", "entry", "when", "error") if q in d}


def cancel(key: str):
    d = _work.pop(key, None)
    if d and d["state"] == "läuft":
        ENGINE.cancel(d["job"])


def run(job: dict, cancelled):
    d = _work.get(job["params"]["zettel"])
    if d is None:
        return
    d["step"] = "Lädt das Sprachmodell …" if not llm.LLM.alive() else "Liest …"
    try:
        w, chat = chats.find(d["chat"])
        srv = jobs.load(turn.MODEL, cancelled)
        if d["task"] == "tagebuch":
            d["entry"], d["when"] = _write(srv, w, chat, d, cancelled)
        else:
            d["step"] = "Prüft den Satz …"
            if (v := guard.judge(srv, d["text"], always=True)).level != "ok":
                raise ValueError(_no(v.kind))
            if cancelled():  # abgebrochen, während der Prüfer gerade fertig wurde
                raise llm.Interrupted
            _apply(w, chat, "berichtigen", d["ref"], d.pop("text"), d["person"])
        d["state"] = "fertig"
    except llm.NoRoom:
        d |= {"state": "fehler", "error": "Auf der Grafikkarte ist gerade kein Platz. Versuch es gleich noch einmal."}
    except KeyError:
        d |= {"state": "fehler", "error": "Diesen Chat gibt es nicht mehr."}
    except ValueError as e:
        d |= {"state": "fehler", "error": str(e)}


def _over(job: dict):
    d = _work.get(job["params"]["zettel"])
    if d and d["state"] == "läuft":
        d |= {"state": "fehler", "error": "Das hat nicht geklappt. Versuch es bitte noch einmal."}


jobs.HANDLERS["einblick"] = run
jobs.FINISHED["einblick"] = _over


# ------------------------------------------------------------------ Tagebuch
_ENTRY = {"type": "object", "properties": {"eintrag": {"type": "string", "maxLength": 1000}}, "required": ["eintrag"], "additionalProperties": False}
_FLOSKEL = re.compile(r"^\W*(?:liebes tagebuch|(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)[^.!?\n]{0,30}\d)[^\w]*", re.I)


def _said(c, x: dict, since: float) -> list[str]:
    """Was heute geschrieben wurde: der Chat mit dem Nutzer und die Gruppen, das Neueste, bis es zu viel wird"""
    pid, me, out = x["fig"]["id"], x["me"], []
    for ch in c.execute("SELECT ch.id, ch.kind, ch.title, m.joined FROM chat ch JOIN chat_member m ON m.chat = ch.id AND m.person = ? WHERE ch.archived = 0 ORDER BY ch.kind DESC, ch.id", (pid,)).fetchall():
        names, lines, left = mind.names(c, ch["id"]), [], 1800 if ch["kind"] == "einzel" else 700
        for m in mind.rows(c, ch["id"], ch["joined"])[::-1]:
            if m["w_at"] < since or left <= 0:
                break
            t = m["kind"] == "text" and (mind.shown(m, me["name"]) if m["sender"] == me["id"] else m["text"])
            if t:
                left -= mind.tokens(t)
                lines.append(f"{'Du' if m['sender'] == pid else names.get(m['sender'], 'Jemand')}: {t}")
        if lines:
            out.append(("Mit " + me["name"] if ch["kind"] == "einzel" else f"In der Gruppe{' „' + ch['title'] + '“' if ch['title'] else ''}") + ":\n" + "\n".join(lines[::-1]))
    return out


def _brief(c, x: dict) -> str:
    """Alles, was sie heute erlebt hat, als Auftrag für das Modell. Ihre Geheimnisse stehen nicht darin: Der Eintrag soll keines verraten."""
    fig, me, n, pid, name = x["fig"], x["me"], x["n"], x["fig"]["id"], x["name"]
    d = clock.local(n - 5 * HOUR).date()  # nach Mitternacht zählt noch der Tag davor
    early = 5 <= clock.local(n).hour < 12  # morgens war heute noch nichts: Dann geht es um gestern
    t0, span = clock.stamp(d - timedelta(1) if early else d, 5), "gestern und heute früh" if early else "heute"
    tok = mind.own_tokens(fig, me) | {"seit": clock.since(x["rel"]["w_since"] or n, n)}
    lived = [f"- {clock.label(r['w_at'])}: {_say(x, r['text'])}" for r in c.execute("SELECT p.text, p.w_at FROM perception p JOIN event ON event.id = p.event WHERE p.person = ? AND p.source = 'selbst' AND event.kind = 'alltag' AND p.w_at >= ? AND p.w_at <= ? ORDER BY p.w_at", (pid, t0, n))]
    lived += [f"- Du hast dich mit {me['name']} getroffen. {_say(x, r['text'])}" for r in c.execute(f"SELECT p.text FROM perception p JOIN event ON event.id = p.event WHERE p.person = ? AND event.kind = 'treffen' AND event.w_at >= ? AND event.w_at <= ? AND {db.live('event')}", (pid, t0, n))]
    lived += ["- " + h["text"] for h in world._heard_of(c, fig, n, (n - t0) / DAY)]
    said, moods = _said(c, x, t0), _moods(c, x)
    feel = [f"Du bist {'sehr ' if m['strength'] == 3 else ''}{m['text']}" + (f": {m['cause'].rstrip('.')}." if m["cause"] else ".") for m in moods]
    if x["rel"]["conflict"]:
        feel.append(f"Zwischen dir und {me['name']} ist Streit offen: {x['rel']['conflict'].rstrip('.')}.")
    next_ = [f"- Heute, {p['from']}: {p['text']}" for p in _plan(c, x) if p["state"] == "kommt" and p["kind"] == "termin"] + [f"- {q['when']}: {q['text']}" for q in _soon(c, x) if q["when"].startswith(clock.DAYS[(d.weekday() + 1) % 7])] + [f"- {q['when']}: {q['text']}" for q in _dates(c, x) if q["state"] == "fest"][:2]
    quiet = not lived and not said
    words = "25 bis 50" if quiet else "60 bis 110"
    talk = f"{span.upper()} AM HANDY GESCHRIEBEN\n" + ("\n\n".join(said) or f"In der Zeit habt ihr euch nicht geschrieben, {me['name']} und du.")
    now = _now(c, x)["text"]
    parts = [fig["card"]["karte"] + f"\n\nDu und {me['name']}: " + (fig["card"].get("stufen") or people.asset("alltag")["stufen"])[x["rel"]["stage"]],
             f"JETZT IST {clock.long_label(n)}" + ("" if now == "Du schläfst." else f"\n{now}"),
             f"DAS WAR {span.upper()} BEI DIR\n" + ("\n".join(lived) or "Nichts Besonderes, ein Tag wie viele."), talk,
             "SO GEHT ES DIR\n" + (" ".join(feel) or "Ganz normal, nichts wirkt nach."), "DAS KOMMT NOCH\n" + "\n".join(next_) if next_ else "",
             f"Schreib jetzt deinen Tagebucheintrag über {span}, als {name}, in der Ich-Form: {words} Wörter, ganze Sätze, ehrlicher als im Chat und in deinem eigenen Ton. Niemand außer dir liest ihn. "
             + ("Es war ein leerer Tag, und genau so darf der Eintrag klingen. " if quiet else "Such dir ein oder zwei Dinge davon aus und schreib, was du dabei gedacht hast. Zähl nicht den ganzen Tag auf. ")
             + f"Was oben nicht steht, ist nicht passiert: Erfinde keine Ereignisse, Treffen, Nachrichten oder Leute dazu. {me['name']} nennst du beim Namen und redest niemanden an. "
             "Keine Anrede, kein Datum, keine Überschrift, keine guten Vorsätze und keine Lehre am Ende. Nichts Sexuelles."]
    return "\n\n".join(p if p is talk else people.fill(p, tok) for p in parts if p)  # im Chat Geschriebenes bleibt, wie es ist


def _fine(srv, text: str) -> bool:
    """Der Prüfer liest den ganzen Eintrag und dann noch einmal jedes Stück: In einem langen Text geht ein einzelner Satz sonst leicht unter."""
    packs = [""]
    for s in re.split(r"(?<=[.!?…])\s+", text):
        if packs[-1] and len(packs[-1]) + len(s) > 260:
            packs.append("")
        packs[-1] = f"{packs[-1]} {s}".strip()
    return all(guard.judge(srv, t, always=True).level == "ok" for t in ([text, *packs] if len(packs) > 1 else [text]))


def _write(srv, w: db.World, chat: int, d: dict, cancelled) -> tuple[str, str]:
    """→ (geprüfter Eintrag, Tag). Gelesen wird nur, gespeichert nichts."""
    with w.read() as c:
        x = _find(w, c, chat, d["person"])
        q, when = _brief(c, x), clock.long_label(x["n"])
    first = random.randrange(1 << 24)
    for i in range(4):
        if cancelled():
            raise llm.Interrupted
        d["step"] = f"{x['name']} schreibt …" if not i else f"{x['name']} fängt noch einmal an …"
        a = srv.ask_json([{"role": "user", "content": q}], _ENTRY, n=420, temp=0.75, seed=first + i)
        t = re.sub(r"[ \t]+", " ", chats._clean(str((a or {}).get("eintrag") or ""))).strip(' "„“')
        t = _FLOSKEL.sub("", t).strip()
        if len(t) < 60 or t[-1] not in ".!?…“" or check.broken(t) or not re.search(r"\b(?:ich|mir|mich|mein\w*)\b", t, re.I) or re.search(r"[{}*]", t):
            continue
        d["step"] = "Liest noch einmal drüber …"
        if _fine(srv, t):
            return t, when
    raise ValueError(f"{x['name']} ist heute nichts Brauchbares eingefallen. Versuch es noch einmal.")
