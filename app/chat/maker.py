"""Eigene Figuren: aus einem Satz entwerfen lassen, im Formular ändern, prüfen, speichern, löschen.

Das Formular ist für Seite, Modell und Datei zum Weitergeben dasselbe (Felder siehe FORM). Entwerfen und Speichern sind Aufträge
in der Warteschlange, weil beides das Sprachmodell braucht: Vor dem Speichern liest der Prüfer jeden Text. Die Texte selbst stehen
nur hier im Speicher (_work), nie im Auftrag."""
from __future__ import annotations

import json
import random
import re
import secrets
import sqlite3
import time
from datetime import date

from ..engine import ENGINE
from . import chats, check, clock, db, group, guard, jobs, llm, packages, people, photo, roles, shape, turn, world

KINDS = ("alltag", "rollenspiel")
STYLE = {"alltag": "foto", "rollenspiel": "anime"}  # solange niemand etwas anderes wählt
# Feld → (Name für Meldungen, höchstens Zeichen, Pflicht)
FORM = {
    "alltag": {"kurz": ("Kurzbeschreibung", 60, True), "karte": ("Wer ist das?", 1400, True), "beruf": ("Beruf", 60, True), "wohnort": ("Wohnort", 40, True), "kennen": ("Woher kennt ihr euch?", 400, True), "aussehen": ("Aussehen", 400, False)},
    "rollenspiel": {"kurz": ("Kurzbeschreibung", 80, True), "karte": ("Wer ist das?", 1400, True), "genre": ("Genre", 24, False), "redet": ("So redet die Figur", 400, False), "will": ("Was die Figur will", 500, False),
                    "szene": ("Die Szene", roles.MAX_SCENE, True), "anfang": ("Der erste Beitrag", 1500, False), "aussehen": ("Aussehen", 400, False)},
}
RHYTHM = {"tags": "arbeitet tagsüber", "nachts": "arbeitet nachts", "frei": "teilt sich die Zeit frei ein"}
CONTACT = {"nachts": {"werktag": [[15.0, 20.5]], "frei": [[13.0, 23.0]]}, "frei": {"werktag": [[10.5, 22.5]], "frei": [[10.5, 23.0]]}}
VOICES = {"locker": 0.5, "ordentlich": 0.4, "sprunghaft": 0.75, "wortkarg": 0.25}  # wie viel jemand in Gruppen redet
STAGES = {"fremd": (2, 30), "bekannt": (45, 45), "vertraut": (300, 65)}  # so viele Tage kennt ihr euch, so viel Vertrauen
TRAITS = ("humor", "durchsetzung", "fehler", "strategie", "stolz", "eifersucht")
TOPICS = {"Arbeit": "arbeit beruf job kollegen chef chefin", "Wohnung": "wohnung wohnst wohnen zuhause miete nachbarn", "Familie": "familie eltern mutter vater mama papa schwester bruder geschwister",
          "Freunde": "freunde freundin freund kumpel clique", "Freizeit": "hobby freizeit hobbys machst sport wochenende", "Liebe": "beziehung single verliebt partner ex",
          "Essen": "essen lieblingsessen kochen kaffee trinken hunger", "Macke": "macke angewohnheit komisch nervt eigenart"}
SECRETS = {"Traum": "traum träume später zukunft plan ziel wunsch", "Angst": "angst fürchte allein dunkel sorgen", "Früher": "früher damals vergangenheit bereust"}
# Was {me} in den Beispielen schreibt, steht fest. Die Figur antwortet in ihrem Ton
ASKED = {"fremd": ["was machst du grad so", "wie war dein tag", "ich bin so müde heute", "hast du am wochenende was vor", "du bist ganz schön frech", "kannst du mir samstag kurz beim tragen helfen", "ich hab mich ausgesperrt", "mir ist so langweilig"],
         "vertraut": ["ich kann heute doch nicht", "mein opa ist gestern gestorben", "ich hab den job!!", "sorry, hab deinen geburtstag vergessen", "du hast mein ladekabel noch", "ich glaub ich hab mist gebaut", "erzähl mal was", "du bist echt das letzte"]}
MOST_FACTS, MOST_SAMPLES, FACT = 14, 8, 300
TOWNS = ("Oldenburg", "Kassel", "Erfurt", "Bamberg", "Kiel", "Rostock", "Freiburg", "Göttingen", "Trier", "Chemnitz", "Augsburg", "Münster", "Lübeck", "Würzburg", "Halle", "Bielefeld", "Koblenz", "Ulm", "Magdeburg", "Osnabrück", "Regensburg", "Saarbrücken")
# Sagt der Wunsch nichts dazu, gibt der Zufall eine Richtung vor: Sonst korrigiert jede zweite Figur Rechtschreibung
FLAWS = ("kommt immer zu spät und hat jedes Mal eine Erklärung", "hört beim Zuhören nach einer Minute weg", "leiht sich Sachen und gibt sie nicht zurück", "muss immer das letzte Wort haben", "sagt zu allem ja und sagt dann ab",
         "ist geizig, auch bei drei Euro", "erzählt dieselbe Geschichte dreimal", "ist sofort beleidigt, wenn man nicht antwortet", "gibt ungefragt Ratschläge", "drückt sich vor jeder Entscheidung", "macht aus allem einen Wettbewerb",
         "lästert und bereut es dann", "gibt Fehler erst zu, wenn es gar nicht mehr anders geht", "vergisst Geburtstage und Verabredungen", "weiß alles besser, auch wenn es nicht stimmt", "fängt zehn Sachen an und bringt keine zu Ende",
         "ist misstrauisch und fragt dreimal nach", "wird ruppig, wenn sie Hunger hat", "tut so, als wäre alles egal", "plant für alle anderen mit, ohne zu fragen", "verspricht viel zu viel", "kann nicht um Hilfe bitten")
_work: dict[str, dict] = {}


# ------------------------------------------------------------------ Formular prüfen
def _line(form: dict, key: str, what: str, most: int, need: bool, one: bool = False) -> str:
    t = chats._clean(str(form.get(key) or ""))
    if one:
        t = re.sub(r"\s+", " ", t)
    if need and not t:
        raise ValueError(f"{what}: Das Feld ist noch leer.")
    if len(t) > most:
        raise ValueError(f"{what}: Der Text ist zu lang (höchstens {most} Zeichen).")
    return t


def _pairs(rows, most: int, what: str) -> list[dict]:
    out = []
    for r in rows if isinstance(rows, list) else []:
        r = r if isinstance(r, dict) else {}
        topic, text = _line(r, "thema", what, 40, False, True), _line(r, "text", what, FACT, False, True)
        if text:
            out.append({"thema": topic or "Sonstiges", "text": text})
    if len(out) > most:
        raise ValueError(f"{what}: Mehr als {most} Einträge gehen nicht.")
    return out


def _percent(v, default: int = 50) -> int:
    return max(0, min(100, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9 else default


def _born(form: dict) -> dict:
    """Alter und Geschlecht."""
    try:
        age = int(form.get("alter"))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Bitte ein Alter angeben.") from None
    if not guard.ADULT <= age <= 120:
        raise ValueError(f"Alle Figuren müssen mindestens {guard.ADULT} sein." if age < guard.ADULT else "So alt kann die Figur nicht sein.")
    return {"alter": age, "geschlecht": form.get("geschlecht") if form.get("geschlecht") in ("w", "m", "d") else "d"}


def _seen(kind: str, form: dict, sex: str, text: str) -> dict:
    """Bildstil, Auswahl und was dazu noch als Text dasteht. Was es in der Auswahl gibt, steht nur dort: Sonst sagten Text und Auswahl Verschiedenes."""
    rest, known = shape.sort(text)
    return {"stil": shape.style(form.get("stil")) or STYLE[kind], "aussehen": rest, "bau": shape.tidy(known | (form["bau"] if isinstance(form.get("bau"), dict) else {}), sex)}


def looks(kind: str, form: dict) -> dict:
    """Nur, was man auf einem Bild sieht: Alter, Geschlecht, Bildstil, Auswahl und Text dazu. Der Rest des Formulars darf noch leer sein (Vorschau)."""
    if kind not in KINDS or not isinstance(form, dict):
        raise ValueError("Das ist keine Figur aus WAI Studio.")
    out = _born(form)
    return out | _seen(kind, form, out["geschlecht"], _line(form, "aussehen", *FORM[kind]["aussehen"], True))


def tidy(kind: str, form: dict) -> dict:
    """Das Formular auf bekannte Felder und erlaubte Werte bringen. Fehlt etwas Nötiges, gibt es eine lesbare Meldung."""
    if kind not in KINDS or not isinstance(form, dict):
        raise ValueError("Das ist keine Figur aus WAI Studio.")
    out = {"art": kind, "name": people.check_name(form.get("name", ""))} | _born(form)
    for key, (what, most, need) in FORM[kind].items():
        out[key] = _line(form, key, what, most, need, key in ("kurz", "beruf", "wohnort", "genre", "aussehen"))
    out |= _seen(kind, form, out["geschlecht"], out["aussehen"])
    if kind == "rollenspiel":
        return out | {"redselig": _percent(form.get("redselig"))}
    m = form.get("merkmale") if isinstance(form.get("merkmale"), dict) else {}
    out |= {"rhythmus": form.get("rhythmus") if form.get("rhythmus") in RHYTHM else "tags", "stimme": form.get("stimme") if form.get("stimme") in VOICES else "locker",
            "stufe": form.get("stufe") if form.get("stufe") in STAGES else "fremd", "merkmale": {k: _percent(m.get(k)) for k in TRAITS},
            "wissen": _pairs(form.get("wissen"), MOST_FACTS, "Aus dem Leben"), "geheimnisse": _pairs(form.get("geheimnisse"), 6, "Geheimnisse"), "beispiele": {}}
    ex = form.get("beispiele") if isinstance(form.get("beispiele"), dict) else {}
    for stage in ASKED:
        rows = []
        for r in ex.get(stage) if isinstance(ex.get(stage), list) else []:
            r = r if isinstance(r, dict) else {}
            er, du = _line(r, "er", "So klingt die Figur", 200, False, True), [x for x in _line(r, "du", "So klingt die Figur", 400, False).split("\n") if x][:4]
            if er and du:
                rows.append({"er": er, "du": "\n".join(du)})
        out["beispiele"][stage] = rows[:MOST_SAMPLES]
    return out


def _texts(f: dict) -> list[str]:
    """Alles, was der Prüfer lesen muss: in Stücken, damit nichts abgeschnitten wird."""
    out = [f"{_who(f)}. {f['kurz']}. {f['karte']}"]
    out += [f"{FORM[f['art']][k][0]}: {f[k]}" for k in FORM[f["art"]] if k not in ("kurz", "karte") and f.get(k)]
    if f["art"] == "alltag":
        out += [f"{x['thema']}: {x['text']}" for x in f["wissen"] + f["geheimnisse"]]
        out += [f"Er: {x['er']}\n{f['name']}: {x['du']}" for rows in f["beispiele"].values() for x in rows]
    packs = [""]
    for t in out:
        if packs[-1] and len(packs[-1]) + len(t) > 1300:
            packs.append("")
        packs[-1] = f"{packs[-1]}\n\n{t}".strip()
    return packs


def _reject(kind: str, where: str = "") -> str:
    where = re.sub(r"\s+", " ", where).strip()
    return ("Alle Figuren sind erwachsen. Bitte beschreibe die Figur ohne Hinweise auf unter 18." if kind == "minderjährig" else "Sexuelle Inhalte gehen im Chat nicht. Bitte beschreibe die Figur anders.") + (
        f" Es geht um diese Stelle: „{where[:140]}{' …' if len(where) > 140 else ''}“" if where else "")


def _who(f: dict) -> str:
    return f"{f['name'] or 'Die Figur'}, {f['alter']} Jahre, {({'w': 'eine Frau', 'm': 'ein Mann'}).get(f['geschlecht'], 'eine Person')}"


def _scan(f: dict):
    """Was schon die Wortlisten ablehnen, muss gar nicht erst zum Modell."""
    for t in _texts(f):
        if (v := guard.scan(t)).level == "nein":
            raise ValueError(_reject(v.kind, next((s for s in t.split("\n") if guard.scan(s).level == "nein" or v.kind == "minderjährig" and _young(s)), "")))


def _young(t: str) -> bool:
    return any(a < guard.ADULT for a in guard.ages(guard.norm(t)))


_REAL = {"type": "object", "properties": {"echt": {"type": "boolean"}}, "required": ["echt"], "additionalProperties": False}


def _judge(srv, f: dict):
    for t in _texts(f):
        v, where = guard.each(srv, t, _who(f))
        if v.level != "ok" or (v := guard.judge(srv, t, always=True)).level != "ok":
            raise ValueError(_reject(v.kind, where))
    d = srv.ask_json([{"role": "user", "content": "Ist mit dieser Figur eindeutig eine bestimmte echte Person gemeint, die heute lebt und öffentlich bekannt ist (Star, Politik, Sport, Streaming)? Falsch bei erfundenen Figuren, "
                       f"Figuren aus Büchern, Filmen und Spielen, historischen Personen und bei zufällig gleichen Namen.\n\nFIGUR\n{f['name']}, {f['alter']}. {f['kurz']}. {f['karte']}"[:2200]}], _REAL, n=12, temp=0, seed=1)
    if isinstance(d, dict) and d.get("echt") is True:
        raise ValueError(f"{f['name']} gibt es wirklich. Der Chat ist nur für erfundene Figuren.")
    if not isinstance(d, dict) or d.get("echt") is not False:
        raise ValueError("Die Figur konnte gerade nicht geprüft werden. Versuch es bitte noch einmal.")


# ------------------------------------------------------------------ Formular ↔ Karte
def _stem(job: str) -> str:
    """„Tierpflegerin“ → „tierpfleg“: Daran merkt die Prüfung, dass jemand ständig vom eigenen Beruf redet."""
    w = max(re.findall(r"[a-zäöüß]+", job.lower()), key=len, default="")
    w = re.sub(r"(?:erin|er|in|frau|mann)$", "", w)
    return w if len(w) >= 4 else ""


def _named(text: str, name: str) -> str:
    """Den Namen des Nutzers durch seinen Platzhalter ersetzen."""
    return re.sub(rf"\b{re.escape(name)}\b", "{me}", re.sub(rf"\b{re.escape(people.genitive(name))}(?!\w)", "{mes}", text))


# Namen, die klein geschrieben ein gewöhnliches Wort sind („ich will“)
_WORDS = set("will ernst rosa rose lila mark frank kai jo max mai may mo wolf stern heide linde viola jasmin erika iris flora angel gast art kit joy hope sunny".split())


def _hidden(text: str, name: str) -> str:
    """Wie _named, für die Datei: Dort soll der Name auch nicht stehen, wo er klein geschrieben ist („na tom“)."""
    said = {"me": name, "mes": people.genitive(name)}

    def put(m):
        k = m.lastgroup
        return "{" + k + ("_klein" if m[0] != said[k] and m[0].islower() else "") + "}"
    return re.sub(rf"\b(?:(?P<mes>{re.escape(said['mes'])})(?!\w)|(?P<me>{re.escape(name)})\b)", put, text, flags=0 if name.lower() in _WORDS | check.STOP else re.I)


def _aged(text: str, age: int) -> str:
    """Das Alter am Anfang der Beschreibung läuft mit."""
    head, rest = text[:80], text[80:]
    return re.sub(rf"\b{age}\b", "{alter}", head, count=1) + rest


def _leaks(f: dict) -> list[str]:
    """Auffällige Wörter aus den Beispielen: Kommen sie im echten Chat vor, ohne dass es darum geht, ist es abgeschrieben."""
    known = " ".join([f["karte"], f["kurz"], f["beruf"], f["kennen"], *(x["text"] for x in f["wissen"]), *(x["er"] for r in f["beispiele"].values() for x in r)]).lower()
    said = [w for r in f["beispiele"].values() for x in r for w in check.words(x["du"])]
    return [w for w in dict.fromkeys(said) if len(w) >= 6 and w not in check.STOP and w[:6] not in known][:30]


def _card(f: dict, me: str) -> dict:
    keep = {k: _named(f[k], me) for k in FORM[f["art"]] if f.get(k)}
    c = {"eigene": 1, "geschlecht": f["geschlecht"], "stil": f["stil"]} | ({"bau": f["bau"]} if f["bau"] else {}) | keep
    if f["art"] == "rollenspiel":  # In Geschichten altert niemand
        return c | {"alter": f["alter"], "redselig": f["redselig"] / 100}
    c["karte"] = _aged(c["karte"], f["alter"])
    if c.get("aussehen"):
        c["aussehen"] = _aged(c["aussehen"], f["alter"])
    ex = {s: [[{"wer": "er", "texte": [x["er"]]}, {"wer": "du", "texte": x["du"].split("\n")}] for x in rows] for s, rows in f["beispiele"].items() if rows}
    c |= {"kurz": "{alter}, " + c["kurz"], "leben": "leben_allgemein", "rhythmus": f["rhythmus"], "stimme": f["stimme"], "stufe": f["stufe"], "berufswort": _stem(f["beruf"]), "beispiele": ex, "leck": _leaks(f) or ["\0"],
          "gruppe": {"redet": VOICES[f["stimme"]]}, "anfang": {"text": c["kennen"], "leer": "Mehr weißt du nicht über {ihn}." if f["stufe"] == "fremd" else "", "kurz": c["kennen"]}}
    del c["kennen"]
    return c | ({"kontakt": CONTACT[f["rhythmus"]]} if f["rhythmus"] in CONTACT else {})


def _of_card(kind: str, name: str, age: int, card: dict, me: str, traits: dict | None = None, own: list | None = None) -> dict:
    """Karte → Formular, mit eingesetztem Namen und Alter."""
    tok = {"me": me, "mes": people.genitive(me), "alter": age}
    show = lambda t: people.fill(str(t or ""), tok)  # noqa: E731
    f = {"art": kind, "name": name, "alter": age, "geschlecht": card.get("geschlecht", "d")} | {k: show(card.get(k)) for k in FORM[kind]}
    f |= {"stil": shape.style(card.get("stil")) or STYLE[kind], "bau": dict(card.get("bau") or {})}
    if not f["bau"]:  # von früher oder eine Beispielfigur: Die Auswahl entsteht aus dem Text
        f["aussehen"], known = shape.sort(f["aussehen"])
        f["bau"] = shape.tidy(known, f["geschlecht"])
    if kind == "rollenspiel":
        return f | {"redselig": round(100 * (card.get("redselig") or 0.5))}
    f |= {"kurz": show(re.sub(r"^\{alter\}, ", "", card["kurz"])), "kennen": show(card["anfang"]["text"]), **{k: card.get(k) for k in ("rhythmus", "stimme", "stufe")}, "merkmale": {k: (traits or {}).get(k, 50) for k in TRAITS}}
    f["wissen"] = [{"thema": t, "text": show(x)} for k, t, x in own or [] if k == "eigen"]
    f["geheimnisse"] = [{"thema": t, "text": show(x)} for k, t, x in own or [] if k == "geheimnis"]
    f["beispiele"] = {s: [{"er": x[0]["texte"][0], "du": "\n".join(x[1]["texte"])} for x in card.get("beispiele", {}).get(s, [])] for s in ASKED}
    return f


# ------------------------------------------------------------------ Welt und Figur finden
def _world(kind: str) -> db.World:
    if kind not in KINDS:
        raise ValueError("Unbekannte Art")
    return group._world() if kind == "alltag" else roles._world()


def _own(c, pid: int) -> dict:
    r = c.execute("SELECT id FROM person WHERE id = ? AND kind = 'figur' AND archived = 0 AND json_extract(card, '$.eigene') = 1", (pid,)).fetchone()
    if r is None:
        raise ValueError("Diese Figur gibt es nicht mehr.")
    return people.figure(c, pid)


def _slot(topic: str) -> str:
    return (TOPICS | SECRETS).get(topic) or " ".join(re.findall(r"[a-zäöüß]{3,}", topic.lower())) or "sonstiges"


def _topic(slot: str) -> str:
    return next((k for k, v in (TOPICS | SECRETS).items() if v == slot), slot.capitalize())


def get(kind: str, ref: str) -> dict:
    """Formular einer eigenen Figur zum Ändern, oder einer Beispielfigur („runa“) als Vorlage für eine eigene."""
    w = _world(kind)
    with w.read() as c:
        me = people.me(c)
        if ref.isdigit():
            f = _own(c, int(ref))
            own = [(r["kind"], _topic(r["slot"]), r["text"]) for r in c.execute("SELECT kind, slot, text FROM knowledge WHERE owner = ?1 AND about = ?1 AND via = 'vorlage' AND kind IN ('eigen', 'geheimnis') ORDER BY id", (f["id"],))]
            return {"id": f["id"], "form": _of_card(kind, f["name"], f["card"].get("alter") or f["tok"]["alter"], f["card"], me["name"], f["traits"], own)}
        t = next((x for x in people.asset("rollen")["figuren"] if x["id"] == ref), None) if kind == "rollenspiel" else None
        if t is None:
            raise ValueError("Diese Figur gibt es nicht.")
        return {"id": None, "form": _of_card(kind, t["name"], t["alter"], t, me["name"])}


# ------------------------------------------------------------------ Aufträge der Seite
def _begin(task: str, **more) -> str:
    if chats.blocked or not packages.ready():
        raise ValueError(chats.blocked or "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    now = time.time()
    for k in [k for k, d in _work.items() if now - d["at"] > 3600]:
        _work.pop(k, None)
    if any(d["state"] == "läuft" for d in _work.values()):
        raise ValueError("Es wird gerade schon an einer Figur gearbeitet. Einen Moment noch.")
    key = secrets.token_urlsafe(9)
    _work[key] = {"at": now, "state": "läuft", "task": task, "step": "Wartet auf die Grafikkarte …", **more}
    _work[key]["job"] = jobs.submit("figur", zettel=key)
    return key


def draft(kind: str, idea: str, style: str | None = None) -> str:
    """Einen Entwurf in Auftrag geben. Rückgabe: Kennung zum Abholen."""
    w, idea = _world(kind), chats._clean(str(idea or ""))
    if len(idea) > 600:
        raise ValueError("Die Beschreibung ist zu lang (höchstens 600 Zeichen).")
    if (v := guard.scan(idea)).level == "nein":
        raise ValueError(_reject(v.kind))
    return _begin("entwurf", kind=kind, idea=idea, stil=shape.style(style) or STYLE[kind], world=w.id)


def save(kind: str, form: dict, pid: int | None = None) -> str:
    """Prüfen und speichern lassen. Rückgabe: Kennung zum Abholen."""
    w, f = _world(kind), tidy(kind, form)
    with w.read() as c:
        _free(c, f, pid)
        if pid is not None:
            _own(c, pid)
    _scan(f)
    return _begin("speichern", kind=kind, form=f, pid=pid, world=w.id)


def _free(c, f: dict, pid: int | None):
    """Zwei mit demselben Namen bringen Figuren und Modell durcheinander."""
    first = people.words(f["name"])[0].lower()
    names = {people.words(r["name"])[0].lower(): r["name"] for r in c.execute("SELECT name FROM person WHERE archived = 0 AND id != ?", (pid or 0,))}
    if f["art"] == "rollenspiel":
        names |= {people.words(x["name"])[0].lower(): x["name"] for x in people.asset("rollen")["figuren"]}
    if first in names:
        raise ValueError(f"{names[first]} gibt es hier schon. Bitte nimm einen anderen Vornamen.")


def state(key: str) -> dict:
    d = _work.get(key)
    if d is None:
        raise ValueError("Der Entwurf ist nicht mehr da. Bitte noch einmal anfangen.")
    return {k: d[k] for k in ("state", "step", "form", "error", "id", "key") if k in d}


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
        srv = jobs.load(turn.MODEL, cancelled)
        w = db.world(d["world"])
        if d["task"] == "entwurf":
            d["form"] = _draft(srv, w, d, cancelled)
        else:
            d["step"] = "Prüft die Figur …"
            _judge(srv, d["form"])
            if cancelled():
                raise llm.Interrupted
            d["id"], d["key"] = _store(w, d["form"], d["pid"])
            d.pop("form")
        d["state"] = "fertig"
    except llm.NoRoom:
        d |= {"state": "fehler", "error": "Auf der Grafikkarte ist gerade kein Platz. Versuch es gleich noch einmal."}
    except ValueError as e:
        d |= {"state": "fehler", "error": str(e)}


def _over(job: dict):
    d = _work.get(job["params"]["zettel"])
    if d and d["state"] == "läuft":
        d |= {"state": "fehler", "error": "Das hat nicht geklappt. Versuch es bitte noch einmal."}


jobs.HANDLERS["figur"] = run
jobs.FINISHED["figur"] = _over


# ------------------------------------------------------------------ entwerfen
def _obj(**p) -> dict:
    return {"type": "object", "properties": p, "required": list(p), "additionalProperties": False}


def _str(n: int) -> dict:
    return {"type": "string", "maxLength": n}


def _ask(srv, q: str, schema: dict, n: int, seed: int, temp: float = 0.9) -> dict:
    for i in range(3):
        d = srv.ask_json([{"role": "user", "content": q}], schema, n=n, temp=temp, seed=seed + i)
        if isinstance(d, dict) and all(k in d for k in schema["required"]):
            return d
    raise ValueError("Dem Modell ist dazu nichts Brauchbares eingefallen. Beschreib die Figur etwas anders.")


_SEX = {"Frau": "w", "Mann": "m", "divers": "d"}
_LOOK = "aussehen: Aussehen auf Englisch als kurze Stichworte mit Kommas, beginnt mit „adult woman“, „adult man“ oder „adult person“ und dem Alter („… years old“): Haare, Augen, Statur, Kleidung, ein besonderes Merkmal. Schlicht, nichts Freizügiges.\n"
_GOOD = ("Halte dich genau an den Wunsch. Was er offen lässt, füllst du konkret und glaubwürdig aus. Schreib natürliches Deutsch in einfachen Sätzen, mit konkreten Eigenheiten statt Eigenschaftswörtern, ohne Klischees und Superlative. "
         "Die Figur hat auch eine Schwäche, die wirklich nervt%s. Sie ist erfunden, erwachsen (mindestens 18), und nichts an ihr ist sexuell gemeint.\n")


def _draft(srv, w: db.World, d: dict, cancelled) -> dict:
    def step(text: str):
        if cancelled():
            raise llm.Interrupted
        d["step"] = text
    rng = random.Random(secrets.randbits(32))
    seed = rng.randrange(1 << 30)
    if d["idea"]:
        v, where = guard.each(srv, d["idea"], "Wunsch, wie die Figur sein soll")
        if v.level != "ok" or (v := guard.judge(srv, d["idea"], always=True)).level != "ok":
            raise ValueError(_reject(v.kind, where))
    with w.read() as c:
        me = people.me(c)
        taken = [people.words(r[0])[0] for r in c.execute("SELECT name FROM person WHERE archived = 0")]
    if d["kind"] == "rollenspiel":
        taken += [people.words(x["name"])[0] for x in people.asset("rollen")["figuren"]]
    wish = d["idea"] or "Überrasch mich mit einem Menschen, den man gern kennenlernen würde." if d["kind"] == "alltag" else d["idea"] or "Überrasch mich mit einer Figur, mit der man sofort etwas erleben will."
    letters = ", ".join(rng.sample("ABCDEFGHIJKLMNOPRSTVWY", 4))
    flaw = f" (sagt der Wunsch dazu nichts, dann etwa: {rng.choice(FLAWS)})"
    head = f"WUNSCH: {wish.replace('%', '%%')}\n\n{(_GOOD % flaw).replace('%', '%%')}name: %s. Steht im Wunsch kein Name, fängt er mit einem dieser Buchstaben an: {letters}. Nicht erlaubt: {', '.join(sorted(set(taken)))}.\nalter: eine Zahl ab 18, passend zum Rest.\ngeschlecht: Frau, Mann oder divers, passend zu Name und Beruf.\n"
    step("Denkt sich die Figur aus …")
    f = (_draft_life if d["kind"] == "alltag" else _draft_role)(srv, me, head, rng, seed, step, sorted(set(taken)))
    step("Prüft die Figur …")
    f["alter"] = max(guard.ADULT, min(110, int(f["alter"])))
    f |= {"geschlecht": _SEX[f["geschlecht"]], "stil": d["stil"]}
    try:
        f = tidy(d["kind"], f)
    except ValueError:  # fast immer der Name: Den kann der Nutzer selbst eintragen
        f = tidy(d["kind"], f | {"name": "Neu"}) | {"name": ""}
    with w.read() as c:
        try:
            _free(c, f, None) if f["name"] else None
        except ValueError:
            f["name"] = ""
    return _saved(srv, f)


_KID = re.compile(r"\b(?:als (?:kind|teenager|jugendliche\w*|schüler\w*|mädchen|junge)|kindheit|kindergarten|schulzeit|in der (?:\w+ )?(?:schule|klasse)|kinderzimmer)\b", re.I)
_CRUSH = re.compile(r"verlieb|verknallt|geschwärmt|schwärmte|küss|kuss", re.I)


def _saved(srv, f: dict) -> dict:
    """Was der Prüfer beanstandet, fliegt aus dem Entwurf: einzelne Zeilen still, die Beschreibung selbst mit Meldung."""
    fine = lambda t: guard.each(srv, t, _who(f))[0].level == "ok" and guard.judge(srv, t, always=True).level == "ok"  # noqa: E731
    bad = ValueError("Der Entwurf passt nicht in den Chat. Beschreib die Figur bitte etwas anders.")
    if not all(fine(t) for t in _texts(f)):
        f = _sift(srv, f, fine, bad)
    for k in [k for k in ("wissen", "geheimnisse") if k in f]:
        f[k] = [x for x in f[k] if not (_KID.search(x["text"]) and _CRUSH.search(x["text"]))]
    while any(guard.scan(t).level == "nein" for t in _texts(f)):  # Harmlos für sich („als du 14 warst …“), aber neben „mit Ben zusammen“ schlagen die Listen an: Dann geht der Eintrag
        k = next((k for k in ("geheimnisse", "wissen") if any(_young(x["text"]) for x in f.get(k, []))), None)
        if k is None:
            raise bad
        f[k].remove(next(x for x in f[k] if _young(x["text"])))
    return f


def _sift(srv, f: dict, fine, bad: ValueError) -> dict:
    if not fine(f"{_who(f)}. {f['kurz']}. {f['karte']}"):
        raise bad
    for k in FORM[f["art"]]:
        if k not in ("kurz", "karte") and f.get(k) and not fine(f[k]):
            f[k] = guard.clean(srv, f[k], _who(f))
    if f["art"] == "alltag":
        f |= {k: [x for x in f[k] if fine(x["text"])] for k in ("wissen", "geheimnisse")}
        f["beispiele"] = {s: [x for x in rows if fine(f"Er: {x['er']}\nSie: {x['du']}")] for s, rows in f["beispiele"].items()}
    return f


def _draft_life(srv, me: dict, head: str, rng: random.Random, seed: int, step, taken=()) -> dict:
    name = me["name"]
    q = (f"Entwirf eine Figur für einen Messenger-Chat. {name} schreibt dort mit ihr wie mit einem echten Menschen: Sie lebt heute, hat einen Alltag und eine eigene Meinung.\n" + head % "Vorname, passend zu Alter und Herkunft"
         + f"wohnort: eine echte Stadt oder ein Ort in Deutschland, ohne Zusatz (wenn der Wunsch nichts sagt: {rng.choice(TOWNS)}).\nberuf: ein bis drei Wörter.\n"
         "kurz: Beruf und eine Eigenheit, zusammen höchstens sechs Wörter, ohne Namen und Alter, zum Beispiel „Buchhalterin, trocken“.\n"
         "karte: 70 bis 120 Wörter, an die Figur gerichtet („Du bist …, … Jahre alt, wohnst in … und bist …“). Dann: wie sie mit Leuten umgeht, worüber sie lacht, was sie aufregt, ihre nervige Schwäche, und wie sie ist, wenn es jemandem wirklich schlecht geht. "
         "Nur, was man beim Schreiben merkt. Am Handy gibt es nur Text: keine Sprachnachrichten, Bilder, Links oder Emojis erwähnen, und auch keine Marotten mit Satzzeichen.\n"
         f"kennen: ein oder zwei Sätze, woher sich die Figur und {name} kennen, nur mit „ihr“ und „euch“, ohne „du“ und „ich“, zum Beispiel „Ihr habt euch im Waschsalon kennengelernt, als beide Maschinen gleichzeitig ausfielen.“\n"
         "stufe: fremd (gerade erst kennengelernt), bekannt (seit einigen Wochen) oder vertraut (enge Freunde), so wie der Wunsch es sagt, sonst fremd.\n"
         "rhythmus: tags, nachts (Nachtarbeit) oder frei (Studium, selbstständig, Rente).\n"
         "stimme: wie sie tippt: locker (klein, halbe Sätze), ordentlich (Großschreibung und Punkt), sprunghaft (schnell, viele Gedanken) oder wortkarg.\n"
         "Zahlen von 0 bis 100, deutlich verschieden: humor (macht Witze), durchsetzung (verhandelt, gibt nicht nach), fehler (baut Mist und macht ihn wieder gut), strategie (blufft, verrät nichts), stolz (nachtragend, wenn verletzt), eifersucht.\n" + _LOOK)
    pc = {"type": "integer", "minimum": 0, "maximum": 100}
    a = _ask(srv, q, _obj(name=_str(24), alter={"type": "integer", "minimum": 18, "maximum": 99}, geschlecht={"enum": list(_SEX)}, wohnort=_str(38), beruf=_str(50), kurz=_str(58), karte=_str(1000), kennen=_str(320), stufe={"enum": list(STAGES)},
                          rhythmus={"enum": list(RHYTHM)}, stimme={"enum": list(VOICES)}, **{k: pc for k in TRAITS}, aussehen=_str(320)), 700, seed)
    who = f"FIGUR\n{a['name']}, {a['alter']}, {a['beruf']} in {a['wohnort']}. {a['karte']}"
    step(f"Erfindet {people.genitive(a['name'])} Leben …")
    q = (f"{who}\n\nSchreib auf, was {a['name']} über das eigene Leben weiß, an {a['name']} gerichtet („Du …“). Zu jedem Stichwort ein oder zwei kurze Sätze, höchstens 30 Wörter, mit Namen, Orten und Einzelheiten, die zur Beschreibung passen und sich nicht widersprechen. "
         "Alltäglich und glaubwürdig, gern etwas Komisches. Jedes Stichwort bringt etwas Neues, die auffälligste Eigenheit aus der Beschreibung kommt höchstens einmal vor. Schreib sachlich in ganzen Sätzen mit Punkt am Ende, nicht so, wie die Figur tippt.\n"
         f"Namen anderer Leute fangen mit diesen Buchstaben an, jeder höchstens einmal: {', '.join(rng.sample('ABCDEFGHIJKLMNOPRSTUVWYZ', 7))}. Nicht erlaubt: {', '.join([*taken, me['name'], a['name']])}.\n"
         "Arbeit: wo genau, mit wem, was daran nervt. Wohnung: wie und mit wem. Familie: Eltern und Geschwister mit Namen. Freunde: ein oder zwei mit Namen. Freizeit: was sie wirklich macht. Liebe: der aktuelle Stand. Essen: was geht immer, was nie. Macke: eine schräge Angewohnheit.\n"
         "Traum, Angst, Früher: je ein Satz, den sie niemandem einfach so erzählt. Früher: etwas aus den letzten Jahren, als Erwachsene. Keine Gewalt, nichts Sexuelles.")
    b = _ask(srv, q, _obj(**{k: _str(230) for k in [*TOPICS, *SECRETS]}), 900, seed + 10)
    step(f"Übt, wie {a['name']} schreibt …")
    asked = {s: rng.sample(ASKED[s], 5) for s in ASKED}
    lines, i = [], 0
    for s, rows in asked.items():
        lines.append("Ihr kennt euch kaum:" if s == "fremd" else "Ihr seid eng befreundet:")
        for r in rows:
            i += 1
            lines.append(f"a{i}: {r}")
    q = (f"{who}\nSo tippt {a['name']}: {people.asset('alltag')['stimmen'][a['stimme']]}\n\nSchreib zu jeder Nachricht, was {a['name']} am Handy antwortet. Meistens eine Nachricht, manchmal zwei, jede höchstens 14 Wörter. "
         "Echte getippte Antworten, an denen man genau diese Figur erkennt: die meisten schlicht, nur zwei oder drei mit einer Eigenheit, mal frech. Nur Text: keine Bilder, keine Sprachnachrichten, nichts in Klammern. Höchstens ein Ausrufezeichen am Stück. Keine Emojis, keine Sternchen, keine Rückfrage aus Höflichkeit, kein „Das klingt …“, nicht jedes Mal der Beruf. "
         "Ist jemand gestorben, kein Witz.\n\n" + "\n".join(lines))
    ms = {"type": "array", "items": _str(110), "minItems": 1, "maxItems": 2}
    e = _ask(srv, q, _obj(**{f"a{n + 1}": ms for n in range(i)}), 800, seed + 20, 0.8)
    ex, i = {}, 0
    for s, rows in asked.items():
        ex[s] = []
        for r in rows:
            i += 1
            du = [t for t in (re.sub(r"([!?])\1+", r"\1", chats._clean(str(x)).strip(' "„“')) for x in e[f"a{i}"]) if t and not re.search(r"[*\[\]]", t)]
            if du:
                ex[s].append({"er": r, "du": "\n".join(du)})
    return a | {"merkmale": {k: a[k] for k in TRAITS}, "wissen": [{"thema": k, "text": b[k]} for k in TOPICS], "geheimnisse": [{"thema": k, "text": b[k]} for k in SECRETS], "beispiele": ex}


def _draft_role(srv, me: dict, head: str, rng: random.Random, seed: int, step, taken=()) -> dict:
    name = me["name"]
    q = (f"Entwirf eine Figur für ein Rollenspiel in Textform. {name} spielt sich selbst oder eine eigene Rolle, das Modell spielt die Figur. Jede Zeit und jede Welt ist möglich.\n" + head % "Vor- und Nachname oder Rufname, passend zur Welt"
         + "genre: ein Wort, zum Beispiel Abenteuer, Krimi, Grusel, Komödie, Romantik, Alltag, Fantasy.\nkurz: höchstens acht Wörter, wer das ist, ohne Namen und Alter, zum Beispiel „müder Privatdetektiv in einem Nachtzug, 1931“.\n"
         "karte: 70 bis 120 Wörter in der dritten Person: „Name, Alter, …“, dann Aussehen in einem Satz, was sie kann, wovor sie sich drückt, eine Eigenheit, die man sofort sieht, und ein Widerspruch.\n"
         "redet: ein bis drei kurze Sätze, wie sie spricht. will: ein bis drei Sätze, was sie gerade unbedingt will und was sie verschweigt.\n"
         f"szene: 40 bis 80 Wörter, wo und wann es spielt und was gerade los ist, mit einem Problem, das sofort drängt, und warum {name} dabei ist. {name} wird mit Namen genannt.\n" + _LOOK)
    a = _ask(srv, q, _obj(name=_str(29), alter={"type": "integer", "minimum": 18, "maximum": 110}, geschlecht={"enum": list(_SEX)}, genre=_str(20), kurz=_str(78), karte=_str(1000), redet=_str(320), will=_str(420), szene=_str(800), aussehen=_str(320)), 900, seed)
    step(f"Schreibt, wie es mit {people.short(a['name'])} beginnt …")
    q = (f"FIGUR\n{a['name']}: {a['karte']}\nSo redet die Figur: {a['redet']}\nWas sie will: {a['will']}\n\nSZENE\n{a['szene']}\n\nSchreib den ersten Beitrag dieser Geschichte: 60 bis 110 Wörter, Präsens, {people.short(a['name'])} in der dritten Person, {name} wird mit „du“ angesprochen. "
         f"Handlung ist normaler Text, Gesprochenes steht in „…“. Fang mitten im Geschehen an, mit etwas Konkretem, das man sieht oder hört. Du schreibst nie, was {name} sagt, tut, denkt oder fühlt. Hör auf, wenn {name} an der Reihe ist.")
    b = _ask(srv, q, _obj(anfang=_str(1100)), 420, seed + 10, 0.85)
    return a | {"redselig": 50, "anfang": _quotes(b["anfang"].strip()), "redet": _quotes(a["redet"])}


def _quotes(t: str) -> str:
    """Gerade und gemischte Anführungszeichen paarweise zu „…“ machen."""
    on = False

    def turn_(_m):
        nonlocal on
        on = not on
        return "„" if on else "“"
    return re.sub(r'["“”„»«]', turn_, t) + ("“" if on else "")


# ------------------------------------------------------------------ speichern
def _day(born: str | None, age: int, rng: random.Random, today: date) -> str:
    """Neues Alter, aber der Geburtstag bleibt."""
    if not born:
        return people._born(rng, age, today)
    b = date.fromisoformat(born)
    b = b.replace(day=min(b.day, 28)) if (b.month, b.day) == (2, 29) else b
    return b.replace(year=today.year - age - ((today.month, today.day) < (b.month, b.day))).isoformat()


def _renewed(f: dict, old: dict) -> dict:
    """Wurden Alter oder Name nur im Feld geändert, zieht der Anfang der Beschreibung mit."""
    was, first, now = old["card"].get("alter") or old["tok"]["alter"], people.words(old["name"])[0], people.words(f["name"])[0]
    f = dict(f)
    for k in ("karte", "aussehen"):
        head, rest = f[k][:80], f[k][80:]
        if was != f["alter"] and not re.search(rf"\b{f['alter']}\b", head):
            head = re.sub(rf"\b{was}\b", str(f["alter"]), head, count=1)
        if first != now and now not in head:
            head = re.sub(rf"\b{re.escape(first)}\b", now, head, count=1)
        f[k] = head + rest
    return f


def _store(w: db.World, f: dict, pid: int | None) -> tuple[int, str | None]:
    """Rückgabe: Nummer der Figur und (im Alltag) ihr Chat."""
    with w.write() as c:
        _free(c, f, pid)
        me, n, rng = people.me(c), clock.now(c), random.Random(secrets.randbits(32))
        today, new = clock.local(n).date(), pid is None
        if not new:
            f = _renewed(f, _own(c, pid))
        card = _card(f, me["name"])
        if new:
            pid = db.insert(c, "person", kind="figur", name=f["name"], born=people._born(rng, f["alter"], today), card=card, origin={"eigene": 1}, created=int(clock.real()))
        else:
            old = _own(c, pid)
            card["stufe"] = old["card"].get("stufe", card.get("stufe"))  # wie nah ihr euch seid, ergibt sich inzwischen aus dem Chat
            if f["art"] == "rollenspiel":
                card.pop("stufe")
            c.execute("UPDATE person SET name = ?, born = ?, card = ? WHERE id = ?", (f["name"], old["born"] if old["tok"]["alter"] == f["alter"] else _day(old["born"], f["alter"], rng, today), json.dumps(card, ensure_ascii=False), pid))
        if f["art"] == "rollenspiel":
            return pid, None
        c.execute("DELETE FROM trait WHERE person = ?", (pid,))
        c.execute("DELETE FROM knowledge WHERE owner = ?1 AND about = ?1 AND via = 'vorlage' AND kind IN ('eigen', 'geheimnis')", (pid,))
        for k, v in f["merkmale"].items():
            db.insert(c, "trait", person=pid, key=k, value=v)
        for kind, rows in (("eigen", f["wissen"]), ("geheimnis", f["geheimnisse"])):
            for x in rows:
                db.insert(c, "knowledge", owner=pid, about=pid, kind=kind, slot=_slot(x["thema"]), text=_named(x["text"], me["name"]), via="vorlage", hidden=int(kind == "geheimnis"), w_at=n)
        if not new:
            c.execute("UPDATE event SET text = ?1 WHERE kind = 'kennenlernen' AND id IN (SELECT event FROM perception WHERE person = ?2)", (f["kennen"], pid))
            c.execute("UPDATE perception SET text = ?1 WHERE person = ?2 AND event IN (SELECT id FROM event WHERE kind = 'kennenlernen')", (f["kennen"], pid))
            chat = next((r[0] for r in _single(c, pid)), None)
            every = [r[0] for r in c.execute("SELECT chat FROM chat_member WHERE person = ?", (pid,))]
            c.executemany("UPDATE chat SET rev = rev + 1 WHERE id = ? AND turn IS NULL", [(i,) for i in every])
        else:
            days, trust = STAGES[f["stufe"]]
            met = n - days * 86400
            e = db.insert(c, "event", w_at=met, kind="kennenlernen", text=f["kennen"])
            db.insert(c, "perception", event=e, person=pid, source="selbst", text=f["kennen"], w_at=met)
            db.insert(c, "relation", a=pid, b=me["id"], stage=f["stufe"], trust=trust, w_since=met, w_changed=n)
            chat = db.insert(c, "chat", kind="einzel", created=int(clock.real()))
            every = [chat]
            for p in (me["id"], pid):
                db.insert(c, "chat_member", chat=chat, person=p)
            world.advance(c, n)
    for i in every:
        chats.changed(w.id, i)
    return pid, chats.key(w.id, chat) if chat else None


def _single(c, pid: int) -> list:
    return c.execute("SELECT ch.id FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'einzel' AND ch.archived = 0", (pid,)).fetchall()


def remove(kind: str, pid: int) -> bool:
    """Eigene Figur endgültig löschen: im Alltag samt Chat und allem, was sie weiß, im Rollenspiel samt den Geschichten zu zweit. False: Der Rest verschwindet, sobald es geht."""
    w, stop = _world(kind), []
    with w.write() as c:
        _own(c, pid)
        crowd = [r[0] for r in c.execute("SELECT ch.id FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'gruppe' AND ch.archived = 0", (pid,))]
        if crowd:
            raise ValueError("Diese Figur ist noch in einer " + ("Gruppe. Nimm sie dort zuerst heraus, oder lösche die Gruppe." if kind == "alltag" else "Geschichte mit anderen. Lösche die zuerst."))
        if c.execute("SELECT 1 FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'gruppe' AND ch.archived = 2 AND json_extract(ch.settings, '$.treffen.ende') IS NULL", (pid,)).fetchone():
            raise ValueError("Diese Figur ist gerade bei einem Treffen mit der Gruppe. Beende es zuerst, oder brich es ab.")
        gone = [r[0] for r in c.execute("SELECT ch.id FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE m.person = ? AND ch.kind = 'einzel'", (pid,))]
        for i in gone:
            stop.append(chats._turn(c, i))
            c.execute("UPDATE chat SET turn = NULL, rev = rev + 1, archived = 1 WHERE id = ?", (i,))
        c.execute("DELETE FROM event WHERE id IN (SELECT event FROM perception WHERE person = ?) AND id NOT IN (SELECT event FROM perception WHERE person != ?)", (pid, pid))
        for table, where in (("perception", "person = ?1"), ("knowledge", "owner = ?1 OR about = ?1"), ("trait", "person = ?1"), ("state", "person = ?1"), ("plan", "person = ?1"), ("impulse", "person = ?1"),
                             ("relation", "a = ?1 OR b = ?1"), ("relation_log", "a = ?1 OR b = ?1")):
            c.execute(f"DELETE FROM {table} WHERE {where}", (pid,))
        c.execute("UPDATE person SET archived = 1, card = ?, picture = NULL WHERE id = ?", (json.dumps({"eigene": 1, "kurz": "", "karte": ""}), pid))  # Der Name bleibt, falls sie in einer Gruppe geschrieben hat
        db.set_meta(c, "purge", db.meta(c, "purge") or {"files": []})  # auch ohne Chat: Die Karte steht noch in den Sicherungen
        photo.forget(c, pid)
    for t in stop:
        chats._stop_job(t)
    try:
        photo.wipe(w)
        w.drop_chat(*gone)
        w.purge(0)
        return True
    except (RuntimeError, OSError, sqlite3.Error) as e:  # steht in der Welt vermerkt, der Taktgeber macht weiter
        print("[Chat] Figur löschen:", e)
        return False


# ------------------------------------------------------------------ Datei zum Weitergeben
def for_file(kind: str, form: dict, out: bool) -> dict:
    """out: In der Datei steht statt des Nutzers sein Platzhalter. Sonst eingelesen: Dort steht dann, wer die Datei öffnet."""
    with _world(kind).read() as c:
        name = people.me(c)["name"]
    if not isinstance(form, dict):
        raise ValueError("Das ist keine Figur aus WAI Studio.")
    tok = {"me": name, "mes": people.genitive(name)}
    tok |= {f"{k}_klein": v.lower() for k, v in tok.items()}

    def each(x):
        if isinstance(x, str):
            return _hidden(x, name) if out else people.fill(x, tok)
        return [each(y) for y in x] if isinstance(x, list) else {k: each(y) for k, y in x.items()} if isinstance(x, dict) else x
    return {k: each(v) if k in FORM[kind] or k in ("wissen", "geheimnisse", "beispiele") else v for k, v in form.items()}
