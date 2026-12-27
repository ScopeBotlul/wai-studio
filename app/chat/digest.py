"""Nach ein paar ruhigen Minuten: aus dem Gespräch merken, was wichtig war, und Altes zusammenfassen.

Das Modell nennt nur Beobachtungen mit wörtlichem Zitat, je Person und Thema in einer eigenen kurzen Frage. Die alten Notizen
sieht es dabei nicht (sonst schreibt es sie ab). Eine letzte Frage vergleicht die neuen Sätze mit ihnen und sortiert Witze und
Missverständnisse aus. Der Code prüft jedes Zitat und entscheidet, was daraus wird."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import check, clock, db, group, guard, jobs, mind, people, scene, turn
from .turn import MODEL

CHUNK = 30            # so viele Nachrichten auf einmal, sonst übersieht das Modell zu viel
COMPRESS = 5600       # ab so vielen Tokens Verlauf wird die ältere Hälfte zusammengefasst
COMPRESS_GROUP = 3000  # … in Gruppen früher: Dort liest jede Figur den Verlauf für sich
SECTION = 3500        # … aber höchstens so viel auf einmal
LEAST = 1000          # weniger lohnt keine Zusammenfassung
MERGE = 900           # ab so vielen Tokens werden Zusammenfassungen zu einer
# Steckbrief: Feld → was hineingehört. Leere Felder zwingen das Modell, an alles zu denken.
FORM = {"beruf": "Arbeit, Ausbildung oder Studium", "alter": "Alter in Jahren", "geburtstag": "Tag des Geburtstags", "wohnort": "wo {x} wohnt", "familie": "Angehörige: Name, wo sie leben, wie es ihnen geht",
        "freunde": "Freunde und wichtige Leute", "haustier": "Tiere mit Art, Name, Alter", "hobby": "was {x} in der Freizeit macht, lernt oder früher gemacht hat", "vorliebe": "was {x} mag, Lieblingsdinge",
        "abneigung": "was {x} nicht mag, nicht kann oder fürchtet", "gesundheit": "Krankheiten, Allergien, Verletzungen", "besitz": "Fahrzeug, Instrument, etwas Besonderes, das {x} gehört",
        "vorhaben": "Pläne mit Wochentag oder Datum, aber nichts mit {y}", "erlebnis": "ein großes Ereignis, an das man sich nach Monaten noch erinnert"}
_NOW = re.compile(r"\b(?:gerade|jetzt|heute|momentan|im moment|wieder zu ?hause|gerne? nach hause)\b", re.I)  # Augenblicke sind keine Tatsachen
_SINCE = re.compile(r"\s*\b(?:gerade|jetzt|heute|momentan|im moment|mittlerweile|inzwischen|neuerdings)\b", re.I)  # „wohnt jetzt in Bonn“ bleibt aber wahr: nur das Wort muss weg
LASTING = ("beruf", "alter", "wohnort", "haustier", "besitz")
_LEARN = re.compile(r"\b(?:lern|studier|übt\b|mach\w* \w+ (?:ausbildung|führerschein|kurs))", re.I)  # „lernt gerade Gitarre“ gilt länger
_BORN = re.compile(r"\b([0-3]?\d)\. ?(?:(" + "|".join(m[:3].lower() for m in clock.MONTHS) + r")[a-zä]*|(1[0-2]|0?[1-9])\.)", re.I)
_OTHERS = re.compile(r"\bmein\w* (?!geburtstag)|\b(?:mutter|mama|mutti|vater|papa|schwester|bruder|oma|opa|freund\w*|kolleg\w*|kater|katze|hund|sohn|tochter|sie|er|ihr\w*|sein\w*|du|dein\w*|wir)\b|\?", re.I)
_SELF = re.compile(r"\bmein(?:en|em)? geburtstag\b|\b(?:ich|hab|habe)\b[^.!?]{0,40}\bgeburtstag\b|\bgeburtstag\b[^.!?]{0,20}\b(?:hab|habe) ich\b|\bgeboren\b", re.I)
_GONE = re.compile(r"\b(?:kein\w*|nicht|nie)\b.*\bmehr\b|\b(?:verkauft|gestorben|gekündigt|getrennt|aufgehört)\b", re.I)
SINGLE = ("alter", "geburtstag", "wohnort")  # davon gibt es immer nur eine Angabe, die neue löst die alte ab …
_WHOLE = {"geburtstag": _BORN, "alter": re.compile(r"\d|\b(?:zwanzig|dreißig|vierzig|fünfzig|sechzig|siebzig)", re.I), "wohnort": re.compile(r"\b(?:in|aus|bei|nach) [A-ZÄÖÜ]\w+")}  # … wenn sie das hier enthält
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
_KEYS = {True: ("weiter offen", "entschuldigt", "beigelegt", "kein Thema"), False: ("keiner", "offen", "entschuldigt")}  # „beigelegt“ geht nur, wenn vorher Streit war
_OPEN = ("offen", "weiter offen", "entschuldigt")


def _bond(row: bool) -> dict:
    return _obj(treffen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), was=_str(80), tag=_str(10), uhrzeit=_str(5), ort=_str(60), stand={"type": "string", "enum": ["ausgemacht", "nur vorgeschlagen", "abgesagt"]},
                                                                    satz=_str(160))},
             versprochen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             nachfragen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             erledigt={"type": "array", "maxItems": 5, "items": _obj(nummer=_line, zitat=_str(160))},
             gefühl=_obj(grund=_str(140), wie={"type": "string", "enum": ["nichts Besonderes", *mind.FEELINGS]}, stärke={"type": "integer", "minimum": 1, "maximum": 3}, zeile=_line),
             streit=_obj(worum=_str(140), **({"neu": {"type": "boolean"}} if row else {}), stand={"type": "string", "enum": list(_KEYS[row])}, zeile=_line),
             vertrauen=_obj(grund=_str(140), stand={"type": "string", "enum": ["gesunken", "gleich", "gestiegen"]}, zeile=_line))


def _norm(t: str) -> str:
    return re.sub(r"[^a-zäöüß0-9]+", " ", t.lower()).strip()


def _proof(quote: str, ms: list[dict], sender: int | None, nr: int = 0) -> dict | None:
    """Die neue Nachricht, in der das Zitat wirklich so steht (zuerst in der genannten Zeile), oder None. ids: alle, aus denen es stammt."""
    parts = [_norm(p) for p in re.split(r"\[?(?:\.\.\.|…)\]?", quote) if _norm(p)]
    if len(parts) > 1:  # „oma im krankenhaus […] schlaganfall“: jeder Teil muss irgendwo stehen
        found = [_proof(p, ms, sender, nr) for p in parts]
        return found[-1] | {"ids": sorted({i for m in found for i in m["ids"]})} if all(found) else None
    q = parts[0] if parts else ""
    if len(q) < 2:
        return None
    ok = [m for m in ms if m["kind"] == "text" and (sender is None or m["sender"] == sender) and q in _norm(m["text"]) and m["extra"].get("schutz") not in ("sexuell", "minderjährig")]
    m = next((m for m in ok if m["nr"] == nr), ok[-1] if ok else None)
    return m and m | {"ids": [m["id"]]}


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


def _where(x: dict) -> str:
    if x["home"] != x["chat"]:
        return (f"einem Treffen von {group.listing(list(x['names'].values()))}, von allen gemeinsam als Geschichte aufgeschrieben. {x['me']['name']} schreibt darin in der Ich-Form, in den Zeilen der anderen ist „du“ {x['me']['name']}")
    return "einer Messenger-Gruppe mit " + group.listing(list(x["names"].values())) if x["via"] else f"einem Messenger-Chat zwischen {x['me']['name']} und {x['fig']['name']}"


def _ask(srv, x: dict, cache: dict) -> dict:
    """Je Person ein Steckbrief, dann das Verhältnis der beiden. Der Chat steht immer am Anfang, das Modell liest ihn nur einmal.
    cache: In Gruppen gilt der Steckbrief des Nutzers für alle Figuren."""
    me, name, crowd = x["me"]["name"], x["fig"]["name"], bool(x["via"])
    lines, last = [], None
    for m in x["ms"]:
        if gap := clock.gap(last, m["w_at"]):
            lines.append(gap)
        last = m["w_at"]
        t = "(liest und antwortet nicht)" if m["kind"] == "gelesen" else (mind.shown(m, me) or "(entfernt)") if m["sender"] == x["me"]["id"] else m["text"] if mind.usable(m["extra"]) else "(entfernt)"
        lines.append(f"{'~' if m['id'] <= x['digested'] else m['nr']} {x['names'].get(m['sender'], '–')}: {t}")
    first = clock.local(last).date()
    days = ", ".join(f"{('heute ' if not i else 'morgen ' if i == 1 else '') + clock.DAYS[(first + timedelta(i)).weekday()]} {first + timedelta(i)}" for i in range(9))
    head = (f"Aus {_where(x)}. Zeilen mit ~ sind schon ausgewertet und nur für den Zusammenhang da.\n\n" + "\n".join(lines)
            + f"\n\nEnde des Chats: {clock.long_label(last)}. Kalender: {days}.\n\n")
    forms, every = {}, "die Leute in der Gruppe" if crowd else f"{me} und {name}"
    for p, other, wrote in ((me, "jemandem aus der Gruppe" if crowd else name, x["wrote"]), (name, "jemandem aus der Gruppe" if crowd else me, x["spoke"])):
        if not wrote or p in cache:
            forms[p] = cache.get(p, {})
            continue
        fields = "\n".join(f"{k}: " + people.fill(v, {"x": p, "y": other}) for k, v in FORM.items())
        q = (f"{head}Fülle einen Steckbrief über {p} aus, nur mit dem, was {p} hier selbst über das eigene Leben schreibt. Die meisten Felder bleiben leer.\n\n{fields}\n\n"
             f"zitat: die entscheidenden Wörter aus einer Nachricht von {p}, genau abgeschrieben.\n"
             f"satz: ein vollständiger deutscher Satz mit dem Namen {p}, der auch in einem Monat noch stimmt und alles Zusammengehörige enthält, zum Beispiel „{people.genitive(p)} Katze heißt Mimi und ist drei.“ "
             "Statt „morgen“ oder „nächste Woche“ steht dort der Tag aus dem Kalender.\n"
             f"Nicht aufschreiben: was gerade eben ist, Kleinigkeiten des Tages, Witze, Bluffs, Übertreibungen, Vermutungen, Fragen und was {every} miteinander machen.")
        forms[p] = _json(srv, q, _FORM, 1300) or {}
        if p == me:
            cache[p] = forms[p]
    open_ = "\n".join(f"[{f['id']}] {f['text']}" for f in x["open"] + x["due"]) or "(nichts)"
    plans = "\n".join(f"- {p['title']} ({clock.long_label(p['w_start'])}, {'ausgemacht' if p['status'] == 'angenommen' else 'nur vorgeschlagen'})" for p in x["late"] + x["plans"]) or "(keine)"
    row = x["conflict"]
    q = (f"{head}Notiere, was zwischen {me} und {name} offen ist und wie es steht.{' Was nur die anderen betrifft, lässt du weg.' if crowd else ''} Meistens ist alles normal und die Listen sind leer.\n\nBISHER OFFEN\n{open_}\n\nBISHER VERABREDET\n{plans}\n\n"
         + (f"OFFENER STREIT VON VORHER\n{row}{f' {me} hat sich dafür schon entschuldigt.' if x['sorry'] else ''}\n\n" if row else "") +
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
         + (f"streit: worum: ein kurzer Satz mit Namen, worum es geht. neu: wahr nur, wenn {me} {name} in diesem Chat noch einmal belogen, beleidigt oder versetzt hat; was vorher war, zählt nicht. "
            f"stand: „beigelegt“, wenn sie sich in diesem Chat ausgesprochen oder vertragen haben oder wieder ganz normal und freundlich miteinander schreiben; „entschuldigt“, wenn {me} sich hier ehrlich entschuldigt, den Fehler zugibt oder etwas wiedergutmacht, {name} aber noch kühl ist oder es abwehrt; "
            f"„kein Thema“, wenn der Streit hier gar nicht vorkommt; sonst „weiter offen“.\n" if row else
            f"streit: worum: ein kurzer Satz mit Namen, sonst leer. stand: „offen“ nur, wenn {me} {name} ernsthaft verletzt oder belogen hat und das am Ende nicht geklärt ist; „entschuldigt“, wenn das so war, {me} sich dafür aber hier schon ehrlich entschuldigt hat und {name} noch kühl ist; sonst „keiner“. Necken, Handeln, ein schlechter Witz, eine Absage vorher mit Grund oder eine abgewimmelte Bemerkung ist kein Streit.\n") +
         f"vertrauen: grund: ein kurzer Satz mit Namen, sonst leer. stand: „gestiegen“, wenn {me} {name} etwas Persönliches anvertraut oder geholfen hat; „gesunken“, wenn {me} {'in diesem Chat noch einmal' if row else 'in diesem Chat'} gelogen oder {name} im Stich gelassen hat{' (der alte Streit zählt nicht noch einmal)' if row else ', vorher mit Grund absagen zählt nicht'}; sonst „gleich“.\n"
         "zeile: Nummer der Nachricht, auf die es ankommt.")
    bond = x["spoke"] and x["wrote"] and _json(srv, q, _bond(bool(row)), 900) or {"treffen": [], "versprochen": [], "nachfragen": [], "erledigt": [], "gefühl": {"grund": "", "wie": "nichts Besonderes", "stärke": 1, "zeile": 0},
                                         "streit": {"worum": "", "stand": "kein Thema" if row else "keiner", "zeile": 0}, "vertrauen": {"grund": "", "stand": "gleich", "zeile": 0}}
    d = {"fakten": forms} | bond
    return d | {"neu": _vet(srv, x, _candidates(x, d), d["streit"]["worum"] if d["streit"]["stand"] in _OPEN else "")}


def _candidates(x: dict, d: dict) -> list[dict]:
    """Sätze, die zum Merken infrage kommen: mit echtem Zitat der richtigen Person und ohne Augenblicke."""
    me, fig, out = x["me"], x["fig"], []
    for person, form in d["fakten"].items():
        about = me["id"] if person == me["name"] else fig["id"]
        other = re.compile(rf"\b(?:{'|'.join(re.escape(n) for n in x['names'].values() if n != person)})s?\b", re.I)  # „Toms Freundin heißt Mara“: Das Verhältnis der beiden steht woanders
        for area, items in form.items():
            if about == fig["id"] and area in (*SINGLE, "beruf"):
                continue  # ihren Beruf und ihr Alter kennt die Figur aus ihrer Karte
            for f in items:
                m = _proof(f["zitat"], x["new"], about)
                if m and person in f["satz"] and not other.search(f["satz"]) and (area in ("vorhaben", "erlebnis", "familie", "gesundheit") or area in LASTING and "hause" not in f["satz"].lower() or not _NOW.search(f["satz"]) or _LEARN.search(f["satz"])) and not (about == fig["id"] and _borrowed(x, f["satz"], m)):
                    out.append({"kind": "fakt" if about == me["id"] else "eigen", "slot": area, "about": about, "text": f["satz"], "quote": f["zitat"], "m": m})
    if not any(c["slot"] == "geburtstag" and c["about"] == me["id"] for c in out):
        out += _birthday(x)
    for f, by in [(f, None) for f in d["versprochen"]] + [(f, me["id"]) for f in d["nachfragen"]]:  # Was in seinem Leben ansteht, weiß nur er: Ihre eigene Frage ist kein Beleg
        m = _proof(f["zitat"], x["new"], by)
        if m and me["name"] in f["satz"]:
            out.append({"kind": "faden", "slot": "", "about": me["id"], "text": f["satz"], "quote": f["zitat"], "m": m})
    out = [c for i, c in enumerate(out) if not any(_same(c["text"], o["text"]) for o in out[:i])]
    says = lambda c: {t for t in check.topics(c["text"]) if t not in ("besitzt", "gehört")}  # noqa: E731 – „Tom hat eine Allergie“ neben „… gegen Haselnüsse“ ist überflüssig
    kin = lambda c: people.genitive(me["name"] if c["about"] == me["id"] else fig["name"]) in c["text"]  # noqa: E731
    return [c for c in out if not any(o is not c and kin(c) == kin(o) and o["about"] == c["about"] and o["kind"] == c["kind"] != "faden" and says(c) < says(o) and _core(c["text"]) - _bare(c["text"]) == _core(o["text"]) - _bare(o["text"]) for o in out)]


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
        if not _SELF.search(m["text"]):  # dann nur als kurze Antwort, wenn gerade davon die Rede war und noch keiner bekannt ist
            if len(m["text"].split()) > 6 or not re.search(r"geburtstag|geboren", " ".join(r["text"] for r in x["ms"][max(0, k - 3):k]), re.I) or any(f["slot"] == "geburtstag" for f in x["known"]):
                continue
        month = int(d[3]) if d[3] else [n[:3].lower() for n in clock.MONTHS].index(d[2].lower()) + 1
        return [{"kind": "fakt", "slot": "geburtstag", "about": me["id"], "text": f"{me['name']} hat am {int(d[1])}. {clock.MONTHS[month - 1]} Geburtstag.", "quote": d[0], "m": m | {"ids": [m["id"]]}}]
    return []


_FILL = set("""ein eine einen einem einer der die das den dem und in im am an zu zum zur ist sind hat haben heißt namens gern gerne sehr total auch ganz sein seine seinen ihr ihre er sie es mit als bei von
 besitzt gehört ihm""".split())
_NO = re.compile(r"kein\w*|nicht|nie|nichts|ohne|niemals")
_NUMBER = re.compile(r"\d+|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn")


def _core(t: str) -> set[str]:
    """Was der Satz sagt: seine Wörter ohne Füllwörter und Endungen. Jede Verneinung wird zu „¬“."""
    return {"¬" if _NO.fullmatch(w) else "wohn" if w in ("lebt", "leben", "lebe") else _stem(w) for w in _norm(t).split() if w not in _FILL}


def _stem(w: str) -> str:
    """Endungen weg, sonst nichts: „Schwiegermutter“ ist nicht „Schwiegervater“."""
    w = w.rstrip("s") or w
    while e := next((e for e in ("en", "er", "et", "e", "n", "t") if w.endswith(e) and len(w) - len(e) >= 4), None):
        w = w[:-len(e)]
    return w


def _bare(t: str) -> set[str]:
    return {w for w in _core(t) if w != "¬" and not _NUMBER.fullmatch(w)}


def _same(a: str, b: str) -> bool:
    return _core(a) == _core(b)


def _replaces(new: dict, olds: list[dict], names: set[str]) -> int | None:
    """Die alte Notiz, die der neue Satz sicher ablöst: derselbe mit anderer Zahl oder Verneinung, einer, der ganz im neuen steckt, oder (bei „… mehr“, „gestorben“) der eine passende."""
    core, bare, day = _core(new["text"]), _bare(new["text"]), _BORN.search(new["text"])
    for f in olds:
        if (new["kind"] == "faden" or new["slot"] == "vorhaben") and day and (d := _BORN.search(f["text"])) and _norm(d[0]) != _norm(day[0]):
            continue  # zwei Klausuren an zwei Tagen. Einen verschobenen Termin erkennt der Vergleich
        if (_bare(f["text"]) == bare and len(bare - names) > 0) or f["slot"] == new["slot"] and len(_core(f["text"]) - names) > 1 and _core(f["text"]) < core and ("¬" in core) == ("¬" in _core(f["text"])):
            return f["id"]
    if new["kind"] == "faden" or not _GONE.search(new["text"]):
        return None
    hits = sorted(((len(_bare(f["text"]) & bare - names), f["id"]) for f in olds if f["slot"] == new["slot"] and not _GONE.search(f["text"])
                   and not (f["slot"] in ("haustier", "familie", "freunde") and {_norm(w) for w in re.findall(r"\b[A-ZÄÖÜ]\w+", f["text"])} - {_norm(w) for w in re.findall(r"\w+", new["text"])} - names)), reverse=True)
    return hits[0][1] if hits and hits[0][0] and (len(hits) == 1 or hits[1][0] < hits[0][0]) else None


def _day(t: float, later: int = 0) -> str:
    d = clock.local(t).date() + timedelta(days=later)
    return f"{clock.DAYS[d.weekday()]}, {d.day}. {clock.MONTHS[d.month - 1]} {d.year}"


def _vet(srv, x: dict, cand: list[dict], row: str = "") -> list[dict]:
    """Die neuen Sätze noch einmal einzeln ansehen: Stimmt der Satz, und steht er schon in den Notizen? Setzt „swap“ (Nummer der alten Notiz)."""
    if not cand:
        return []
    me, name, by = x["me"]["name"], x["fig"]["name"], {m["id"]: i for i, m in enumerate(x["ms"])}
    every = x["known"] + x["open"]
    about = set().union(*(check.topics(c["text"]) for c in cand)) - check.topics(f"{me} {people.genitive(me)} {name} {people.genitive(name)}")
    late, slots = {f["id"] for f in x["known"][-60:]}, {c["slot"] for c in cand} & {*LASTING, "familie", "freunde"}
    notes = [(None, t) for t in x["own"]] + [(f["id"], f["text"]) for f in every if f["id"] in late or f["kind"] == "faden" or f["slot"] in slots or check.topics(f["text"]) & about][-90:]
    whole = [(None, t) for t in x["own"]] + [(f["id"], f["text"]) for f in every]
    items = []
    for i, c in enumerate(cand):
        m, k = c["m"], by[c["m"]["id"]]
        said = []
        for r in x["ms"][max(0, k - 2):k + 2]:
            t = (mind.shown(r, me) if r["sender"] == x["me"]["id"] else r["text"] if mind.usable(r["extra"]) else "") if r["kind"] == "text" else ""
            if t and (r["id"] <= m["id"] or r["sender"] == m["sender"]):  # was davor stand und wie es bei derselben Person weitergeht
                said.append(f"{x['names'].get(r['sender'], '–')}: „{t}“")
        items.append(f"{i + 1}) {c['text']}\n   Stelle im Chat, geschrieben am {_day(m['w_at'])} („morgen“ ist also {_day(m['w_at'], 1)}): {' – '.join(said)}")
    q = (f"Aus {_where(x)} sind neue Notizen entstanden. Prüfe jede einzeln.\n\nALTE NOTIZEN\n" + ("\n".join(f"[{i + 1}] {t}" for i, (_, t) in enumerate(notes)) or "(keine)")
         + "\n\nNEUE NOTIZEN\n" + "\n".join(items) + "\n\n"
         + (f"Sicher ist: {row} Was davon gelogen war, steht so nicht da.\n\n" if row else "") +
         "art: „ernst gemeint“ ist der Normalfall, auch bei ungewöhnlichen Namen, Hobbys und Ängsten und bei Dingen, die locker oder lustig erzählt werden. „Witz oder Bluff“ nur, wenn die Aussage selbst offensichtlich nicht wahr sein soll. "
         "„steht so nicht da“, wenn die Notiz etwas hinzudichtet oder Personen oder Themen verwechselt. Steht in der Notiz der richtige Tag oder das Datum statt „morgen“ oder „am Samstag“, ist das nicht hinzugedichtet. „schon vorbei“, wenn sie etwas als bevorstehend hinstellt, das schon war. „nur in diesem Moment“, wenn es morgen nicht mehr stimmt.\n"
         "urteil: „steht schon da“, wenn eine alte Notiz dasselbe sagt und die neue nichts hinzufügt; „widerspricht“, wenn die alte Notiz dadurch nicht mehr stimmt; sonst „neu“.\n"
         "nummer: Nummer dieser alten Notiz in eckigen Klammern, bei „neu“ 0.")
    ks = [str(i + 1) for i in range(len(cand))]
    d = _json(srv, q, _obj(**{k: _VET for k in ks}), 60 + 45 * len(ks)) or {}
    out = []
    for k, c in zip(ks, cand):
        v = d.get(k) or {"art": _KINDS[0], "urteil": "neu", "nummer": 0}
        if v["art"] != _KINDS[0]:
            continue
        if c["slot"] in LASTING:
            c = c | {"text": _SINCE.sub("", c["text"])}
        mine = [f for f in x["known"] + x["open"] if f["kind"] in {"faden": ("faden",), "eigen": ("eigen",)}.get(c["kind"], ("fakt", "glaube"))]
        old = notes[v["nummer"] - 1] if 0 < v["nummer"] <= len(notes) else None
        if any(_same(c["text"], t) for _, t in whole) or old and v["urteil"] == "steht schon da" and ("¬" in _core(old[1])) == ("¬" in _core(c["text"])):
            x["again"] += [(i, c["m"]["ids"]) for i, t in whole if i and (_same(c["text"], t) or old and i == old[0])]  # In der Gruppe erzählt er, was sie schon wusste
            continue
        swap = old[0] if old and v["urteil"] == "widerspricht" and old[0] in {f["id"] for f in mine} else None
        if swap is None:
            swap = _replaces(c, mine, _core(f"{me} {people.genitive(me)} {name} {people.genitive(name)}"))
        out.append(c | {"swap": swap})
    return out


def _load(w: db.World, chat: int) -> list[dict]:
    """Der nächste Abschnitt, den noch niemand ausgewertet hat, je Figur aus ihrer Sicht (in Gruppen mehrere). Leer: nichts mehr da."""
    with w.read() as c:
        ch, me = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), people.me(c)
        # Wer dazukommt, erfährt nichts von vorher: Dort endet der Abschnitt, und im Vorlauf steht nur, was alle gelesen haben (in Szenen ist joined nur die Reihenfolge)
        there = [(r["person"], 0 if ch["archived"] == 2 else r["joined"]) for r in c.execute("SELECT person, joined FROM chat_member WHERE chat = ? AND person != ? ORDER BY joined, person", (chat, me["id"])).fetchall()]
        ms = [m for m in mind.rows(c, chat, max(ch["digested"], min((j for _, j in there), default=0))) if m["kind"] in ("text", "gelesen")][:CHUNK]
        if not ms or not there:
            return []
        cut = min((j for _, j in there if j > ms[0]["id"]), default=1 << 60)
        ms, there = [m for m in ms if m["id"] < cut], [(i, j) for i, j in there if j < cut]
        ctx = [m for m in mind.rows(c, chat, max(j for _, j in there), ch["digested"]) if m["kind"] in ("text", "gelesen")][-6:] if ch["digested"] else []
        for i, m in enumerate(ms):
            m["nr"] = i + 1
        home = (json.loads(ch["settings"]).get("treffen") or {}).get("chat", chat)  # Szene eines Treffens: Was dort ausgemacht wird, gehört in den Messenger
        wrote, view = {m["sender"] for m in ms if m["kind"] == "text"}, {"names": mind.names(c, chat), "via": f"gruppe:{home}" if ch["kind"] == "gruppe" else "", "wrote": False, "home": home, "raw": {m["id"]: m["text"] for m in ms}}
        return [_view(c, ch, me, i, ctx, ms, home) | view | {"wrote": me["id"] in wrote, "spoke": i in wrote or not view["via"], "again": []} for i, _ in there]


def _view(c, ch, me: dict, who: int, ctx: list[dict], ms: list[dict], home: int) -> dict:
    chat, fig = ch["id"], people.figure(c, who)
    facts = mind.facts_about(c, who, me["id"])
    known = sorted(facts + mind.own_claims(c, who), key=lambda f: f["id"])
    own = [people.fill(fig["card"]["kurz"], fig["tok"])] + [people.fill(r["text"], me["tok"] | fig["tok"]) for r in
                                                           c.execute("SELECT text FROM knowledge WHERE owner = ? AND about = ? AND kind = 'eigen' AND via = 'vorlage'", (who, who))]
    rel = people.relation(c, who, me["id"])
    return {"conflict": rel["conflict"], "sorry": rel["sorry"], "own": own, "chat": chat, "me": me, "fig": fig, "ms": ctx + ms, "new": ms, "digested": ch["digested"], "upto": ms[-1]["id"], "known": known, "open": mind.open_threads(c, who, me["id"]),
            "due": [f for f in facts if f["slot"] == "vorhaben"][-8:],
            "plans": (ps := mind.plans(c, home, who, clock.now(c))), "late": [p for p in mind.plans(c, home, who, min(clock.now(c), ms[0]["w_at"]), mind.LATE) if p not in ps and p["status"] == "angenommen"]}


def _store(w: db.World, x: dict, d: dict, allowed: set[str], done: bool = True) -> bool:
    """False: Während das Modell las, wurde einer der Beiträge geändert. Dann gilt nichts davon, und der Abschnitt kommt noch einmal dran."""
    def _clean(*texts: str) -> bool:
        return all(t in allowed for t in texts)
    me, fig, n_new = x["me"], x["fig"], {m["nr"]: m for m in x["new"]}
    who, uid = fig["id"], me["id"]
    open_ids = {f["id"] for f in x["open"] + x["due"]}
    with w.write() as c:
        if any((r := c.execute("SELECT text FROM message WHERE id = ?", (i,)).fetchone()) and r[0] != t for i, t in x["raw"].items()):
            return False
        n = clock.now(c)
        for f in d["neu"]:
            if not _clean(f["text"], f["quote"]):
                continue
            single, slot = f["slot"] in SINGLE, f["slot"]
            if single and not f["swap"] and not _WHOLE[slot].search(f["text"]) and any(k["slot"] == slot and k["about"] == f["about"] for k in x["known"]):
                single, slot = False, ""
            old = {r[0] for r in c.execute("SELECT id FROM knowledge WHERE owner = ? AND via != 'vorlage' AND status != 'korrigiert' AND (id = ? OR about = ? AND slot = ? AND ?)",
                                           (who, f["swap"] or 0, f["about"], slot, single))}
            faden = f["kind"] == "faden"
            new = db.derived(c, "knowledge", f["m"]["ids"], owner=who, about=f["about"], kind=f["kind"], slot=slot, text=f["text"], status="offen" if faden else "bestätigt",
                       via="selbst" if f["kind"] == "eigen" else x["via"] or "gelesen", quote=f["quote"], w_at=f["m"]["w_at"], w_until=_until(f["text"], n, f["m"]["w_at"]) if faden or f["slot"] == "vorhaben" else None)
            for i in old:
                db.replace(c, "knowledge", i, f["m"]["ids"], new, status="korrigiert", w_until=n)
        for i, ids in x["again"] if x["via"] else []:  # Was er hier erzählt hat, ist kein Geheimnis mehr, solange die Nachricht da ist
            if c.execute("SELECT 1 FROM knowledge WHERE id = ? AND owner = ? AND kind != 'eigen'", (i, who)).fetchone():
                db.replace(c, "knowledge", i, ids, via=x["via"])
        for e in d["erledigt"]:
            if e["nummer"] in open_ids and (m := _proof(e["zitat"], x["new"], None)):
                db.replace(c, "knowledge", e["nummer"], m["ids"], status="erledigt", w_until=n)
        _meetings(c, x, [f for f in d["treffen"] if _clean(f["satz"], f["zitat"], f["was"], f["ort"])], n)
        g, last = d["gefühl"], x["new"][-1]
        if g["wie"] == "genervt" and d["streit"]["stand"] not in _OPEN:
            g = g | {"stärke": 1}  # Necken wirkt nicht bis zum Abend nach
        if g["wie"] in _ANGRY and (x["sorry"] or d["streit"]["stand"] == "entschuldigt"):
            g = g | {"stärke": min(g["stärke"], 2)}  # Am nächsten Tag ist die größte Wut verraucht
        src = [(n_new.get(g["zeile"]) or last)["id"]]
        if g["wie"] in mind.FEELINGS and _clean(g["grund"]):
            c.execute("UPDATE state SET w_until = ? WHERE person = ? AND kind = 'gefühl' AND (w_until IS NULL OR w_until > ?)", (n, who, n))  # das neue löst das alte ab
            db.derived(c, "state", src, person=who, kind="gefühl", text=g["wie"], strength=g["stärke"], cause=g["grund"], w_at=last["w_at"],
                       w_until=last["w_at"] + {1: 3, 2: 12, 3: 36}[g["stärke"]] * 3600)
        _relation(c, x, d, n_new, n, _clean)
        db.settle(c)  # Wurde währenddessen eine der Nachrichten gelöscht, gilt gleich wieder das Alte
        if done:
            c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (x["upto"], x["chat"]))
    return True


def _until(text: str, n: int, said: int | None = None) -> int:
    """Wie lange ein Vorhaben oder etwas Offenes gilt: drei Wochen, mit genanntem Tag bis kurz danach. said: wann es geschrieben wurde
    (die Auswertung kommt manchmal erst Tage später, dann ist „morgen“ schon vorbei)."""
    out = n + 21 * 86400
    if d := _BORN.search(text):
        month = int(d[3]) if d[3] else [m[:3].lower() for m in clock.MONTHS].index(d[2].lower()) + 1
        today = clock.local(said or n).date()
        for year in (today.year, today.year + 1):
            try:
                day = date(year, month, int(d[1]))
            except ValueError:
                break
            if day >= today:
                return max(out, clock.stamp(day, 12) + 2 * 86400)
    return out


def _matter(t: str) -> set[str]:
    """Worum es bei einer Verabredung geht („Eis“, „Kino“), ohne Namen, Tage und Wörter, die überall stehen."""
    return {w[:5] for w in re.findall(r"[a-zäöüß]{3,}", t.lower()) if w not in check.STOP and w not in _EVERY}


_EVERY = {w.lower() for w in (*clock.DAYS, *clock.MONTHS)} | set("treffen treff sich zusammen gemeinsam uhr abend abends morgens mittag mittags nachmittag nachmittags wochenende gehen essen".split()) - {"essen"}


def _brief(what: str, where: str) -> str:
    """„Schlittschuhlaufen, Eishalle“: für Leiste und Karte. title ist der ganze Satz für das Modell."""
    what = what.strip(" .")
    return what[:1].upper() + what[1:] + (f", {where}" if what and where and where.lower() not in what.lower() else "")


def _meetings(c, x: dict, items: list[dict], n: int):
    """Verabredungen der beiden. Eine neue löst die alte ab, wenn es um denselben Tag oder dieselbe Sache geht; wird sie nur
    noch einmal erwähnt, bleibt sie, wie sie ist."""
    who, old, late = x["fig"]["id"], list(x["plans"]), list(x["late"])

    def drop(p: dict, by: int | None = None):
        db.replace(c, "plan", p["id"], m["ids"], by, status="abgelehnt")
        (old if p in old else late).remove(p)

    def known(start: int) -> bool:
        """Läuft das Treffen um diese Zeit schon, oder steht nach dieser Nachricht ein Eintrag „Treffen“ (auch ausgefallen)? Dann ist es keine neue Verabredung."""
        return c.execute("SELECT 1 FROM plan WHERE person = ? AND kind = 'treffen' AND ABS(w_start - ?) < 1800 AND (status = 'fällig' OR status = 'angenommen' AND w_start <= ? OR status IN ('erledigt', 'abgelehnt') AND EXISTS "
                         "(SELECT 1 FROM message h WHERE h.chat = plan.chat AND h.id > ? AND h.kind = 'hinweis' AND h.deleted IS NULL AND json_extract(h.extra, '$.treffen.zeit') BETWEEN plan.w_start - 9000 AND plan.w_start)) "
                         f"AND {db.live('plan')}", (who, start, n, m["id"])).fetchone() is not None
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
        names = _matter(x["me"]["name"] + " " + x["fig"]["name"])
        what, fixed = _matter(f["was"]) - names, bool(start) and f["stand"] == "ausgemacht"
        near = [p for p in old if (clock.local(p["w_start"]).date() == day if day else True)]
        if f["stand"] == "abgesagt":
            pool = old + late  # auch, was gerade erst angefangen hat: „ich schaffs nicht mehr“
            hit, near = [p for p in pool if _matter(p["title"]) & what], [p for p in pool if clock.local(p["w_start"]).date() == day] if day else old
            off = c.execute("SELECT DISTINCT p.title, p.w_start FROM replaced r JOIN plan p ON p.id = r.row WHERE r.tbl = 'plan' AND r.undone = 0 AND r.by IS NULL AND p.person = ? AND p.status = 'abgelehnt' AND r.message BETWEEN ? AND ?",
                            (who, x["new"][0]["id"], x["new"][-1]["id"])).fetchall()
            if off:  # Diese Absage gilt schon (turn.called_off). Eine andere Verabredung darf sie nicht mitnehmen, auch keine gleicher Art an einem anderen Tag
                same = [clock.local(r["w_start"]).date() for r in off if _matter(r["title"]) & what]
                near = [p for p in hit if p in near and day and day not in same] if same else hit
            else:
                near = near or hit or old  # das Datum der Absage stimmt oft nicht
            for p in near if len(near) < 2 else [p for p in near if _matter(p["title"]) & what]:
                drop(p)
            continue
        if not start and near:
            continue  # „freu mich auf samstag“ ist keine neue Verabredung
        if day and (start or clock.stamp(day, 23, 59)) < m["w_at"] or start > n + 60 * 86400:
            continue
        if start and known(start):
            continue
        if any(p["status"] == "angenommen" and abs(p["w_start"] - start) < 1800 and (not fixed or p.get("chat", x["home"]) != x["home"] and (not what or _matter(p["title"]) & what)) for p in near):
            continue  # „steht samstag 15 uhr noch?“, oder ein Treffen aus der Gruppe, zu zweit nur bestätigt
        gone = []
        for p in [p for p in old if p in x["plans"]]:  # nur Früheres: Aus einem Gespräch können zwei Treffen an einem Tag kommen
            same = bool(_matter(p["title"]) & what) or p in near and start and abs(p["w_start"] - start) < 2 * 3600
            if p["status"] == "vorgeschlagen" and (fixed or same) or fixed and same:  # Ein bloßer Vorschlag löst nie etwas Ausgemachtes ab
                gone.append(p)
        end = start or (clock.stamp(day, 23, 59) if day else n + 7 * 86400)
        status = "angenommen" if fixed else "vorgeschlagen"
        pid = db.derived(c, "plan", m["ids"], person=who, chat=x["home"], kind="treffen", title=f["satz"], short=_brief(f["was"], f["ort"]), place=f["ort"], w_start=end, w_end=end + (2 * 3600 if start else 0), status=status)
        for p in gone:
            drop(p, pid)
        old.append({"id": pid, "title": f["satz"], "status": status, "w_start": end})


def _repeated(cause: str, known: list[str], x: dict) -> bool:
    """Steht dieser Grund im selben Streit schon da, nur anders gesagt? „Tom hat Mara angelogen.“ nach „Tom hat Mara angelogen, um nicht ins Kino zu müssen.“"""
    names = {w[:7] for n in x["names"].values() for w in check.words(n)}
    old, new = {w[:7] for k in known for w in check.words(k)}, {w[:7] for w in check.words(cause)} - names
    return not new or len(new & old) >= 0.5 * len(new)


def _relation(c, x: dict, d: dict, by_nr: dict, n: int, _clean):
    who, uid = x["fig"]["id"], x["me"]["id"]
    rel = people.relation(c, who, uid)
    last = x["new"][-1]["id"]

    def note(what: str, cause: str, nr: int):
        db.derived(c, "relation_log", [(by_nr.get(nr) or {"id": last})["id"]], a=who, b=uid, w_at=n, what=what, cause=cause)
    s, v, was = d["streit"], d["vertrauen"], rel["conflict"]
    fine = bool(v["grund"]) and _clean(v["grund"])
    fell = fine and v["stand"] == "gesunken"
    if was:  # Derselbe Anlass kostet nur einmal Vertrauen, egal wie oft sie noch darüber reden
        known = [r[0] for r in c.execute("SELECT cause FROM relation_log WHERE a = ? AND b = ? AND what IN ('Streit', 'Vertrauen gesunken') AND id > (SELECT COALESCE(MAX(id), 0) FROM relation_log WHERE a = ? AND b = ? AND what IN ('Streit beigelegt', 'Streit vorbei')) "
                                         "ORDER BY id", (who, uid, who, uid))]
        fell = fell and bool(s.get("neu")) and s["stand"] == "weiter offen" and len(known) < 6 and not _repeated(v["grund"], known, x)
    if s["stand"] in _OPEN and s["worum"] and _clean(s["worum"]) and (not was and s["stand"] in ("offen", "entschuldigt") or was and fell):
        note("Streit", s["worum"], v["zeile"] if s["stand"] == "entschuldigt" and fell else s["zeile"])
        c.execute("UPDATE relation SET conflict = ? WHERE a = ? AND b = ?", (s["worum"], who, uid))
        rel["conflict"] = s["worum"]
    if s["stand"] == "entschuldigt" and rel["conflict"]:
        if not rel["sorry"]:
            his = [m["id"] for m in x["new"] if m["sender"] == uid and m["kind"] == "text"]
            m = by_nr.get(s["zeile"])
            db.derived(c, "relation_log", [m["id"] if m and m["id"] in his else his[-1]], a=who, b=uid, w_at=n, what="Entschuldigung", cause="")
    elif s["stand"] == "beigelegt":
        if rel["conflict"]:
            note("Streit beigelegt", "", s["zeile"])
            c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (who, uid))
            rel["conflict"] = None
        if d["gefühl"]["wie"] not in _ANGRY:  # Wer sich vertragen hat, ist auch nicht mehr wütend
            c.execute(f"UPDATE state SET w_until = ? WHERE person = ? AND kind = 'gefühl' AND w_until > ? AND text IN ({','.join('?' * len(_ANGRY))})", (n, who, n, *_ANGRY))
        if was and v["stand"] != "gestiegen":
            v, fine = {"stand": "gestiegen", "grund": f"{x['me']['name']} und {x['fig']['name']} haben sich vertragen.", "zeile": s["zeile"]}, True
    elif was and s["stand"] == "kein Thema":  # niemand schmollt ewig, wenn es nie wieder Thema ist
        r = c.execute("SELECT MAX(w_at) FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit'", (who, uid)).fetchone()[0]
        if n - (r or 0) > 4 * 86400:
            note("Streit vorbei", "", 0)
            c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (who, uid))
            rel["conflict"] = None
    step = {"gesunken": -6 if fell else 0, "gleich": 0, "gestiegen": 3}[v["stand"]] if fine else 0
    if step and c.execute("SELECT 1 FROM relation_log WHERE a = ? AND b = ? AND what = ? AND w_at > ?", (who, uid, "Vertrauen " + v["stand"], n - 12 * 3600)).fetchone():
        step = 0  # höchstens ein Schritt je Richtung und halbem Tag
    trust = max(0, min(100, rel["trust"] + step))
    if step:
        note("Vertrauen " + v["stand"], v["grund"], v["zeile"])
        c.execute("UPDATE relation SET trust = ? WHERE a = ? AND b = ?", (trust, who, uid))
    # Stufe: höchstens eine je Woche und nie im Streit
    i = people.STAGES.index(rel["stage"]) + 1
    if x["via"] or i >= len(people.STAGES) or rel["conflict"] or n - (rel["w_changed"] or 0) < WEEK and rel["stage"] != "fremd":
        return
    days, active, count, need = NEXT[people.STAGES[i]]
    met = rel["w_since"] or n
    k = c.execute("SELECT COUNT(*), COUNT(DISTINCT CASE WHEN sender = ? THEN (w_at + 7200) / 86400 END) FROM message WHERE chat = ? AND kind = 'text' AND deleted IS NULL", (uid, x["home"])).fetchone()  # Tage, an denen nur sie schrieb, zählen nicht
    if n - met >= days * 86400 and k[1] >= active and k[0] >= count and trust >= need:
        c.execute("UPDATE relation SET stage = ?, w_changed = ? WHERE a = ? AND b = ?", (people.STAGES[i], n, who, uid))
        db.insert(c, "relation_log", a=who, b=uid, w_at=n, what="Stufe " + people.STAGES[i], cause=f"{k[0]} Nachrichten an {k[1]} Tagen")


# ------------------------------------------------------------------ zusammenfassen
def _short(srv, q: str, text: str, words: int) -> str:
    for seed in (1, 2, 3):  # ohne Zusammenfassung wäre dieser Teil des Gesprächs verloren
        t = srv.ask_json([{"role": "user", "content": q + "\n\n" + text}], _obj(zusammenfassung=_str(words * 9)), n=words * 4, temp=0.2 * seed, seed=seed)
        t = re.sub(r"\s+", " ", (t or {}).get("zusammenfassung", "")).strip()
        if len(t) > 20 and (t := guard.clean(srv, t)):
            return t
    return ""


def _write(srv, me: str, name: str, text: str, words: int) -> str:
    q = (f"Fasse zusammen, was zwischen {me} und {name} passiert ist. Schreib an {name} gerichtet: „du“ ist {name}, {me} heißt {me}. Höchstens {words} Wörter, einfache Sätze in der Vergangenheit, in zeitlicher Reihenfolge. "
         "Wichtig sind Ereignisse, Abmachungen, was jemand von sich erzählt hat und echter Streit, mit Namen und Zahlen genau wie im Text. Was es nicht gab, erwähnst du nicht. Lass Smalltalk und einzelne Uhrzeiten weg und erfinde nichts.")
    return _short(srv, q, text, words)


def _tale(srv, me: str, text: str, words: int) -> str:
    q = (f"Fasse zusammen, was in dieser Geschichte bisher passiert ist. Höchstens {words} Wörter, einfache Sätze in der Vergangenheit, in zeitlicher Reihenfolge, alle mit Namen, auch {me}. Wichtig sind Ereignisse, "
         "Entscheidungen, Versprechen, Verletzungen, Gegenstände, wer jetzt was weiß und wie die Figuren zueinander stehen. Lass Stimmung und Wortwechsel weg, deute nichts und erfinde nichts.")
    return _short(srv, q, text, words)


def _crowd(srv, who: str, text: str, words: int) -> str:
    q = (f"Fasse zusammen, was in dieser Messenger-Gruppe mit {who} passiert ist. Höchstens {words} Wörter, einfache Sätze in der Vergangenheit, in zeitlicher Reihenfolge, alle mit Namen. Wichtig sind Ereignisse, "
         "Abmachungen, was jemand von sich erzählt hat, echter Streit und Witze, die immer wiederkamen, mit Namen und Zahlen genau wie im Text. Was es nicht gab, erwähnst du nicht. Lass Smalltalk und einzelne Uhrzeiten weg und erfinde nichts.")
    return _short(srv, q, text, words)


def _teller(c, w: db.World, chat: int) -> tuple:
    """→ (Person, für die zusammengefasst wird, oder None; Funktion Nachrichten → (Text, verwendete Nummern); Funktion zum Schreiben)"""
    me = people.me(c)
    figs = {r[0]: people.figure(c, r[0]) for r in c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchall()}
    tell = scene.is_tale(w, c, chat)
    if tell or group.is_group(c, chat):  # eine Geschichte, für alle dieselbe
        names = mind.names(c, chat)

        def tale(ms):
            keep = [m for m in ms if m["kind"] == "text" and mind.usable(m["extra"]) or mind.is_meeting(m)]
            return "\n\n".join(f"(Treffen: {m['extra']['treffen']['titel']})" if mind.is_meeting(m) else f"{names.get(m['sender'], '–')}: {m['text']}" for m in keep), [m["id"] for m in keep]
        return None, tale, lambda srv, text, words: _tale(srv, me["name"], text, words) if tell else _crowd(srv, group.listing(list(names.values())), text, words)
    fig = next(iter(figs.values()))

    def talk(ms):
        turns, used = mind.to_turns([m for m in ms if m["extra"].get("schutz") != "sexuell"], me, fig["id"])  # Abgewimmeltes muss sie sich nicht merken
        return "\n".join(f"{me['name']}: {t}" if a == "ich" else f"{fig['name']}: " + (" / ".join(t) or "(keine Antwort)") if a == "sie" else t for a, t in turns), used
    return fig["id"], talk, lambda srv, text, words: _write(srv, me["name"], fig["name"], text, words)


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
        person, log, write = _teller(c, w, chat)
        done = c.execute("SELECT digested FROM chat WHERE id = ?", (chat,)).fetchone()[0]
        cut, half = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ?", (chat,)).fetchone()[0], 0
        if stale:
            ms = mind.rows(c, chat, stale["first"] - 1, stale["last"])
        else:
            ms = mind.rows(c, chat, cut)
            cost = [mind.tokens(m["text"]) + 12 for m in ms]
            if sum(cost) < _most(c, w, chat):
                ms = []
            else:
                k = 0
                while k < len(ms) and half < min(SECTION, sum(cost) / 2) and ms[k]["id"] <= done:
                    half, k = half + cost[k], k + 1
                ms = ms[:k]
        span = (stale["first"], stale["last"]) if stale else (ms[0]["id"], ms[-1]["id"]) if ms else None
        said, used = log(ms)
    if used and (stale or half > LEAST):
        text = write(srv, said, 130)
        if not text:
            return False
        with w.write() as c:
            if stale:
                c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
            db.derived(c, "summary", used, chat=chat, person=person, first=span[0], last=span[1], text=text, w_at=clock.now(c))
    elif stale:  # von diesem Abschnitt ist nichts mehr da
        with w.write() as c:
            c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
    else:
        return False
    return True


def _merge(srv, w: db.World, chat: int):
    with w.read() as c:
        person, _, write = _teller(c, w, chat)
        olds = [dict(r) for r in c.execute("SELECT * FROM summary WHERE chat = ? AND stale = 0 AND replaced IS NULL ORDER BY last", (chat,))]
    if len(olds) > 2 and sum(mind.tokens(s["text"]) for s in olds) > MERGE:
        part = olds[:-1]
        text = write(srv, "\n".join(s["text"] for s in part), 200)
        if text:
            with w.write() as c:
                ids = [r[0] for s in part for r in c.execute("SELECT message FROM source WHERE tbl = 'summary' AND row = ?", (s["id"],))]
                new = db.derived(c, "summary", ids, chat=chat, person=person, first=part[0]["first"], last=part[-1]["last"], text=text, w_at=clock.now(c))
                c.executemany("UPDATE summary SET replaced = ? WHERE id = ?", [(new, s["id"]) for s in part])


def run(job: dict, cancelled):
    """Auftrag „notiz“: params welt, chat. Läuft im Hintergrund und weicht jeder Antwort und jedem Bild."""
    w, chat = db.world(job["params"]["welt"]), job["params"]["chat"]
    if w.kind == "rollenspiel":  # hier gibt es keine Notizen, nur die Geschichte bisher
        with w.write() as c:
            c.execute("UPDATE chat SET digested = (SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ?) WHERE id = ?", (chat, chat))
        if needs_compress(w, chat):
            _compress(jobs.load(scene.model(), cancelled), w, chat)
        return
    work(w, chat, lambda: jobs.load(MODEL, cancelled))


def work(w: db.World, chat: int, load):
    """Alles auswerten, was noch niemand ausgewertet hat. load: holt das Modell erst, wenn es wirklich etwas zu tun gibt."""
    xs = _load(w, chat)
    if not xs and not needs_compress(w, chat):
        return
    srv, asked = load(), set()
    while xs:
        x = xs[0]
        # Was der Schutz noch nicht entschieden hat, zuerst: Es darf sonst in keinen Prompt
        own = [m for m in x["ms"] if m["kind"] == "text" and (m["sender"] == x["me"]["id"] or m["extra"].get("geändert"))]
        ids, new = [m["id"] for m in own if m["extra"].get("schutz") == "prüfen" and m["id"] not in asked], [m["id"] for m in own if "schutz" not in m["extra"]]
        if ids or new:
            asked |= {*ids, *new}  # Ohne brauchbare Antwort bleibt es bei „prüfen“ und damit entfernt. Hier wird nicht ewig gefragt
            turn.clear_up(srv, w, x | {"check_ids": ids, "fresh": new})
            xs = _load(w, chat)
            continue
        got, cache = [], {}
        for x in xs:  # erst alle fragen, dann alles speichern: Eine Unterbrechung lässt nichts Halbes zurück
            if x["wrote"] or x["via"] and x["spoke"]:
                d = _ask(srv, x, cache)
                got.append((x, d, _allowed(srv, _texts(d))))
        for x, d, allowed in got:
            if not _store(w, x, d, allowed, x is got[-1][0]):
                break
        if not got:
            with w.write() as c:
                c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (xs[0]["upto"], chat))
        xs = _load(w, chat)
    _compress(srv, w, chat)


def _most(c, w: db.World, chat: int) -> int:
    return COMPRESS_GROUP if group.is_group(c, chat) and not scene.is_tale(w, c, chat) else COMPRESS


def needs_compress(w: db.World, chat: int) -> bool:
    with w.read() as c:
        if c.execute("SELECT 1 FROM summary WHERE chat = ? AND stale = 1 AND replaced IS NULL", (chat,)).fetchone():
            return True
        cut = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ?", (chat,)).fetchone()[0]
        return sum(mind.tokens(m["text"]) + 12 for m in mind.rows(c, chat, cut)) >= _most(c, w, chat)

