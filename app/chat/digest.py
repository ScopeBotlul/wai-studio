"""Nach ein paar ruhigen Minuten: aus dem Gespräch merken, was wichtig war, und Altes zusammenfassen.

Das Modell nennt nur Beobachtungen mit wörtlichem Zitat. Der Code prüft das Zitat und entscheidet, was daraus wird."""
from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import SequenceMatcher

from . import clock, db, guard, jobs, mind, people
from .turn import MODEL

CHUNK = 30            # so viele Nachrichten auf einmal, sonst übersieht das Modell zu viel
COMPRESS = 5600       # ab so vielen Tokens Verlauf wird die ältere Hälfte zusammengefasst
MERGE = 900           # ab so vielen Tokens werden Zusammenfassungen zu einer
# Steckbrief: Feld → was hineingehört. Leere Felder zwingen das Modell, an alles zu denken.
FORM = {"beruf": "was {x} arbeitet oder lernt", "alter": "Alter oder Geburtstag", "wohnort": "wo {x} wohnt", "familie": "Angehörige, auch wie es ihnen geht", "freunde": "Freunde und wichtige Leute",
        "haustier": "Tiere mit Art, Name, Alter", "hobby": "was {x} in der Freizeit macht", "vorliebe": "was {x} mag", "abneigung": "was {x} nicht mag oder nicht kann", "gesundheit": "Krankheiten, Verletzungen",
        "vorhaben": "Pläne mit Zeitpunkt, aber nichts mit {y}", "erlebnis": "ein großes Ereignis, an das man sich nach Monaten noch erinnert"}
_NOW = re.compile(r"\b(?:gerade|jetzt|heute|momentan|im moment|wieder zu ?hause|gerne? nach hause)\b", re.I)  # Augenblicke sind keine Tatsachen
SINGLE = ("beruf", "alter", "wohnort")  # davon gibt es immer nur eine Angabe, die neue löst die alte ab
# Stufe → (Tage seit dem Kennenlernen, aktive Tage, Nachrichten, Vertrauen), alles muss erreicht sein
NEXT = {"bekannt": (3, 3, 60, 30), "vertraut": (14, 8, 300, 50), "eng": (45, 25, 1000, 70)}
WEEK = 7 * 86400
_str = lambda n: {"type": "string", "maxLength": n}  # noqa: E731


def _obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_line = {"type": "integer", "minimum": 0}


_ITEM = _obj(zitat=_str(160), satz=_str(160), ersetzt=_line)


def _form_schema(names: list[str]) -> dict:
    one = _obj(**{k: {"type": "array", "maxItems": 2, "items": _ITEM} for k in FORM})
    return _obj(**{n: one for n in names})


_BOND = _obj(treffen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), was=_str(80), tag=_str(10), uhrzeit=_str(5), ort=_str(60), stand={"type": "string", "enum": ["ausgemacht", "nur vorgeschlagen", "abgesagt"]},
                                                                    satz=_str(160))},
             versprochen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             nachfragen={"type": "array", "maxItems": 2, "items": _obj(zitat=_str(160), satz=_str(160))},
             erledigt={"type": "array", "maxItems": 5, "items": _obj(nummer=_line, zitat=_str(160))},
             gefühl=_obj(grund=_str(140), wie={"type": "string", "enum": ["nichts Besonderes", *mind.FEELINGS]}, stärke={"type": "integer", "minimum": 1, "maximum": 3}, zeile=_line),
             streit=_obj(worum=_str(140), stand={"type": "string", "enum": ["keiner", "offen", "beigelegt"]}, zeile=_line),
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


def _ask(srv, x: dict) -> dict | None:
    """Zwei kurze Fragen statt einer langen: Tatsachen, dann das Verhältnis der beiden."""
    me, name = x["me"]["name"], x["fig"]["name"]
    lines, last = [], None
    for m in x["ms"]:
        if gap := clock.gap(last, m["w_at"]):
            lines.append(gap)
        last = m["w_at"]
        t = "(liest und antwortet nicht)" if m["kind"] == "gelesen" else (mind.shown(m, me) or "(entfernt)") if m["sender"] == x["me"]["id"] else m["text"]
        lines.append(f"{'~' if m['id'] <= x['digested'] else m['nr']} {me if m['sender'] == x['me']['id'] else name}: {t}")
    known = "\n".join(f"[{f['id']}] {f['text']}" for f in x["known"]) or "(nichts)"
    head = f"Messenger-Chat zwischen {me} und {name}."
    chat = "CHAT (Zeilen mit ~ sind schon ausgewertet und nur für den Zusammenhang da)\n" + "\n".join(lines)
    fields = lambda x_, y_: "\n".join(f"{k}: " + people.fill(v, {"x": x_, "y": y_}) for k, v in FORM.items())  # noqa: E731
    mes = people.genitive(me)
    q = (f"{head} Fülle für beide einen Steckbrief aus, nur mit dem, was die Person hier selbst über ihr eigenes Leben schreibt.\n\nÜBER {name.upper()} IST SCHON BEKANNT\n{x['own']}\n\n"
         f"SCHON NOTIERT\n{known}\n\n{chat}\n\nFelder (leere Liste, wenn nichts Neues dazu dasteht):\n{fields('die Person', 'dem anderen')}\n"
         "Je Eintrag: zitat: die entscheidenden Wörter aus der Nachricht dieser Person, genau abgeschrieben. "
         f"satz: ein vollständiger deutscher Satz mit Namen, der auch in einem Monat noch stimmt und alles Zusammengehörige enthält, zum Beispiel „{mes} Katze heißt Mimi und ist drei.“ oder „{me} ist Bäcker.“ "
         "ersetzt: Nummer in eckigen Klammern, wenn der Satz etwas schon Notiertes berichtigt oder ergänzt, sonst 0.\n"
         f"Nicht aufschreiben: was gerade eben ist, Kleinigkeiten des Tages, Witze, Bluffs, Übertreibungen, Vermutungen, Fragen und was {me} und {name} miteinander machen. Über {name} nur, was oben noch nicht bekannt ist.")
    facts = srv.ask_json([{"role": "user", "content": q}], _form_schema([me, name]), n=1100, temp=0, seed=1)
    open_ = "\n".join(f"[{f['id']}] {f['text']}" for f in x["open"]) or "(nichts)"
    first = clock.local(last).date()
    days = ", ".join(f"{('heute ' if not i else 'morgen ' if i == 1 else '') + clock.DAYS[(first + timedelta(i)).weekday()]} {first + timedelta(i)}" for i in range(9))
    q = (f"{head} Notiere, was zwischen den beiden offen ist und wie es steht. Meistens ist alles normal und die Listen sind leer.\n\nBISHER OFFEN\n{open_}\n\n{chat}\n\nEnde des Chats: {clock.long_label(last)}. Kalender: {days}.\n\n"
         f"treffen: Verabredungen der beiden nach dem letzten Stand des Chats. was: Kaffee, Kino … tag: Datum JJJJ-MM-TT, wenn es sich ergibt, sonst leer. uhrzeit: HH:MM am 24-Stunden-Tag, sonst leer. Es gilt der letzte Vorschlag. stand: „ausgemacht“ nur, wenn der andere genau diesem Tag und dieser Uhrzeit zugestimmt hat, sonst „nur vorgeschlagen“. "
         f"satz: zum Beispiel „{me} und {name} treffen sich am Freitag um 18 Uhr im Park.“\n"
         "versprochen: was einer dem anderen fest zugesagt hat, schuldet oder gewettet hat und noch aussteht. satz: ein kurzer Satz mit beiden Namen.\n"
         f"nachfragen: Wichtiges in {people.genitive(me)} Leben, das noch nicht ausgestanden ist und nach dem {name} in ein paar Tagen von selbst fragen würde (Krankheit, Prüfung, Umzug). satz: ein kurzer Satz mit Namen, was noch offen ist.\n"
         "zitat ist überall: die entscheidenden Wörter aus einer Nachricht, genau abgeschrieben.\n"
         "erledigt: Nummern aus BISHER OFFEN, die laut Chat eingelöst, abgesagt oder durch etwas Neues ersetzt sind, mit dem Zitat, das es zeigt. Was noch bevorsteht, ist nicht erledigt.\n"
         f"gefühl: wie es {name} am Ende des Chats geht. grund: ein kurzer Satz mit Namen, was passiert ist. wie: „nichts Besonderes“ bei normalem Geplänkel und Necken; besorgt, wenn {me} Kummer hat.\n"
         f"streit: worum: ein kurzer Satz mit Namen, sonst leer. stand: „offen“ nur, wenn {me} {name} ernsthaft verletzt oder belogen hat und das am Ende nicht geklärt ist. Necken, Handeln, ein schlechter Witz oder eine abgewimmelte Bemerkung ist kein Streit. "
         "„beigelegt“, wenn sie sich hier wieder vertragen haben.\n"
         f"vertrauen: grund: ein kurzer Satz mit Namen, sonst leer. stand: „gestiegen“, wenn {me} {name} etwas Persönliches anvertraut oder geholfen hat; „gesunken“, wenn {me} gelogen oder {name} im Stich gelassen hat; sonst „gleich“.\n"
         "zeile: Nummer der Nachricht, auf die es ankommt.")
    bond = srv.ask_json([{"role": "user", "content": q}], _BOND, n=900, temp=0, seed=1)
    return {"fakten": facts} | bond if facts and bond else None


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
        known = mind.facts_about(c, who, me["id"]) + mind.own_claims(c, who)
        own = [people.fill(fig["card"]["kurz"], fig["tok"])] + [people.fill(r["text"], me["tok"] | fig["tok"]) for r in
                                                               c.execute("SELECT text FROM knowledge WHERE owner = ? AND about = ? AND kind = 'eigen' AND via = 'vorlage'", (who, who))]
        return {"own": "\n".join(own), "chat": chat, "me": me, "fig": fig, "ms": ctx + ms, "new": ms, "digested": ch["digested"], "upto": ms[-1]["id"], "known": known[-30:], "open": mind.open_threads(c, who, me["id"])}


def _store(w: db.World, x: dict, d: dict, allowed: set[str]):
    def _clean(*texts: str) -> bool:
        return all(t in allowed for t in texts)
    me, fig, n_new = x["me"], x["fig"], {m["nr"]: m for m in x["new"]}
    who, uid, name = fig["id"], me["id"], fig["name"]
    know_ids, open_ids = {f["id"] for f in x["known"]}, {f["id"] for f in x["open"]}
    with w.write() as c:
        n = clock.now(c)
        texts = [f["text"] for f in x["known"]] + [f["text"] for f in x["open"]]

        def fresh(t: str) -> bool:
            return not any(SequenceMatcher(None, _norm(t), _norm(o)).ratio() > 0.82 for o in texts)
        for person, form in d["fakten"].items():
            about = uid if person == me["name"] else who
            for area, items in form.items():
                for f in items:
                    m = _proof(f["zitat"], x["new"], about)
                    swap = f["ersetzt"] in know_ids
                    if not m or not _clean(f["satz"], f["zitat"]) or person not in f["satz"] or not (swap or fresh(f["satz"])):
                        continue
                    if area not in ("vorhaben", "erlebnis", "familie", "gesundheit") and _NOW.search(f["satz"]) or about == who and area in SINGLE:
                        continue  # ihren Beruf und ihr Alter kennt die Figur aus ihrer Karte
                    if swap:
                        c.execute("UPDATE knowledge SET status = 'korrigiert', w_until = ? WHERE id = ? AND owner = ? AND about = ? AND via != 'vorlage'", (n, f["ersetzt"], who, about))
                    if area in SINGLE:
                        c.execute("UPDATE knowledge SET status = 'korrigiert', w_until = ? WHERE owner = ? AND about = ? AND slot = ? AND via != 'vorlage' AND status != 'korrigiert'", (n, who, about, area))
                    db.derived(c, "knowledge", [m["id"]], owner=who, about=about, kind="fakt" if about == uid else "eigen", slot=area, text=f["satz"], via="gelesen" if about == uid else "selbst",
                               quote=f["zitat"], w_at=m["w_at"], w_until=n + 21 * 86400 if area == "vorhaben" else None)
                    texts.append(f["satz"])
        for e in d["erledigt"]:
            if e["nummer"] in open_ids and _proof(e["zitat"], x["new"], None):
                c.execute("UPDATE knowledge SET status = 'erledigt', w_until = ? WHERE id = ?", (n, e["nummer"]))
        for f in d["treffen"]:
            m = _proof(f["zitat"], x["new"], None)
            if m and _clean(f["satz"], f["zitat"], f["was"], f["ort"]):
                _meeting(c, x, f, m, n)
        for f in d["versprochen"] + d["nachfragen"]:
            m = _proof(f["zitat"], x["new"], None)
            if m and _clean(f["satz"], f["zitat"]) and me["name"] in f["satz"] and fresh(f["satz"]):
                db.derived(c, "knowledge", [m["id"]], owner=who, about=uid, kind="faden", text=f["satz"], status="offen", quote=f["zitat"], w_at=m["w_at"], w_until=n + 21 * 86400)
                texts.append(f["satz"])
        g, last = d["gefühl"], x["new"][-1]
        src = [(n_new.get(g["zeile"]) or last)["id"]]
        if g["wie"] in mind.FEELINGS and _clean(g["grund"]):
            c.execute("UPDATE state SET w_until = ? WHERE person = ? AND kind = 'gefühl' AND (w_until IS NULL OR w_until > ?)", (n, who, n))  # das neue löst das alte ab
            db.derived(c, "state", src, person=who, kind="gefühl", text=g["wie"], strength=g["stärke"], cause=g["grund"], w_at=last["w_at"],
                       w_until=last["w_at"] + {1: 3, 2: 12, 3: 36}[g["stärke"]] * 3600)
        _relation(c, x, d, n_new, n, _clean)
        c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (x["upto"], x["chat"]))


def _meeting(c, x: dict, f: dict, m: dict, n: int):
    """Verabredung mit den beiden: höchstens eine offene, die neueste gilt. Ohne brauchbaren Zeitpunkt bleibt sie ein Vorschlag."""
    who = x["fig"]["id"]
    c.execute("UPDATE plan SET status = 'abgelehnt' WHERE person = ? AND chat = ? AND kind = 'treffen' AND status IN ('vorgeschlagen', 'angenommen')", (who, x["chat"]))
    if f["stand"] == "abgesagt":
        return
    try:
        start = clock.stamp(date.fromisoformat(f["tag"]), *map(int, (f["uhrzeit"] or "").split(":")))
    except (ValueError, TypeError):
        start = 0
    if start < m["w_at"] or start > n + 60 * 86400:
        start = 0
    db.derived(c, "plan", [m["id"]], person=who, chat=x["chat"], kind="treffen", title=f["satz"], place=f["ort"], w_start=start or n + 7 * 86400, w_end=(start or n + 7 * 86400) + 2 * 3600,
               status="angenommen" if start and f["stand"] == "ausgemacht" else "vorgeschlagen")


def _relation(c, x: dict, d: dict, by_nr: dict, n: int, _clean):
    who, uid = x["fig"]["id"], x["me"]["id"]
    rel = people.relation(c, who, uid)
    last = x["new"][-1]["id"]

    def note(what: str, cause: str, nr: int):
        db.derived(c, "relation_log", [(by_nr.get(nr) or {"id": last})["id"]], a=who, b=uid, w_at=n, what=what, cause=cause)
    s = d["streit"]
    if s["stand"] == "offen" and s["worum"] and _clean(s["worum"]):
        if not rel["conflict"]:
            note("Streit", s["worum"], s["zeile"])
        c.execute("UPDATE relation SET conflict = ? WHERE a = ? AND b = ?", (s["worum"], who, uid))
        rel["conflict"] = s["worum"]
    elif s["stand"] == "beigelegt" and rel["conflict"]:
        note("Streit beigelegt", rel["conflict"], s["zeile"])
        c.execute("UPDATE relation SET conflict = NULL WHERE a = ? AND b = ?", (who, uid))
        rel["conflict"] = None
    elif rel["conflict"]:  # niemand schmollt ewig, wenn es nie wieder Thema ist
        r = c.execute("SELECT MAX(w_at) FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit'", (who, uid)).fetchone()[0]
        if n - (r or 0) > 4 * 86400:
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
         "Nenne Ereignisse, Abmachungen, Streit und Versöhnung, wichtige Erzähltes und laufende Witze, mit Namen und Zahlen genau wie im Text. Lass Smalltalk weg und erfinde nichts.\n\n" + text)
    t = srv.ask_json([{"role": "user", "content": q}], _obj(zusammenfassung=_str(words * 9)), n=words * 4, temp=0.2, seed=1)
    t = re.sub(r"\s+", " ", (t or {}).get("zusammenfassung", "")).strip()
    return t if len(t) > 20 and guard.scan(t).level == "ok" else ""


def _compress(srv, w: db.World, chat: int):
    with w.write() as c:
        # Ist eine zusammengelegte Zusammenfassung veraltet, gelten wieder die Teile, aus denen sie entstand
        while c.execute("DELETE FROM summary WHERE chat = ? AND stale = 1 AND id IN (SELECT replaced FROM summary WHERE replaced IS NOT NULL)", (chat,)).rowcount:
            pass
    while _compress_one(srv, w, chat):
        pass
    _merge(srv, w, chat)


def _compress_one(srv, w: db.World, chat: int) -> bool:
    """Einen veralteten Abschnitt neu schreiben oder die ältere Hälfte des Verlaufs zusammenfassen. True: Es gibt vielleicht noch mehr zu tun."""
    with w.read() as c:
        me = people.me(c)
        fig = people.figure(c, c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ?", (chat, me["id"])).fetchone()[0])
        done = c.execute("SELECT digested FROM chat WHERE id = ?", (chat,)).fetchone()[0]
        stale = c.execute("SELECT * FROM summary WHERE chat = ? AND stale = 1 AND replaced IS NULL ORDER BY first LIMIT 1", (chat,)).fetchone()
        cut = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ? AND stale = 0", (chat,)).fetchone()[0]
        if stale:
            ms = mind.rows(c, chat, stale["first"] - 1, stale["last"])
        else:
            ms = mind.rows(c, chat, cut)
            cost = [mind.tokens(m["text"]) + 12 for m in ms]
            if sum(cost) < COMPRESS:
                ms = []
            else:
                half, k = 0, 0
                while k < len(ms) and half < sum(cost) / 2 and ms[k]["id"] <= done:
                    half, k = half + cost[k], k + 1
                ms = ms[:k]
        turns, used = mind.to_turns(ms, me, fig["id"])
    if used and (len(used) > 10 or stale):
        text = _write(srv, me["name"], fig["name"], "\n".join(f"{me['name']}: {t}" if a == "ich" else f"{fig['name']}: " + (" / ".join(t) or "(keine Antwort)") if a == "sie" else t for a, t in turns), 130)
        if not text:
            return False
        with w.write() as c:
            if stale:
                c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
            db.derived(c, "summary", used, chat=chat, person=fig["id"], first=stale["first"] if stale else ms[0]["id"], last=stale["last"] if stale else ms[-1]["id"], text=text, w_at=clock.now(c))
    elif stale:  # von diesem Abschnitt ist nichts mehr da
        with w.write() as c:
            c.execute("DELETE FROM summary WHERE id = ?", (stale["id"],))
    return bool(stale)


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
        if any(m["sender"] == x["me"]["id"] and m["kind"] == "text" for m in x["new"]):
            d = _ask(srv, x)
            if d is None:
                raise RuntimeError("Die Auswertung des Gesprächs war unvollständig.")
            _store(w, x, d, _allowed(srv, d))
        else:
            with w.write() as c:
                c.execute("UPDATE chat SET digested = MAX(digested, ?) WHERE id = ?", (x["upto"], chat))
        x = _load(w, chat)
    _compress(srv, w, chat)


def needs_compress(w: db.World, chat: int) -> bool:
    with w.read() as c:
        if c.execute("SELECT 1 FROM summary WHERE chat = ? AND stale = 1 AND replaced IS NULL", (chat,)).fetchone():
            return True
        cut = c.execute("SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ? AND stale = 0", (chat,)).fetchone()[0]
        return sum(mind.tokens(m["text"]) + 12 for m in mind.rows(c, chat, cut)) >= COMPRESS

