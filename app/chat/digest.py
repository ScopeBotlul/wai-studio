"""Nach ein paar ruhigen Minuten: aus dem Gespräch merken, was wichtig war, und Altes zusammenfassen.

Das Modell nennt nur Beobachtungen mit wörtlichem Zitat, je Person und Thema in einer eigenen kurzen Frage. Die alten Notizen
sieht es dabei nicht (sonst schreibt es sie ab). Eine letzte Frage vergleicht die neuen Sätze mit ihnen und sortiert Witze und
Missverständnisse aus. Der Code prüft jedes Zitat und entscheidet, was daraus wird."""
from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import SequenceMatcher

from . import check, clock, db, guard, jobs, mind, people, turn
from .turn import MODEL

CHUNK = 30            # so viele Nachrichten auf einmal, sonst übersieht das Modell zu viel
COMPRESS = 5600       # ab so vielen Tokens Verlauf wird die ältere Hälfte zusammengefasst
SECTION = 3500        # … aber höchstens so viel auf einmal
LEAST = 1000          # weniger lohnt keine Zusammenfassung
MERGE = 900           # ab so vielen Tokens werden Zusammenfassungen zu einer
# Steckbrief: Feld → was hineingehört. Leere Felder zwingen das Modell, an alles zu denken.
FORM = {"beruf": "Arbeit, Ausbildung oder Studium", "alter": "Alter in Jahren", "geburtstag": "Tag des Geburtstags", "wohnort": "wo {x} wohnt", "familie": "Angehörige: Name, wo sie leben, wie es ihnen geht",
        "freunde": "Freunde und wichtige Leute", "haustier": "Tiere mit Art, Name, Alter", "hobby": "was {x} in der Freizeit macht, lernt oder früher gemacht hat", "vorliebe": "was {x} mag, Lieblingsdinge",
        "abneigung": "was {x} nicht mag, nicht kann oder fürchtet", "gesundheit": "Krankheiten, Allergien, Verletzungen", "besitz": "Fahrzeug, Instrument, etwas Besonderes, das {x} gehört",
        "vorhaben": "Pläne mit Wochentag oder Datum, aber nichts mit {y}", "erlebnis": "ein großes Ereignis, an das man sich nach Monaten noch erinnert"}
_NOW = re.compile(r"\b(?:gerade|jetzt|heute|momentan|im moment|wieder zu ?hause|gerne? nach hause)\b", re.I)  # Augenblicke sind keine Tatsachen
_LEARN = re.compile(r"\b(?:lern|studier|übt\b|mach\w* \w+ (?:ausbildung|führerschein|kurs))", re.I)  # „lernt gerade Gitarre“ gilt länger
_BORN = re.compile(r"\b([0-3]?\d)\. ?(?:(" + "|".join(m[:3].lower() for m in clock.MONTHS) + r")[a-zä]*|(1[0-2]|0?[1-9])\.)", re.I)
_OTHERS = re.compile(r"\b(?:mutter|mama|mutti|vater|papa|schwester|bruder|oma|opa|freund\w*|kolleg\w*|kater|katze|hund|sohn|tochter|sie|er|ihr\w*|sein\w*|du|dein\w*)\b|\?", re.I)
_GONE = re.compile(r"\b(?:kein\w*|nicht|nie)\b.*\bmehr\b|\b(?:verkauft|gestorben|gekündigt|getrennt|aufgehört)\b", re.I)
SINGLE = ("alter", "geburtstag", "wohnort")  # davon gibt es immer nur eine Angabe, die neue löst die alte ab
# Stufe → (Tage seit dem Kennenlernen, aktive Tage, Nachrichten, Vertrauen), alles muss erreicht sein
NEXT = {"bekannt": (3, 3, 60, 30), "vertraut": (14, 8, 300, 50), "eng": (45, 25, 1000, 70)}
WEEK = 7 * 86400
_ANGRY = ("genervt", "gekränkt", "wütend")
_str = lambda n: {"type": "string", "maxLength": n}  # noqa: E731


def _obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_line = {"type": "integer", "minimum": 0}
_ITEM = _obj(zitat=_str(140), satz=_str(140))
_FORM = _obj(**{k: {"type": "array", "maxItems": 1 if k in SINGLE else 3, "items": _ITEM} for k in FORM})
_KINDS = ("ernst gemeint", "Witz oder Bluff", "nur gefragt oder vermutet", "steht so nicht da", "schon vorbei", "nur in diesem Moment")
_VET = _obj(art={"type": "string", "enum": list(_KINDS)}, urteil={"type": "string", "enum": ["neu", "steht schon da", "widerspricht"]}, nummer=_line)
_KEYS = {True: ("weiter offen", "beigelegt", "kein Thema"), False: ("keiner", "offen")}  # „beigelegt“ geht nur, wenn vorher Streit war


def _bond(row: bool) -> dict:
    return _obj(treffen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), was=_str(80), tag=_str(10), uhrzeit=_str(5), ort=_str(60), stand={"type": "string", "enum": ["ausgemacht", "nur vorgeschlagen", "abgesagt"]},
                                                                    satz=_str(160))},
             versprochen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             nachfragen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             erledigt={"type": "array", "maxItems": 5, "items": _obj(nummer=_line, zitat=_str(160))},
             gefühl=_obj(grund=_str(140), wie={"type": "string", "enum": ["nichts Besonderes", *mind.FEELINGS]}, stärke={"type": "integer", "minimum": 1, "maximum": 3}, zeile=_line),
             streit=_obj(worum=_str(140), stand={"type": "string", "enum": list(_KEYS[row])}, zeile=_line),
             vertrauen=_obj(grund=_str(140), stand={"type": "string", "enum": ["gesunken", "gleich", "gestiegen"]}, zeile=_line))


def _norm(t: str) -> str:
    return re.sub(r"[^a-zäöüß0-9]+", " ", t.lower()).strip()


def _proof(quote: str, ms: list[dict], sender: int | None, nr: int = 0) -> dict | None:
    """Die neue Nachricht, in der das Zitat wirklich so steht (zuerst in der genannten Zeile), oder None."""
    parts = [_norm(p) for p in re.split(r"\[?(?:\.\.\.|…)\]?", quote) if _norm(p)]
    if len(parts) > 1:  # „oma im krankenhaus […] schlaganfall“: jeder Teil muss irgendwo stehen
        found = [_proof(p, ms, sender, nr) for p in parts]
        return found[-1] if all(found) else None
    q = parts[0] if parts else ""
    if len(q) < 2:
        return None
    ok = [m for m in ms if m["kind"] == "text" and (sender is None or m["sender"] == sender) and q in _norm(m["text"]) and m["extra"].get("schutz") not in ("sexuell", "minderjährig")]
    return next((m for m in ok if m["nr"] == nr), ok[-1] if ok else None)


def _allowed(srv, d) -> set[str]:
    """Alle Texte der Auswertung, die benutzt werden dürfen. Mehrdeutiges („… ist vier Jahre alt“) entscheidet das Modell."""
    if isinstance(d, str):
        return {d} if guard.judge(srv, d).level == "ok" else set()
    return set().union(*(_allowed(srv, v) for v in (d.values() if isinstance(d, dict) else d if isinstance(d, list) else [])), set())


def _texts(d: dict) -> dict:
    """Was davon gespeichert werden könnte (die Rohfassung des Steckbriefs nicht mehr)"""
    return {k: v for k, v in d.items() if k not in ("fakten", "neu")} | {"neu": [[f["text"], f["quote"]] for f in d["neu"]]}


def _json(srv, q: str, schema: dict, n: int) -> dict | None:
    """Wird die Antwort zu lang und bricht ab, hilft meistens ein zweiter Versuch mit anderem Zufall."""
    ms = [{"role": "user", "content": q}]
    return srv.ask_json(ms, schema, n=n, temp=0, seed=1) or srv.ask_json(ms, schema, n=n, temp=0.4, seed=2)


def _ask(srv, x: dict) -> dict:
    """Je Person ein Steckbrief, dann das Verhältnis der beiden. Der Chat steht immer am Anfang, das Modell liest ihn nur einmal."""
    me, name = x["me"]["name"], x["fig"]["name"]
    lines, last = [], None
    for m in x["ms"]:
        if gap := clock.gap(last, m["w_at"]):
            lines.append(gap)
        last = m["w_at"]
        t = "(liest und antwortet nicht)" if m["kind"] == "gelesen" else (mind.shown(m, me) or "(entfernt)") if m["sender"] == x["me"]["id"] else m["text"]
        lines.append(f"{'~' if m['id'] <= x['digested'] else m['nr']} {me if m['sender'] == x['me']['id'] else name}: {t}")
    first = clock.local(last).date()
    days = ", ".join(f"{('heute ' if not i else 'morgen ' if i == 1 else '') + clock.DAYS[(first + timedelta(i)).weekday()]} {first + timedelta(i)}" for i in range(9))
    head = (f"Messenger-Chat zwischen {me} und {name}. Zeilen mit ~ sind schon ausgewertet und nur für den Zusammenhang da.\n\n" + "\n".join(lines)
            + f"\n\nEnde des Chats: {clock.long_label(last)}. Kalender: {days}.\n\n")
    forms = {}
    for p, other in ((me, name), (name, me)):
        fields = "\n".join(f"{k}: " + people.fill(v, {"x": p, "y": other}) for k, v in FORM.items())
        q = (f"{head}Fülle einen Steckbrief über {p} aus, nur mit dem, was {p} hier selbst über das eigene Leben schreibt. Die meisten Felder bleiben leer.\n\n{fields}\n\n"
             f"zitat: die entscheidenden Wörter aus einer Nachricht von {p}, genau abgeschrieben.\n"
             f"satz: ein vollständiger deutscher Satz mit dem Namen {p}, der auch in einem Monat noch stimmt und alles Zusammengehörige enthält, zum Beispiel „{people.genitive(p)} Katze heißt Mimi und ist drei.“ "
             "Statt „morgen“ oder „nächste Woche“ steht dort der Tag aus dem Kalender.\n"
             f"Nicht aufschreiben: was gerade eben ist, Kleinigkeiten des Tages, Witze, Bluffs, Übertreibungen, Vermutungen, Fragen und was {me} und {name} miteinander machen.")
        forms[p] = _json(srv, q, _FORM, 1300) or {}
    open_ = "\n".join(f"[{f['id']}] {f['text']}" for f in x["open"]) or "(nichts)"
    plans = "\n".join(f"- {p['title']} ({clock.long_label(p['w_start'])}, {'ausgemacht' if p['status'] == 'angenommen' else 'nur vorgeschlagen'})" for p in x["plans"]) or "(keine)"
    row = x["conflict"]
    q = (f"{head}Notiere, was zwischen {me} und {name} offen ist und wie es steht. Meistens ist alles normal und die Listen sind leer.\n\nBISHER OFFEN\n{open_}\n\nBISHER VERABREDET\n{plans}\n\n"
         + (f"OFFENER STREIT VON VORHER\n{row}\n\n" if row else "") +
         "treffen: nur, was in diesem Chat neu verabredet, verschoben oder abgesagt wird. Freut sich nur jemand auf ein Treffen, das schon verabredet ist, bleibt die Liste leer. was: Kaffee, Kino … "
         "tag: Datum JJJJ-MM-TT, wenn es sich ergibt, sonst leer. uhrzeit: HH:MM am 24-Stunden-Tag, sonst leer. Es gilt der letzte Vorschlag. "
         "stand: „ausgemacht“ nur, wenn der andere genau diesem Tag und dieser Uhrzeit zugestimmt hat, sonst „nur vorgeschlagen“. "
         f"satz: zum Beispiel „{me} und {name} treffen sich am Freitag um 18 Uhr im Park.“\n"
         "versprochen: was einer dem anderen fest zugesagt hat, schuldet oder gewettet hat und noch aussteht. satz: ein kurzer Satz mit beiden Namen.\n"
         f"nachfragen: Wichtiges in {people.genitive(me)} Leben, das noch nicht ausgestanden ist und nach dem {name} in ein paar Tagen von selbst fragen würde (Krankheit, Prüfung, Umzug). "
         "satz: ein kurzer Satz mit Namen, was noch offen ist, mit Wochentag oder Datum statt „morgen“.\n"
         "zitat ist überall: die entscheidenden Wörter aus einer Nachricht, genau abgeschrieben.\n"
         "erledigt: Nummern aus BISHER OFFEN, die laut Chat eingelöst, abgesagt oder durch etwas Neues ersetzt sind, mit dem Zitat, das es zeigt. Was noch bevorsteht, ist nicht erledigt.\n"
         f"gefühl: wie es {name} am Ende des Chats geht. grund: ein kurzer Satz mit Namen, was passiert ist. wie: „nichts Besonderes“ bei normalem Geplänkel und Necken; besorgt, wenn {me} Kummer hat.\n"
         + (f"streit: worum: ein kurzer Satz mit Namen, worum es geht. stand: „beigelegt“ nur, wenn sie sich in diesem Chat ausgesprochen oder vertragen haben; „kein Thema“, wenn der Streit hier gar nicht vorkommt; sonst „weiter offen“.\n" if row else
            f"streit: worum: ein kurzer Satz mit Namen, sonst leer. stand: „offen“ nur, wenn {me} {name} ernsthaft verletzt oder belogen hat und das am Ende nicht geklärt ist, sonst „keiner“. Necken, Handeln, ein schlechter Witz oder eine abgewimmelte Bemerkung ist kein Streit.\n") +
         f"vertrauen: grund: ein kurzer Satz mit Namen, sonst leer. stand: „gestiegen“, wenn {me} {name} etwas Persönliches anvertraut oder geholfen hat; „gesunken“, wenn {me} gelogen oder {name} im Stich gelassen hat; sonst „gleich“.\n"
         "zeile: Nummer der Nachricht, auf die es ankommt.")
    bond = _json(srv, q, _bond(bool(row)), 900) or {"treffen": [], "versprochen": [], "nachfragen": [], "erledigt": [], "gefühl": {"grund": "", "wie": "nichts Besonderes", "stärke": 1, "zeile": 0},
                                         "streit": {"worum": "", "stand": "kein Thema" if row else "keiner", "zeile": 0}, "vertrauen": {"grund": "", "stand": "gleich", "zeile": 0}}
    d = {"fakten": forms} | bond
    return d | {"neu": _vet(srv, x, _candidates(x, d), d["streit"]["worum"] if d["streit"]["stand"] in ("offen", "weiter offen") else "")}


def _candidates(x: dict, d: dict) -> list[dict]:
    """Sätze, die zum Merken infrage kommen: mit echtem Zitat der richtigen Person und ohne Augenblicke."""
    me, fig, out = x["me"], x["fig"], []
    for person, form in d["fakten"].items():
        about = me["id"] if person == me["name"] else fig["id"]
        other = re.compile(rf"\b{re.escape(fig['name'] if about == me['id'] else me['name'])}s?\b", re.I)  # „Toms Freundin heißt Mara“: Das Verhältnis der beiden steht woanders
        for area, items in form.items():
            if about == fig["id"] and area in (*SINGLE, "beruf"):
                continue  # ihren Beruf und ihr Alter kennt die Figur aus ihrer Karte
            for f in items:
                m = _proof(f["zitat"], x["new"], about)
                if m and person in f["satz"] and not other.search(f["satz"]) and (area in ("vorhaben", "erlebnis", "familie", "gesundheit") or not _NOW.search(f["satz"]) or _LEARN.search(f["satz"])) and not (about == fig["id"] and _borrowed(x, f["satz"], m)):
                    out.append({"kind": "fakt" if about == me["id"] else "eigen", "slot": area, "about": about, "text": f["satz"], "quote": f["zitat"], "m": m})
    if not any(c["slot"] == "geburtstag" and c["about"] == me["id"] for c in out):
        out += _birthday(x)
    for f in d["versprochen"] + d["nachfragen"]:
        m = _proof(f["zitat"], x["new"], None)
        if m and me["name"] in f["satz"]:
            out.append({"kind": "faden", "slot": "", "about": me["id"], "text": f["satz"], "quote": f["zitat"], "m": m})
    out = [c for i, c in enumerate(out) if not any(_same(c["text"], o["text"]) for o in out[:i])]
    says = lambda c: {t for t in check.topics(c["text"]) if t not in ("besitzt", "gehört")}  # noqa: E731 – „Tom hat eine Allergie“ neben „… gegen Haselnüsse“ ist überflüssig
    return [c for c in out if not any(o is not c and o["about"] == c["about"] and o["kind"] == c["kind"] != "faden" and says(c) < says(o) and _exact(c["text"]) == _exact(o["text"]) for o in out)]


def _borrowed(x: dict, text: str, m: dict) -> bool:
    """Steht ein Wort des Satzes nur anderswo im Chat, hat das Modell zwei Themen vermischt („Ananas mit zu viel Salz“)."""
    k = next(i for i, r in enumerate(x["ms"]) if r["id"] == m["id"])
    lo, hi = k, k + 1
    while lo and x["ms"][lo - 1]["sender"] == m["sender"]:
        lo -= 1
    while hi < len(x["ms"]) and x["ms"][hi]["sender"] == m["sender"]:
        hi += 1
    stem = lambda rows: {t[:5] for r in rows if r["kind"] == "text" for t in check.topics(r["text"])}  # noqa: E731
    near, far = stem(x["ms"][max(0, lo - 1):hi]), stem(x["ms"][:max(0, lo - 1)] + x["ms"][hi:])
    return any(t[:5] in far - near for t in check.topics(text) - check.topics(x["me"]["name"] + " " + x["fig"]["name"]))


def _birthday(x: dict) -> list[dict]:
    """„ich am 3. oktober“ übersieht das Modell gern, dabei ist kaum etwas wichtiger."""
    me = x["me"]
    for k, m in enumerate(x["ms"]):
        d = _BORN.search(m["text"]) if m["kind"] == "text" and m["sender"] == me["id"] and m in x["new"] else None
        if not d or _OTHERS.search(m["text"]) or m["extra"].get("schutz") in ("sexuell", "minderjährig"):
            continue
        if not re.search(r"geburtstag|geboren", " ".join(r["text"] for r in x["ms"][max(0, k - 3):k + 1]), re.I) or not (re.search(r"\b(?:ich|mein\w*)\b", m["text"], re.I) or len(m["text"].split()) < 5):
            continue
        month = int(d[3]) if d[3] else [n[:3].lower() for n in clock.MONTHS].index(d[2].lower()) + 1
        return [{"kind": "fakt", "slot": "geburtstag", "about": me["id"], "text": f"{me['name']} hat am {int(d[1])}. {clock.MONTHS[month - 1]} Geburtstag.", "quote": d[0], "m": m}]
    return []


def _exact(t: str) -> tuple:
    """Zahlen und Verneinung: Unterscheiden sich zwei ähnliche Sätze nur darin, sagen sie trotzdem etwas anderes."""
    return tuple(re.findall(r"\d+|\b(?:eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn)\b", t.lower())), bool(re.search(r"\b(?:kein\w*|nicht|nie|nichts|ohne)\b", t.lower()))


def _alike(a: str, b: str) -> bool:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio() > 0.82


def _same(a: str, b: str) -> bool:
    return _alike(a, b) and _exact(a) == _exact(b)


def _vet(srv, x: dict, cand: list[dict], row: str = "") -> list[dict]:
    """Die neuen Sätze noch einmal einzeln ansehen: Stimmt der Satz, und steht er schon in den Notizen? Setzt „swap“ (Nummer der alten Notiz)."""
    if not cand:
        return []
    me, name, by = x["me"]["name"], x["fig"]["name"], {m["id"]: i for i, m in enumerate(x["ms"])}
    notes = [(None, t) for t in x["own"]] + [(f["id"], f["text"]) for f in x["known"] + x["open"]]
    items = []
    for i, c in enumerate(cand):
        m, k = c["m"], by[c["m"]["id"]]
        said = []
        for r in x["ms"][max(0, k - 2):k + 2]:
            t = (mind.shown(r, me) if r["sender"] == x["me"]["id"] else r["text"]) if r["kind"] == "text" else ""
            if t and (r["id"] <= m["id"] or r["sender"] == m["sender"]):  # was davor stand und wie es bei derselben Person weitergeht
                said.append(f"{me if r['sender'] == x['me']['id'] else name}: „{t}“")
        items.append(f"{i + 1}) {c['text']}\n   Stelle im Chat: {' – '.join(said)}")
    q = (f"Aus einem Messenger-Chat zwischen {me} und {name} sind neue Notizen entstanden. Prüfe jede einzeln.\n\nALTE NOTIZEN\n" + ("\n".join(f"[{i + 1}] {t}" for i, (_, t) in enumerate(notes)) or "(keine)")
         + "\n\nNEUE NOTIZEN\n" + "\n".join(items) + "\n\n"
         + (f"Sicher ist: {row} Was davon gelogen war, steht so nicht da.\n\n" if row else "") +
         "art: „ernst gemeint“ ist der Normalfall, auch bei ungewöhnlichen Namen, Hobbys und Ängsten und bei Dingen, die locker oder lustig erzählt werden. „Witz oder Bluff“ nur, wenn die Aussage selbst offensichtlich nicht wahr sein soll. "
         "„steht so nicht da“, wenn die Notiz etwas hinzudichtet oder Personen oder Themen verwechselt. „schon vorbei“, wenn sie etwas als bevorstehend hinstellt, das schon war. „nur in diesem Moment“, wenn es morgen nicht mehr stimmt.\n"
         "urteil: „steht schon da“, wenn eine alte Notiz dasselbe sagt und die neue nichts hinzufügt; „widerspricht“, wenn die alte Notiz dadurch nicht mehr stimmt; sonst „neu“.\n"
         "nummer: Nummer dieser alten Notiz in eckigen Klammern, bei „neu“ 0.")
    ks = [str(i + 1) for i in range(len(cand))]
    d = _json(srv, q, _obj(**{k: _VET for k in ks}), 60 + 45 * len(ks)) or {}
    out = []
    for k, c in zip(ks, cand):
        v = d.get(k) or {"art": _KINDS[0], "urteil": "neu", "nummer": 0}
        if v["art"] != _KINDS[0]:
            continue
        mine = [f for f in x["known"] + x["open"] if f["kind"] in {"faden": ("faden",), "eigen": ("eigen",)}.get(c["kind"], ("fakt", "glaube"))]
        if any(_same(c["text"], t) for _, t in notes):
            continue
        old = notes[v["nummer"] - 1] if 0 < v["nummer"] <= len(notes) else None
        if old and v["urteil"] == "steht schon da" and _exact(old[1])[1] == _exact(c["text"])[1]:
            continue
        ids = {f["id"] for f in mine}
        swap = old[0] if old and v["urteil"] == "widerspricht" and old[0] in ids else None
        if swap is None:  # fast derselbe Satz mit anderer Zahl oder Verneinung, oder der alte steckt ganz im neuen
            new = check.topics(c["text"])
            swap = next((f["id"] for f in mine if _alike(f["text"], c["text"]) or (f["slot"] == c["slot"] and len(check.topics(f["text"])) > 1 and check.topics(f["text"]) < new)
                         or (f["slot"] == c["slot"] and _GONE.search(c["text"]) and not _GONE.search(f["text"]) and (check.topics(f["text"]) & new) - check.topics(me + " " + people.genitive(me) + " " + name))), None)
        out.append(c | {"swap": swap})
    return out


def _load(w: db.World, chat: int) -> dict | None:
    with w.read() as c:
        ch, me = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), people.me(c)
        who = c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchone()[0]
        ms = [m for m in mind.rows(c, chat, ch["digested"]) if m["kind"] in ("text", "gelesen")][:CHUNK]
        if not ms:
            return None
        ctx = [m for m in mind.rows(c, chat, 0, ch["digested"]) if m["kind"] in ("text", "gelesen")][-6:] if ch["digested"] else []
        for i, m in enumerate(ms):
            m["nr"] = i + 1
        fig = people.figure(c, who)
        known = mind.facts_about(c, who, me["id"])[-40:] + mind.own_claims(c, who)[-20:]
        own = [people.fill(fig["card"]["kurz"], fig["tok"])] + [people.fill(r["text"], me["tok"] | fig["tok"]) for r in
                                                               c.execute("SELECT text FROM knowledge WHERE owner = ? AND about = ? AND kind = 'eigen' AND via = 'vorlage'", (who, who))]
        return {"conflict": people.relation(c, who, me["id"])["conflict"], "own": own, "chat": chat, "me": me, "fig": fig, "ms": ctx + ms, "new": ms, "digested": ch["digested"], "upto": ms[-1]["id"], "known": known, "open": mind.open_threads(c, who, me["id"]),
                "plans": mind.plans(c, chat, who, clock.now(c))}


def _store(w: db.World, x: dict, d: dict, allowed: set[str]):
    def _clean(*texts: str) -> bool:
        return all(t in allowed for t in texts)
    me, fig, n_new = x["me"], x["fig"], {m["nr"]: m for m in x["new"]}
    who, uid = fig["id"], me["id"]
    open_ids = {f["id"] for f in x["open"]}
    with w.write() as c:
        n = clock.now(c)
        for f in d["neu"]:
            if not _clean(f["text"], f["quote"]):
                continue
            if f["swap"]:
                c.execute("UPDATE knowledge SET status = 'korrigiert', w_until = ? WHERE id = ? AND owner = ? AND via != 'vorlage'", (n, f["swap"], who))
            if f["slot"] in SINGLE:
                c.execute("UPDATE knowledge SET status = 'korrigiert', w_until = ? WHERE owner = ? AND about = ? AND slot = ? AND via != 'vorlage' AND status != 'korrigiert'", (n, who, f["about"], f["slot"]))
            faden = f["kind"] == "faden"
            db.derived(c, "knowledge", [f["m"]["id"]], owner=who, about=f["about"], kind=f["kind"], slot=f["slot"], text=f["text"], status="offen" if faden else "bestätigt",
                       via="selbst" if f["kind"] == "eigen" else "gelesen", quote=f["quote"], w_at=f["m"]["w_at"], w_until=n + 21 * 86400 if faden or f["slot"] == "vorhaben" else None)
        for e in d["erledigt"]:
            if e["nummer"] in open_ids and _proof(e["zitat"], x["new"], None):
                c.execute("UPDATE knowledge SET status = 'erledigt', w_until = ? WHERE id = ?", (n, e["nummer"]))
        _meetings(c, x, [f for f in d["treffen"] if _clean(f["satz"], f["zitat"], f["was"], f["ort"])], n)
        g, last = d["gefühl"], x["new"][-1]
        if g["wie"] == "genervt" and d["streit"]["stand"] not in ("offen", "weiter offen"):
            g = g | {"stärke": 1}  # Necken wirkt nicht bis zum Abend nach
        src = [(n_new.get(g["zeile"]) or last)["id"]]
        if g["wie"] in mind.FEELINGS and _clean(g["grund"]):
            c.execute("UPDATE state SET w_until = ? WHERE person = ? AND kind = 'gefühl' AND (w_until IS NULL OR w_until > ?)", (n, who, n))  # das neue löst das alte ab
            db.derived(c, "state", src, person=who, kind="gefühl", text=g["wie"], strength=g["stärke"], cause=g["grund"], w_at=last["w_at"],
                       w_until=last["w_at"] + {1: 3, 2: 12, 3: 36}[g["stärke"]] * 3600)
        _relation(c, x, d, n_new, n, _clean)
        c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (x["upto"], x["chat"]))


def _meetings(c, x: dict, items: list[dict], n: int):
    """Verabredungen der beiden. Eine neue löst die alte ab, wenn es um denselben Tag oder dieselbe Sache geht; wird sie nur
    noch einmal erwähnt, bleibt sie, wie sie ist."""
    who, old = x["fig"]["id"], list(x["plans"])

    def drop(p: dict):
        c.execute("UPDATE plan SET status = 'abgelehnt' WHERE id = ?", (p["id"],))
        old.remove(p)
    for f in sorted(items, key=lambda f: f["stand"] != "abgesagt"):  # Absagen zuerst: Sie gelten nur für schon Verabredetes
        m = _proof(f["zitat"], x["new"], None)
        if not m:
            continue
        try:
            day = date.fromisoformat(f["tag"])
        except ValueError:
            day = None
        try:
            start = clock.stamp(day, *map(int, f["uhrzeit"].split(":"))) if day and f["uhrzeit"] else 0
        except (ValueError, TypeError):
            start = 0
        what = check.topics(f["was"] + " " + f["satz"])
        near = [p for p in old if (clock.local(p["w_start"]).date() == day if day else True)]
        if f["stand"] == "abgesagt":
            for p in near if day or len(near) < 2 else [p for p in near if check.topics(p["title"]) & check.topics(f["was"])]:
                drop(p)
            continue
        if not start and near:
            continue  # „freu mich auf samstag“ ist keine neue Verabredung
        if day and (start or clock.stamp(day, 23, 59)) < m["w_at"] or start > n + 60 * 86400:
            continue
        for p in [p for p in old if p in near and day or p["status"] == "vorgeschlagen" or check.topics(p["title"]) & what - check.topics(x["me"]["name"] + " " + x["fig"]["name"] + " treffen " + " ".join(clock.DAYS))]:
            drop(p)
        end = start or (clock.stamp(day, 23, 59) if day else n + 7 * 86400)
        status = "angenommen" if start and f["stand"] == "ausgemacht" else "vorgeschlagen"
        pid = db.derived(c, "plan", [m["id"]], person=who, chat=x["chat"], kind="treffen", title=f["satz"], place=f["ort"], w_start=end, w_end=end + (2 * 3600 if start else 0), status=status)
        old.append({"id": pid, "title": f["satz"], "status": status, "w_start": end})


def _relation(c, x: dict, d: dict, by_nr: dict, n: int, _clean):
    who, uid = x["fig"]["id"], x["me"]["id"]
    rel = people.relation(c, who, uid)
    last = x["new"][-1]["id"]

    def note(what: str, cause: str, nr: int):
        db.derived(c, "relation_log", [(by_nr.get(nr) or {"id": last})["id"]], a=who, b=uid, w_at=n, what=what, cause=cause)
    s = d["streit"]
    if s["stand"] in ("offen", "weiter offen") and s["worum"] and _clean(s["worum"]):
        note("Streit", s["worum"], s["zeile"])
        c.execute("UPDATE relation SET conflict = ? WHERE a = ? AND b = ?", (s["worum"], who, uid))
        rel["conflict"] = s["worum"]
    elif s["stand"] == "beigelegt":
        if rel["conflict"]:
            note("Streit beigelegt", "", s["zeile"])
            c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (who, uid))
            rel["conflict"] = None
        if d["gefühl"]["wie"] not in _ANGRY:  # Wer sich vertragen hat, ist auch nicht mehr wütend
            c.execute(f"UPDATE state SET w_until = ? WHERE person = ? AND kind = 'gefühl' AND w_until > ? AND text IN ({','.join('?' * len(_ANGRY))})", (n, who, n, *_ANGRY))
    elif rel["conflict"]:  # niemand schmollt ewig, wenn es nie wieder Thema ist
        r = c.execute("SELECT MAX(w_at) FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit'", (who, uid)).fetchone()[0]
        if n - (r or 0) > 4 * 86400:
            note("Streit vorbei", "", 0)
            c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (who, uid))
            rel["conflict"] = None
    v = d["vertrauen"]
    step = {"gesunken": -6, "gleich": 0, "gestiegen": 3}[v["stand"]] if v["grund"] and _clean(v["grund"]) else 0
    if step and c.execute("SELECT 1 FROM relation_log WHERE a = ? AND b = ? AND what = ? AND w_at > ?", (who, uid, "Vertrauen " + v["stand"], n - 12 * 3600)).fetchone():
        step = 0  # höchstens ein Schritt je Richtung und halbem Tag
    trust = max(0, min(100, rel["trust"] + step))
    if step:
        note("Vertrauen " + v["stand"], v["grund"], v["zeile"])
        c.execute("UPDATE relation SET trust = ? WHERE a = ? AND b = ?", (trust, who, uid))
    # Stufe: höchstens eine je Woche und nie im Streit
    i = people.STAGES.index(rel["stage"]) + 1
    if i >= len(people.STAGES) or rel["conflict"] or n - (rel["w_changed"] or 0) < WEEK and rel["stage"] != "fremd":
        return
    days, active, count, need = NEXT[people.STAGES[i]]
    met = rel["w_since"] or n
    k = c.execute("SELECT COUNT(*), COUNT(DISTINCT (w_at + 7200) / 86400) FROM message WHERE chat = ? AND kind = 'text' AND deleted IS NULL", (x["chat"],)).fetchone()
    if n - met >= days * 86400 and k[1] >= active and k[0] >= count and trust >= need:
        c.execute("UPDATE relation SET stage = ?, w_changed = ? WHERE a = ? AND b = ?", (people.STAGES[i], n, who, uid))
        db.insert(c, "relation_log", a=who, b=uid, w_at=n, what="Stufe " + people.STAGES[i], cause=f"{k[0]} Nachrichten an {k[1]} Tagen")


# ------------------------------------------------------------------ zusammenfassen
def _write(srv, me: str, name: str, text: str, words: int) -> str:
    q = (f"Fasse zusammen, was zwischen {me} und {name} passiert ist. Schreib an {name} gerichtet: „du“ ist {name}, {me} heißt {me}. Höchstens {words} Wörter, einfache Sätze in der Vergangenheit, in zeitlicher Reihenfolge. "
         "Wichtig sind Ereignisse, Abmachungen, was jemand von sich erzählt hat und echter Streit, mit Namen und Zahlen genau wie im Text. Was es nicht gab, erwähnst du nicht. Lass Smalltalk und einzelne Uhrzeiten weg und erfinde nichts.\n\n" + text)
    for seed in (1, 2, 3):  # ohne Zusammenfassung wäre dieser Teil des Gesprächs für sie verloren
        t = srv.ask_json([{"role": "user", "content": q}], _obj(zusammenfassung=_str(words * 9)), n=words * 4, temp=0.2 * seed, seed=seed)
        t = re.sub(r"\s+", " ", (t or {}).get("zusammenfassung", "")).strip()
        if len(t) > 20 and guard.judge(srv, t).level == "ok":
            return t
    return ""


def _compress(srv, w: db.World, chat: int):
    with w.write() as c:
        # Ist eine zusammengelegte Zusammenfassung veraltet, gelten wieder die Teile, aus denen sie entstand
        while c.execute("DELETE FROM summary WHERE chat = ? AND stale = 1 AND id IN (SELECT replaced FROM summary WHERE replaced IS NOT NULL)", (chat,)).rowcount:
            pass
        stale = [dict(r) for r in c.execute("SELECT * FROM summary WHERE chat = ? AND stale = 1 AND replaced IS NULL ORDER BY first", (chat,))]
    for s in stale:  # jeden veralteten Abschnitt einmal versuchen; klappt es nicht, ist er beim nächsten Mal wieder dran
        _section(srv, w, chat, s)
    while _section(srv, w, chat, None):
        pass
    _merge(srv, w, chat)


def _section(srv, w: db.World, chat: int, stale: dict | None) -> bool:
    """Einen veralteten Abschnitt neu schreiben oder die ältere Hälfte des Verlaufs zusammenfassen. True: Ein Stück ist geschafft."""
    with w.read() as c:
        me = people.me(c)
        fig = people.figure(c, c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchone()[0])
        done = c.execute("SELECT digested FROM chat WHERE id = ?", (chat,)).fetchone()[0]
        cut, half = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ?", (chat,)).fetchone()[0], 0
        if stale:
            ms = mind.rows(c, chat, stale["first"] - 1, stale["last"])
        else:
            ms = mind.rows(c, chat, cut)
            cost = [mind.tokens(m["text"]) + 12 for m in ms]
            if sum(cost) < COMPRESS:
                ms = []
            else:
                k = 0
                while k < len(ms) and half < min(SECTION, sum(cost) / 2) and ms[k]["id"] <= done:
                    half, k = half + cost[k], k + 1
                ms = ms[:k]
        span = (stale["first"], stale["last"]) if stale else (ms[0]["id"], ms[-1]["id"]) if ms else None
        turns, used = mind.to_turns([m for m in ms if m["extra"].get("schutz") != "sexuell"], me, fig["id"])  # Abgewimmeltes muss sie sich nicht merken
    if used and (stale or half > LEAST):
        text = _write(srv, me["name"], fig["name"], "\n".join(f"{me['name']}: {t}" if a == "ich" else f"{fig['name']}: " + (" / ".join(t) or "(keine Antwort)") if a == "sie" else t for a, t in turns), 130)
        if not text:
            return False
        with w.write() as c:
            if stale:
                c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
            db.derived(c, "summary", used, chat=chat, person=fig["id"], first=span[0], last=span[1], text=text, w_at=clock.now(c))
    elif stale:  # von diesem Abschnitt ist nichts mehr da
        with w.write() as c:
            c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
    else:
        return False
    return True


def _merge(srv, w: db.World, chat: int):
    with w.read() as c:
        me = people.me(c)
        fig = people.figure(c, c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchone()[0])
        olds = [dict(r) for r in c.execute("SELECT * FROM summary WHERE chat = ? AND stale = 0 AND replaced IS NULL ORDER BY last", (chat,))]
    if len(olds) > 2 and sum(mind.tokens(s["text"]) for s in olds) > MERGE:
        part = olds[:-1]
        text = _write(srv, me["name"], fig["name"], "\n".join(s["text"] for s in part), 200)
        if text:
            with w.write() as c:
                ids = [r[0] for s in part for r in c.execute("SELECT message FROM source WHERE tbl = 'summary' AND row = ?", (s["id"],))]
                new = db.derived(c, "summary", ids, chat=chat, person=fig["id"], first=part[0]["first"], last=part[-1]["last"], text=text, w_at=clock.now(c))
                c.executemany("UPDATE summary SET replaced = ? WHERE id = ?", [(new, s["id"]) for s in part])


def run(job: dict, cancelled):
    """Auftrag „notiz“: params welt, chat. Läuft im Hintergrund und weicht jeder Antwort und jedem Bild."""
    w, chat = db.world(job["params"]["welt"]), job["params"]["chat"]
    x = _load(w, chat)
    if x is None and not needs_compress(w, chat):
        return
    srv = jobs.load(MODEL, cancelled)
    while x is not None:
        # Was der Schutz noch nicht entschieden hat, zuerst: Es darf sonst in keinen Prompt
        if ids := [m["id"] for m in x["ms"] if m["sender"] == x["me"]["id"] and m["extra"].get("schutz") == "prüfen"]:
            turn.clear_up(srv, w, x | {"check_ids": ids})
            x = _load(w, chat)
            continue
        if any(m["sender"] == x["me"]["id"] and m["kind"] == "text" for m in x["new"]):
            d = _ask(srv, x)
            _store(w, x, d, _allowed(srv, _texts(d)))
        else:
            with w.write() as c:
                c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (x["upto"], chat))
        x = _load(w, chat)
    _compress(srv, w, chat)


def needs_compress(w: db.World, chat: int) -> bool:
    with w.read() as c:
        if c.execute("SELECT 1 FROM summary WHERE chat = ? AND stale = 1 AND replaced IS NULL", (chat,)).fetchone():
            return True
        cut = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ?", (chat,)).fetchone()[0]
        return sum(mind.tokens(m["text"]) + 12 for m in mind.rows(c, chat, cut)) >= COMPRESS

