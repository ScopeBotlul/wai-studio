"""Figuren: Vorlagen aus assets/, Einrichten der Alltagswelt, Karten, Beziehungen.

Texte in den Vorlagen sprechen die Figur mit „du“ an und enthalten Platzhalter für den Nutzer: {me} {er} {ihn} {ihm} {sein} …"""
from __future__ import annotations

import json
import random
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from . import clock, db, guard

ASSETS = Path(__file__).parent / "assets"
STAGES = ["fremd", "bekannt", "vertraut", "eng"]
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
    n = clock.now(c)
    return {"id": r["id"], "kind": r["kind"], "name": r["name"], "born": r["born"], "picture": r["picture"], "card": card, "archived": bool(r["archived"]),
            "tok": figure_tokens(r["born"], n)}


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


def relation(c, a: int, b: int) -> dict:
    r = c.execute("SELECT * FROM relation WHERE a = ? AND b = ?", (a, b)).fetchone()
    if r:  # Der Anlass kann aus einer gerade gelöschten Nachricht stammen
        return dict(r) | {"conflict": r["conflict"] and db.open_conflict(c, a, b)}
    return {"a": a, "b": b, "stage": "fremd", "trust": 30, "romance": 0, "label": "", "conflict": None, "w_since": None, "w_changed": None}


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
    for k, v in t["merkmale"].items():
        db.insert(c, "trait", person=pid, key=k, value=v)
    for keys, text in t["eigen"]:
        db.insert(c, "knowledge", owner=pid, about=pid, kind="eigen", slot=keys, text=text, via="vorlage", w_at=n)
    for u in t["überraschungen"]:
        db.insert(c, "knowledge", owner=pid, about=pid, kind="geheimnis", slot=u["wörter"], text=rng.choice(u["wahl"]), via="vorlage", hidden=1, w_at=n)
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


# ------------------------------------------------------------------ Tagesablauf
def doing(card: dict, seed, t: float) -> str:
    """Was die Figur gerade macht: aus dem Tagesablauf ihrer Vorlage, für dieselbe Zeit immer gleich."""
    d = clock.local(t)
    hour, free = d.hour + d.minute / 60, clock.free_day(t)
    for n, (kind, lo, hi, choice) in enumerate(card.get("tag") or asset("mara")["tag"]):
        if lo <= hour < hi and (kind == "immer" or (kind == "frei") == free):
            return random.Random(f"{seed}:{d.date()}:{n}:{d.hour // 2}").choice(choice)
    return "Du bist zu Hause."
