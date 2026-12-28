"""Figuren: Vorlagen aus assets/, Einrichten der Alltagswelt, Karten, Beziehungen.

Texte in den Vorlagen sprechen die Figur mit „du“ an und enthalten Platzhalter für den Nutzer: {me} {er} {ihn} {ihm} {sein} …"""
from __future__ import annotations

import json
import random
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from . import clock, db, guard, shape

ASSETS = Path(__file__).parent / "assets"
STAGES = ["fremd", "bekannt", "vertraut", "eng"]
TONE = f"person = ? AND kind = 'lage' AND cause = 'ton' AND {db.live('state')}"  # Hinweise zum Ton, die sich der Nutzer gewünscht hat (reflect.py)
PRONOUNS = {"er": ("er", "ihn", "ihm", "sein"), "sie": ("sie", "sie", "ihr", "ihr")}


@lru_cache(maxsize=None)
def _asset(name: str) -> str:
    return (ASSETS / f"{name}.json").read_text(encoding="utf-8")


def asset(name: str) -> dict:
    return json.loads(_asset(name))  # jedes Mal frisch: niemand verändert aus Versehen die Vorlage


# ------------------------------------------------------------------ Anrede
def genitive(name: str) -> str:
    return name + ("’" if name[-1:].lower() in "sßxz" else "s")


def tokens(name: str, pron: str) -> dict:
    er, ihn, ihm, sein = PRONOUNS.get(pron, (name, name, name, genitive(name)))
    d = {"me": name, "mes": genitive(name), "er": er, "ihn": ihn, "ihm": ihm, "sein": sein,
         "andere": "einer anderen Frau" if pron == "er" else "einer anderen Person"}
    return d | {k[0].upper() + k[1:]: v[0].upper() + v[1:] for k, v in d.items() if k != "me"}


def fill(text: str, tok: dict) -> str:
    """Platzhalter ersetzen. Unbekannte bleiben stehen (der Text kann auch vom Nutzer stammen)."""
    return re.sub(r"\{(\w+)\}", lambda m: str(tok[m.group(1)]) if m.group(1) in tok else m.group(0), text)


# ------------------------------------------------------------------ lesen
def me(c) -> dict | None:
    r = c.execute("SELECT * FROM person WHERE kind = 'ich'").fetchone()
    if r is None:
        return None
    pron = json.loads(r["card"]).get("pron", "")
    return {"id": r["id"], "name": r["name"], "pron": pron, "tok": tokens(r["name"], pron)}


def figure(c, pid: int) -> dict:
    """Figur mit fertiger Karte. Bei Vorlagen kommen Texte und Beispiele aus assets/, eigene Änderungen liegen darüber."""
    r = c.execute("SELECT * FROM person WHERE id = ? AND kind != 'ich'", (pid,)).fetchone()
    if r is None:
        raise KeyError(pid)
    own = json.loads(r["card"])
    card = _template(own["vorlage"]) | own if own.get("vorlage") else own
    card["kurz"] = fill(card.get("kurz", ""), (me(c) or {}).get("tok", {}))  # Steht in Listen und Kopfzeilen: „Toms Nachbarin“. Eine gelöschte Figur hat keine mehr
    n = clock.now(c)
    return {"id": r["id"], "kind": r["kind"], "name": r["name"], "born": r["born"], "picture": r["picture"], "card": card, "archived": bool(r["archived"]),
            "tok": figure_tokens(r["born"], n), "traits": {t["key"]: t["value"] for t in c.execute("SELECT key, value FROM trait WHERE person = ?", (pid,))},
            "ton": [t["text"] for t in c.execute(f"SELECT text FROM state WHERE {TONE} ORDER BY id LIMIT 5", (pid,))]}


def sheet(card: dict) -> str:
    """Die Beschreibung für das Sprachmodell, dazu das ausgewählte Aussehen."""
    looks = shape.said(card.get("bau") or {})
    return card["karte"] + (f"\nAussehen: {looks}." if looks else "")


def figure_tokens(born: str | None, n: float) -> dict:
    if not born:
        return {}
    b = date.fromisoformat(born)
    return {"alter": guard.age(born, clock.local(n).date()), "geburtstag": f"{b.day}. {clock.MONTHS[b.month - 1]}"}


def _template(ref: str) -> dict:
    """„mara“, „mara/Lena“ (jemand aus Maras Umfeld) oder „rollen/runa“ (Beispielfigur fürs Rollenspiel)."""
    name, _, sub = ref.partition("/")
    t = asset(name)
    if name == "rollen":
        return next(f for f in t["figuren"] if f["id"] == sub)
    return next(u for u in t["umfeld"] if u["name"] == sub) if sub else t


def members(c, chat: int) -> list[int]:
    """Alle Figuren dieses Chats in der Reihenfolge, in der sie dazukamen."""
    return [r[0] for r in c.execute("SELECT m.person FROM chat_member m JOIN person p ON p.id = m.person WHERE m.chat = ? AND p.kind != 'ich' ORDER BY m.joined, m.person", (chat,)).fetchall()]


GRUDGE, SORRY = 10 * 86400, 2 * 86400  # So lange trägt sie etwas höchstens nach: ohne Entschuldigung, und ab der ersten ehrlichen


def quarrel(c, a: int, b: int, n: float) -> dict | None:
    """Offener Streit: {"text": worum es geht, "sorry": wann er sich dafür entschuldigt hat, sonst None}. Mit der Zeit ist er von selbst vorbei."""
    if (text := db.open_conflict(c, a, b)) is None:
        return None
    hurt, at = c.execute(f"SELECT id, w_at FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit' AND {db.live('relation_log')} ORDER BY id DESC LIMIT 1", (a, b)).fetchone()
    sorry = c.execute(f"SELECT MIN(w_at) FROM relation_log WHERE a = ? AND b = ? AND what = 'Entschuldigung' AND id > ? AND {db.live('relation_log')}", (a, b, hurt)).fetchone()[0]
    return None if n - at > GRUDGE or sorry and n - sorry > SORRY else {"text": text, "sorry": sorry}


def cool(c, a: int, n: float):
    """Wer lange genug geschmollt hat, lässt es gut sein."""
    for (b,) in c.execute("SELECT b FROM relation WHERE a = ? AND conflict IS NOT NULL", (a,)).fetchall():
        if db.open_conflict(c, a, b) and not quarrel(c, a, b, n):
            db.insert(c, "relation_log", a=a, b=b, w_at=int(n), what="Streit vorbei", cause="")
            c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (a, b))


def relation(c, a: int, b: int) -> dict:
    r = c.execute("SELECT * FROM relation WHERE a = ? AND b = ?", (a, b)).fetchone()
    if r:  # Der Anlass kann aus einer gerade gelöschten Nachricht stammen
        q = quarrel(c, a, b, clock.now(c)) if r["conflict"] else None
        return dict(r) | {"conflict": q and q["text"], "sorry": q and q["sorry"]}
    return {"a": a, "b": b, "stage": "fremd", "trust": 30, "romance": 0, "label": "", "conflict": None, "sorry": None, "w_since": None, "w_changed": None}


# ------------------------------------------------------------------ einrichten
def check_name(name: str) -> str:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[ '’.-]){0,28}[^\W\d_.]?", name):
        raise ValueError("Bitte einen Namen aus Buchstaben eingeben (höchstens 30 Zeichen).")
    if any(guard.scan(x, name=True).level != "ok" for x in (name, *name.split())):
        raise ValueError("Diesen Namen kann der Chat nicht benutzen.")
    return name


def begin(name: str, pron: str, adult: bool) -> db.World:
    """Einmalige Einrichtung: Nutzer, Mara und ihr Umfeld. Mara erfährt nichts von der Altersbestätigung."""
    if adult is not True:
        raise ValueError("Der Chat ist nur für Erwachsene. Bitte bestätige, dass du volljährig bist.")
    if pron not in ("er", "sie", ""):
        raise ValueError("Unbekannte Anrede")
    name = check_name(name)
    t = asset("mara")
    if name.lower() in {t["name"].lower()} | {u["name"].lower() for u in t["umfeld"]}:
        raise ValueError(f"{name} heißt schon jemand in Maras Leben. Nimm bitte einen anderen Namen oder einen Spitznamen.")
    w = db.main("alltag")
    with w.write() as c:
        if me(c):
            raise ValueError("Der Chat ist schon eingerichtet.")
        db.insert(c, "person", kind="ich", name=name, card={"pron": pron, "volljährig": True}, created=int(clock.real()))
        add_template(c, "mara")
    stage(name, pron)
    return w


def stage(name: str, pron: str) -> db.World:
    """Die Welt der Rollenspiele: getrennt vom Alltag, hier lebt niemand weiter. Der Nutzer heißt in beiden gleich."""
    w = db.main("rollenspiel")
    with w.write() as c:
        if i := me(c):
            c.execute("UPDATE person SET name = ?, card = ? WHERE id = ?", (name, json.dumps({"pron": pron, "volljährig": True}, ensure_ascii=False), i["id"]))
        else:
            db.insert(c, "person", kind="ich", name=name, card={"pron": pron, "volljährig": True}, created=int(clock.real()))
    return w


def _born(rng: random.Random, alter: int, today: date) -> str:
    """Geburtstag so, dass die Figur heute genau so alt ist und nicht in den nächsten Tagen Geburtstag hat."""
    return (date(today.year - alter, today.month, min(today.day, 28)) - timedelta(days=rng.randint(20, 330))).isoformat()


def add_template(c, ref: str) -> int:
    """Figur aus der Vorlage samt Umfeld, eigenem Wissen, verdeckten Überraschungen und dem ersten Kennenlernen anlegen."""
    t, n, i = asset(ref), clock.now(c), me(c)
    rng, today = random.Random(f"{db.meta(c, 'seed')}:{ref}"), clock.local(n).date()
    stamp = int(clock.real())
    pid = db.insert(c, "person", kind="figur", name=t["name"], born=_born(rng, t["alter"], today), card={"vorlage": ref}, origin={"vorlage": ref}, created=stamp)
    _self(c, pid, t, rng, n)
    ids = {}
    for u in t["umfeld"]:
        ids[u["name"]] = q = db.insert(c, "person", kind="neben", name=u["name"], born=_born(rng, u["alter"], today), card={"vorlage": f"{ref}/{u['name']}"},
                                       origin={"vorlage": ref}, created=stamp)
        stage = {"beste Freundin": "eng", "Schwester": "eng", "Kollege": "bekannt"}.get(u["label"], "vertraut")
        back = {"Mutter": "Tochter", "Vater": "Tochter"}.get(u["label"], u["label"])
        for a, b, lab in ((pid, q, u["label"]), (q, pid, back)):
            db.insert(c, "relation", a=a, b=b, stage=stage, trust={"eng": 85, "vertraut": 65}.get(stage, 35), label=lab, w_since=n, w_changed=n)
        for k, v in u.get("merkmale", {}).items():
            db.insert(c, "trait", person=q, key=k, value=v)
    # Kennenlernen: ein Ereignis, das beide erlebt haben
    s = t["anfang"]
    met = clock.stamp(today - timedelta(days=s["tage"]), s["uhr"])
    ev = db.insert(c, "event", w_at=met, kind="kennenlernen", text=fill(s["text"], i["tok"] | {"Wann": "An dem Abend"}), place=s["ort"])
    for p in (pid, ids.get("Lena")):
        if p:
            db.insert(c, "perception", event=ev, person=p, source="selbst", text=fill(s["text"], i["tok"] | {"Wann": "An dem Abend"}), w_at=met)
    db.insert(c, "relation", a=pid, b=i["id"], stage="fremd", trust=30, w_since=met, w_changed=n)
    chat = db.insert(c, "chat", kind="einzel", created=stamp)
    for p in (i["id"], pid):
        db.insert(c, "chat_member", chat=chat, person=p)
    return pid


def _self(c, pid: int, t: dict, rng: random.Random, n: int):
    """Was eine Figur ausmacht: Merkmale, was sie über sich weiß, und je Thema eine zufällige Überraschung."""
    for k, v in t["merkmale"].items():
        db.insert(c, "trait", person=pid, key=k, value=v)
    for keys, text in t["eigen"]:
        db.insert(c, "knowledge", owner=pid, about=pid, kind="eigen", slot=keys, text=text, via="vorlage", w_at=n)
    for u in t["überraschungen"]:
        db.insert(c, "knowledge", owner=pid, about=pid, kind="geheimnis", slot=u["wörter"], text=rng.choice(u["wahl"]), via="vorlage", hidden=1, w_at=n)


# ------------------------------------------------------------------ jemand kommt dazu
def by_template(c, ref: str) -> int | None:
    r = c.execute("SELECT id FROM person WHERE kind = 'figur' AND archived = 0 AND json_extract(card, '$.vorlage') = ? ORDER BY id", (ref,)).fetchone()
    return r["id"] if r else None


def friends(c) -> list[dict]:
    """Leute aus dem Umfeld, die selbst mitschreiben könnten. open: Es ist schon so weit, sonst sagt why, was noch fehlt."""
    out, i, today = [], me(c), clock.local(clock.now(c)).date()
    for r in c.execute("SELECT id, name, born, card FROM person WHERE kind = 'neben' AND archived = 0 ORDER BY id").fetchall():
        ref = json.loads(r["card"]).get("vorlage", "")
        host = by_template(c, ref.partition("/")[0]) if "/" in ref else None
        if host is None or not _template(ref).get("chat"):
            continue
        t, name = asset(r["name"].lower()), c.execute("SELECT name FROM person WHERE id = ?", (host,)).fetchone()[0]
        ok = STAGES.index(relation(c, host, i["id"])["stage"]) >= STAGES.index(t.get("ab", "fremd"))
        out.append({"id": r["id"], "name": r["name"], "about": fill(t["kurz"], {"alter": guard.age(r["born"], today)}), "host": host, "open": ok,
                    "why": "" if ok else f"{r['name']} kommt dazu, wenn {name} dich etwas besser kennt."})
    return out


def join(c, pid: int) -> int:
    """Jemand aus dem Umfeld schreibt ab jetzt selbst mit: eigene Karte, eigenes Wissen, eigener Chat. Rückgabe: Nummer des Chats."""
    r = c.execute("SELECT card FROM person WHERE id = ? AND kind = 'figur' AND archived = 0", (pid,)).fetchone()
    if r and not c.execute("SELECT 1 FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'einzel' AND ch.archived = 0", (pid,)).fetchone():
        ref = json.loads(r["card"]).get("vorlage")
        return _chat(c, pid, asset(ref) if ref else {})  # Der Chat wurde gelöscht, die Figur gibt es noch
    f = next((f for f in friends(c) if f["id"] == pid), None)
    if f is None:
        raise ValueError("Diese Person schreibt schon mit, oder es gibt sie nicht mehr.")
    if not f["open"]:
        raise ValueError(f["why"])
    ref, i, n = f["name"].lower(), me(c), clock.now(c)
    t = asset(ref)
    if re.search(rf"\b{re.escape(i['name'])}\b", _asset(ref) + _asset(t["leben"]), re.I):
        raise ValueError(f"In {genitive(f['name'])} Leben heißt schon jemand {i['name']}. Das bringt sie durcheinander, deshalb geht es leider nicht.")
    c.execute("UPDATE person SET kind = 'figur', card = ? WHERE id = ?", (json.dumps({"vorlage": ref}, ensure_ascii=False), pid))
    c.execute("DELETE FROM trait WHERE person = ?", (pid,))
    _self(c, pid, t, random.Random(f"{db.meta(c, 'seed')}:{ref}"), n)
    # Kennenlernen aus eigener Sicht: Entweder war sie dabei, oder es beginnt gerade erst
    text = fill(t["anfang"]["text"], i["tok"] | {"Wann": "An dem Abend"})
    ev = c.execute("SELECT e.id, e.w_at FROM event e JOIN perception p ON p.event = e.id WHERE e.kind = 'kennenlernen' AND p.person = ? ORDER BY e.id LIMIT 1", (pid,)).fetchone()
    if ev:
        c.execute("UPDATE perception SET text = ? WHERE event = ? AND person = ?", (text, ev["id"], pid))
    else:
        e = db.insert(c, "event", w_at=n, kind="kennenlernen", text=text)
        db.insert(c, "perception", event=e, person=pid, source="selbst", text=text, w_at=n)
    db.insert(c, "relation", a=pid, b=i["id"], stage="fremd", trust=30, w_since=ev["w_at"] if ev else n, w_changed=n)
    db.insert(c, "knowledge", owner=f["host"], about=i["id"], kind="fakt", slot="freunde", text=fill(t["anfang"]["mara"], i["tok"]), via="vorlage", w_at=n)
    return _chat(c, pid, t)


def _chat(c, pid: int, t: dict) -> int:
    chat = db.insert(c, "chat", kind="einzel", settings={"initiative": t["meldet"]} if t.get("meldet") else {}, created=int(clock.real()))
    for p in (me(c)["id"], pid):
        db.insert(c, "chat_member", chat=chat, person=p)
    return chat


# ------------------------------------------------------------------ Tagesablauf
def doing(card: dict, seed, t: float) -> str:
    """Was die Figur gerade macht: aus ihrem Tagesablauf (eigener oder ein allgemeiner), für dieselbe Zeit immer gleich."""
    d = clock.local(t)
    hour, free = d.hour + d.minute / 60, clock.free_day(t)
    days = asset("leben_allgemein")["tage"]
    for n, (kind, lo, hi, choice) in enumerate(card.get("tag") or days.get(card.get("rhythmus")) or days["tags"]):
        if lo <= hour < hi and (kind == "immer" or (kind == "frei") == free):
            return random.Random(f"{seed}:{d.date()}:{n}:{d.hour // 2}").choice(choice)
    return "Du bist zu Hause."


# ------------------------------------------------------------------ Rufnamen
_BEFORE = set("der die das dr doktor prof professor professorin frau herr graf gräfin baron baronin fürst fürstin könig königin prinz prinzessin meister meisterin kapitän lord lady sir schwester bruder pater onkel tante oma opa".split())


def short(name: str) -> str:
    """So heißt sie in Sätzen: der Vorname, mit Artikel oder Titel davor der ganze Name („Der Fährmann“, „Dr. Kern“)."""
    first = name.split()[0]
    return name if first.strip(".").lower() in _BEFORE else first


def words(name: str) -> list[str]:
    """Womit man sie anspricht: alle Teile des Namens ohne Artikel, Titel und „von“. Nie leer."""
    parts = name.split()
    while len(parts) > 1 and parts[0].strip(".").lower() in _BEFORE:
        parts = parts[1:]
    return [p for i, p in enumerate(parts) if not i or p.lower() not in ("von", "van", "vom", "zu", "zum", "zur", "de", "der", "und")]


def spot(name: str, text: str, every: bool = False) -> int | None:
    """An welcher Stelle im Text ist sie gemeint? every: auch mit dem Nachnamen. „jo“ heißt meistens ja und „alte“ selten Der Alte:
    Sehr kurze Namen und solche hinter Artikel oder Titel zählen nur großgeschrieben, der ganze Name immer."""
    bare = " " not in short(name)
    look = [(w, bare and len(w) > 2) for w in words(name)[:None if every else 1]] + [(name, len(name) > 2)]
    return min((m.start() for w, small in look if (m := re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I if small else 0))), default=None)
