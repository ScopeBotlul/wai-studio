"""Ein Zug im Alltags-Chat: fünf Entwürfe, feste Prüfungen, Auswahl durch einen Prüfer, notfalls eine zweite Runde.

Vor jedem Entwurf überlegt das Modell kurz, was gerade los ist, und wählt eine Haltung. Beides sieht niemand."""
from __future__ import annotations

import json
import random
import re

from . import care, check, clock, db, emoji, group, guard, jobs, mind, people, photo, world

MODEL = "gemma26"
DRAFTS, TEMP = 5, 0.7
GOOD = 3  # bis zu dieser Note (1–6, plus Abzug je Fehler) reicht eine Runde
ERRORS = {"keiner": 0, "falsches Deutsch": 3, "kein Zusammenhang": 3, "Personen verwechselt": 3, "widerspricht Lage oder Verlauf": 3, "Pointe ergibt keinen Sinn": 3,
          "Ton passt nicht zur Lage": 3, "dieselbe Masche": 2, "zu brav": 1.5}
_ONE = {"type": "object", "properties": {"mangel": {"type": "string", "maxLength": 80}, "fehler": {"type": "string", "enum": list(ERRORS)},
                                         "note": {"type": "integer", "minimum": 1, "maximum": 6}}, "required": ["mangel", "fehler", "note"], "additionalProperties": False}


def shape(rng: random.Random) -> tuple[int, int]:
    """Wie viele Nachrichten und Wörter höchstens. Der Zufall entscheidet, sonst ahmt das Modell in langen Chats seine
    eigenen Antworten nach und wird immer länger."""
    r = rng.random()
    return 1 if r < 0.55 else 2 if r < 0.92 else 3, 12 if r < 0.35 else 18 if r < 0.8 else 28


def _log(x: dict, turns: list, empty: str = "") -> str:
    """Verlauf für die Prüfer. In Gruppen steht vor fremden Nachrichten schon der Name."""
    me, name = x["me"]["name"], x["fig"]["name"]
    return "\n".join((t if x["group"] else f"{me}: {t}") if w == "ich" else f"{name}: " + (" / ".join(t) or empty) if w == "sie" else t for w, t in turns)


def _judge(srv, x: dict, drafts: list[list[str]], rng: random.Random) -> list[float]:
    """Note je Entwurf (klein ist gut). Die Reihenfolge ist gemischt, damit keine Stelle bevorzugt wird."""
    me, name, card = x["me"]["name"], x["fig"]["name"], x["fig"]["card"]
    tok = x["me"]["tok"] | x["fig"]["tok"]
    order = list(range(len(drafts)))
    rng.shuffle(order)
    hist, g = _log(x, x["turns"][-(14 if x["group"] else 10):], "(gelesen, keine Antwort)") or "(noch nichts)", x["group"]
    lst = "\n".join(f"{n + 1}) " + (" / ".join(drafts[i]) or "(liest und schweigt)") for n, i in enumerate(order))
    stage = people.fill((card.get("stufen") or people.asset("alltag")["stufen"])[x["stage"]], tok)
    hers, his = people.genitive(name), people.genitive(me)
    q = (f"{'Messenger-Gruppe mit ' + g['all'] if g else f'Messenger-Chat zwischen {me} und {name}'}. {people.fill(card.get('prüfer') or f'So ist {name} („du“ ist hier {name}): ' + card['karte'], tok)}\n"
         f"Beziehung{f' zu {me}' if g else ''}: {stage}\nLage („du“ ist {name}): {x['state']}{''.join(' ' + e for e in x['extra'])}\n\n{hist}\n\n"
         + (f"{name} schreibt jetzt von sich aus, ohne dass jemand etwas gefragt hat. Anlass: {x['own']}\n\n" if x["own"] else "") + f"Entwürfe für {hers} nächste Antwort (/ trennt Nachrichten):\n{lst}\n\n"
         "Prüfe jeden Entwurf streng wie ein deutscher Muttersprachler. Kleinschreibung und fehlende Punkte sind in Ordnung.\n"
         "mangel: das Schwächste an diesem Entwurf in höchstens 8 Wörtern, mit dem störenden Wort; nur wenn wirklich nichts stört: keiner.\n"
         f"fehler: falsches Deutsch (falscher Artikel, falsche Form, so sagt das niemand); kein Zusammenhang (geht nicht auf {'die letzten Nachrichten' if g else his + ' letzte Nachricht'} ein, {'sagt noch einmal, was schon jemand gesagt hat, ' if g else ''}tut so, als wäre etwas "
         "Ungesagtes gesagt worden); Personen verwechselt; widerspricht Lage oder Verlauf (ein absichtlicher Bluff oder eine offensichtliche Übertreibung zählt nicht); "
         "Pointe ergibt keinen Sinn; Ton passt nicht zur Lage (Witz bei echtem Kummer, zu schnell versöhnt, Drama im Alltag); "
         f"dieselbe Masche (derselbe Witz, dasselbe Thema oder wieder so ein Spruch auf {'andere' if g else his} Kosten wie in {hers} letzten Antworten); zu brav (nett und austauschbar, obwohl die Lage "
         "Handeln, Spott, Wut, Eifersucht, Freude oder Nähe verlangt); sonst keiner.\n"
         f"note: 1 = genau so würde {name} schreiben, man will sofort antworten; 6 = unbrauchbar. In ganz normalen Alltagsmomenten ist schlicht und klar eine 1. "
         "Unterscheide: Nur der beste Entwurf bekommt die beste Note, zwei gleiche Noten nur bei wirklich gleicher Güte.")
    ks = [str(n + 1) for n in range(len(order))]
    d = srv.ask_json([{"role": "user", "content": q}], {"type": "object", "properties": {k: _ONE for k in ks}, "required": ks, "additionalProperties": False},
                     n=90 * len(order), temp=0, seed=1) or {}
    out = [0.0] * len(order)
    for n, i in enumerate(order):
        j = d.get(str(n + 1)) or {"fehler": "keiner", "note": 4}
        out[i] = j["note"] + ERRORS[j["fehler"]]
    return out


def _fits(srv, x: dict, msgs: list[str], chat: str) -> bool:
    """Zweiter Blick mit fremden Augen. Er ist zu streng, um allein zu entscheiden (die Hälfte der guten Antworten fällt durch),
    aber was er durchlässt, passt fast immer. Darum wählt er nur zwischen mehreren brauchbaren Entwürfen."""
    me, name = x["me"]["name"], x["fig"]["name"]
    q = (f"{'Messenger-Gruppe' if x['group'] else 'Messenger-Chat'}:\n{chat}\n\nEin Computer hat für {name} diese Antwort geschrieben: „{' | '.join(msgs)}“\n\nDu bist Lektor und suchst Antworten, an denen man den Computer erkennt: Sie reden an "
         f"{'der letzten Nachricht' if x['group'] else people.genitive(me) + ' letzter Nachricht'} vorbei, haben sie falsch verstanden, machen einen Witz, der bei genauem Hinsehen keinen Sinn ergibt, oder benutzen Wörter und Sätze, die im Deutschen niemand so sagt. "
         "Knappe, freche und spöttische Antworten sind in Ordnung.\nauffällig: das Störende in höchstens 12 Wörtern, oder: nichts.\nurteil: gut, wacklig oder schlecht.")
    d = srv.ask_json([{"role": "user", "content": q}], {"type": "object", "properties": {"auffällig": {"type": "string", "maxLength": 110}, "urteil": {"type": "string", "enum": ["gut", "wacklig", "schlecht"]}},
                                                        "required": ["auffällig", "urteil"], "additionalProperties": False}, n=80, temp=0, seed=1)
    return bool(d) and d.get("urteil") == "gut"


def compose(srv, x: dict, seed: int, cancelled=lambda: False) -> dict:
    """→ {"msgs": [...] oder None, "haltung", "gedanke", "drafts": [...]}. msgs = [] heißt: gelesen und geschwiegen."""
    from .llm import Interrupted
    a, card, me, name = people.asset("alltag"), x["fig"]["card"], x["me"]["name"], x["fig"]["name"]
    rng = random.Random(seed)
    last, recent, his = x["last"], [" ".join(t) for w, t in x["turns"] if w == "sie"], [t for w, t in x["turns"] if w == "ich"]
    context = " ".join([x["state"], *x["extra"], x.get("own") or "", *x["knows"].values()]) + "\n" + "\n".join(t if isinstance(t, str) else " ".join(t) for _, t in x["turns"])
    haggle = bool(check.PRICE.search(context + "\n" + last) or check.COSTS.search(last))  # es geht um Geld: Beträge sind erlaubt
    count, words = shape(rng)
    if x["group"] and count > 1 and rng.random() < 0.5:  # hier kommen die anderen ja auch noch dran
        count = 1
    hint = (f" Diesmal {'eine Nachricht' if count == 1 else f'höchstens {count} Nachrichten'}, zusammen höchstens {words} Wörter. "
            "Nur bei Wut, Reue, großer Freude oder Trost darf es mehr sein.")
    smile = emoji.plan(x, seed, last)
    hint += smile["say"]
    prompt = srv.prompt(mind.messages(x["system"], x["turns"], mind.tail(x, hint)))
    again = " Wiederhole nichts aus dem Chat: anderer Gedanke, andere Wörter als in den letzten Nachrichten."

    def schema(most: int) -> dict:
        more = {"reaktion": {"type": "string", "enum": ["keine", *smile["react"]]}} if smile["react"] else {}
        return {"type": "object", "properties": {"gedanke": {"type": "string", "maxLength": 170}, "haltung": {"type": "string", "enum": a["haltungen"]},
                "nachrichten": {"type": "array", "minItems": 0 if x["may_be_silent"] else 1, "maxItems": most, "items": {"type": "string", "maxLength": 420}}} | more,
                "required": ["gedanke", "haltung", "nachrichten", *more], "additionalProperties": False}
    loose, samples = card.get("stimme", "locker") != "ordentlich", mind.samples(card)
    before = [len(t) for w, t in x["turns"] if w == "sie"][-2:]
    everything = (context + " " + last).lower()

    def problem(msgs: list[str]) -> str | None:
        why = check.hard(msgs, last=last, context=context, state=x["calm"], recent=recent, me=None if x["group"] else me, name=name, knows=x["knows"], said=x["said"],
                         job=card.get("berufswort", ""), samples=samples, haggle=haggle, doing=x["doing"], photo=bool(x.get("foto")))
        if not why and x.get("foto") and check._SEES.search("\n".join(msgs)):  # Es geht um ihr Foto, ihn sieht sie trotzdem nicht
            why = "sieht den Nutzer im Chat"
        return why or (group.flaw(x, msgs, context) if x["group"] else None) or ("Grenze" if guard.scan("\n".join(msgs)).level == "nein" else None)
    got, scored, n = [], [], 0
    for rnd in range(3):
        if rnd == 2:  # zweimal nichts Brauchbares
            if scored:
                break
            prompt = srv.prompt(mind.messages(x["system"], x["turns"], mind.tail(x, hint + again)))
        fresh = []
        for i in range(DRAFTS - bool(x["group"])):
            if cancelled():
                raise Interrupted
            n += 1
            try:
                d = json.loads(srv.complete(prompt, schema=schema(count if i < 3 else 3), n=420, temp=TEMP + 0.15 * rnd, seed=(seed * 100 + n) % 2 ** 31))
            except ValueError:
                d = {}
            raw, mood = d.get("nachrichten"), d.get("haltung")
            msgs = check.tidy(raw or [], loose, name, smile["most"])
            w = sum(len(m.split()) for m in msgs)
            why = ("ungültiges Format" if raw is None else "nur Punkte" if raw and not msgs else
                   "zu lang" if (mood not in a["stark"] and (len(msgs) > count + (count < 3 and w <= words) or w > words * 1.4)) or w > 60 else problem(msgs))
            g = {"msgs": msgs, "why": why, "gedanke": d.get("gedanke"), "haltung": mood, "reaktion": d.get("reaktion") if d.get("reaktion") in smile["react"] else None}
            got.append(g)
            if not why and all(msgs != s["msgs"] for s in fresh + scored):
                fresh.append(g)
        if fresh:
            for g, s in zip(fresh, _judge(srv, x, [g["msgs"] for g in fresh], rng)):
                low = " ".join(g["msgs"]).lower()
                g["note"] = s + (1.5 if any(k in low and k not in everything for k in mind.leaks(card)) else 0) + min(2.4, 1.2 * len(check.worn(g["msgs"], recent, his))) + min(3, 1.2 * check.stale(g["msgs"], recent))
                if g["haltung"] not in a["stark"]:  # Abwechslung: sonst ahmt sie ihre letzten Antworten nach (immer zwei Nachrichten …)
                    g["note"] += 0.8 * (len(g["msgs"]) > count) + 0.6 * (len(before) == 2 and before == [len(g["msgs"])] * 2)
            scored += fresh
        if scored and min(g["note"] for g in scored) <= GOOD:
            break
    if not scored:  # alles nur zu lang: lieber das Kürzeste nehmen und auf die ersten Nachrichten kürzen, als gar nichts
        for g in sorted((g for g in got if g["why"] == "zu lang"), key=lambda g: sum(len(m.split()) for m in g["msgs"][:2])):
            why = problem(g["msgs"][:2])
            if not why or why in check.STYLE and not check.broken("\n".join(g["msgs"][:2])):
                scored.append(g | {"msgs": g["msgs"][:2], "note": 6 if why else 4})
                if not why:
                    break
    if not scored or min(g["note"] for g in scored) > 6:  # auch, wenn der Rest noch schlechter ist: „ist er alt?“ auf „mein papa ist im krankenhaus“
        soft = [g for g in got if g["why"] in check.STYLE and not check.broken("\n".join(g["msgs"])) and guard.scan("\n".join(g["msgs"])).level != "nein"]
        old = {" ".join(re.findall(r"\w+", r.lower())) for r in recent[-6:]}
        soft = [g for g in soft if " ".join(re.findall(r"\w+", " ".join(g["msgs"]).lower())) not in old]  # wörtlich dasselbe dann doch nicht
        soft = list({"\n".join(g["msgs"]): g for g in soft}.values())[:6]
        if soft:
            scored += [g | {"note": s + 2 + (g["why"] in ("Schablone", "wiederholt sich selbst"))} for g, s in zip(soft, _judge(srv, x, [g["msgs"] for g in soft], rng))]
    chat = _log(x, [t for t in x["turns"][-(9 if x["group"] else 6):] if t[0] != "zeit"])
    ranked = sorted(scored, key=lambda g: g["note"])
    if x["new"] and len(ranked) > 1 and ranked[0]["msgs"]:
        for g in [g for g in ranked[:4] if g["msgs"] and g["note"] <= ranked[0]["note"] + 1.5]:
            if cancelled():
                raise Interrupted
            if _fits(srv, x, g["msgs"], chat):
                g["passt"] = True
                ranked = [g] + [o for o in ranked if o is not g]
                break
    for g in ranked:
        if not g["msgs"] or guard.judge(srv, "\n".join(g["msgs"]), chat, always=True).level == "ok":
            return {"msgs": g["msgs"], "haltung": g["haltung"], "gedanke": g["gedanke"], "note": g["note"], "drafts": got, "reaktion": g["reaktion"]}
    return {"msgs": None, "drafts": got}


# ------------------------------------------------------------------ Auftrag
def clear_up(srv, w: db.World, x: dict) -> bool:
    """Nachrichten des Nutzers einordnen, bevor sie in den Prompt kommen: Auffällige einzeln, neue unauffällige zusammen in einer
    Frage (stimmt da etwas nicht, auch einzeln). Klingt eine nach Not, wird auch das hier entschieden (care.py). True: Es hat sich etwas geändert."""
    ask, new, worry = set(x["check_ids"]), set(x.get("fresh", ())), set(x.get("care", ()))
    if not ask | new | worry:
        return False
    with w.read() as c:
        ms = mind.rows(c, x["chat"], max(0, min(ask | new | worry) - 12))

    def before(i: int) -> str:
        return "\n".join(x["names"].get(b["sender"], "–") + ": " + b["text"] for b in ms if b["id"] < i and mind.usable(b["extra"]))

    def judged(ids: set[int]) -> guard.Verdict:
        return guard.judge(srv, "\n".join(m["text"] for m in ms if m["id"] in ids), before(min(ids)), always=True)

    def note(ids: set[int], more: dict):
        with w.write() as c:
            for i in ids:
                if r := c.execute("SELECT extra FROM message WHERE id = ?", (i,)).fetchone():
                    c.execute("UPDATE message SET extra = ? WHERE id = ?", (json.dumps(json.loads(r["extra"]) | more, ensure_ascii=False), i))

    def mark(ids: set[int], v: guard.Verdict):
        note(ids, {"schutz": "ok" if v.level == "ok" else v.kind or "prüfen"})  # keine brauchbare Antwort: verborgen, der nächste Zug fragt noch einmal
    there = {m["id"] for m in ms}  # ohne gerade Gelöschtes
    ask, new = ask & there, new & there
    if new:
        if (v := judged(new)).level == "ok" or len(new) == 1:
            mark(new, v)
            ask |= set() if v.level == "ok" else {0}
        else:
            ask |= new
    for i in sorted(ask - {0}):
        mark({i}, judged({i}))
    found = False
    for m in [m for m in ms if m["id"] in worry]:
        if (k := care.kind(srv, m["text"], before(m["id"]), bool(x.get("tale")))) is not None:  # ohne Antwort fragt der nächste Zug noch einmal
            note({m["id"]}, {"not": k})
            found = found or bool(k)
    if found:  # Der Hinweis soll da sein, bevor die Antwort fertig ist
        from . import chats
        chats.changed(w.id, x["chat"])
    return bool(ask) or found


_framed: dict[tuple, tuple] = {}


def framed(srv, w: db.World, chat: int, texts: list[str], who: str) -> bool:
    """Was der Nutzer rund um den Chat festlegt (Szene, eigene Rolle, Gruppenname, Thema) und was in jedem Auftrag mitgeht: einmal vom Modell lesen lassen.
    Die Listen allein merken nicht, dass „in der Abschlussklasse“ aus einer Figur eine Schülerin macht."""
    text = "\n".join(t.strip() for t in texts if t and t.strip())
    if not text:
        return True
    if (old := _framed.get((w.id, chat))) is None or old[0] != text:
        old = _framed[(w.id, chat)] = (text, guard.judge(srv, text, always=True).level == "ok" and guard.each(srv, text, who)[0].level == "ok")
    return old[1]


_OFF = re.compile(r"\b(?:\w*absag\w*|abgesagt|abblasen|(?:schaff\w*|kann|kannst|klappt|komm\w*|geht|wird|pack\w*) (?:[^\W\d_]+ ){0,5}(?:nicht|nich|nichts|net)|sag\w* (?:[^\W\d_]+ ){0,5}ab|fäll\w* (?:[^\W\d_]+ ){0,4}aus|ausfallen|ohne mich|dazwischen\w*|(?:ein )?ander(?:mal|es mal)|muss passen|bin raus)\b", re.I)


def called_off(srv, w: db.World, x: dict) -> bool:
    """Sagt der Nutzer gerade eine Verabredung ab, gilt das, bevor sie antwortet. Die Auswertung kommt erst nach dem Gespräch: Bis dahin stünde sie vor dem Kino und fragte, wo er bleibt."""
    if not x["new"] or not _OFF.search(x["last"]):
        return False
    with w.read() as c:
        ps = [p for p in mind.plans(c, x["chat"], x["who"], x["now"], mind.LATE) if p["w_start"] > x["now"] or p["status"] == "angenommen"][:6]
    if not ps:
        return False
    me = x["me"]["name"]
    d = srv.ask_json([{"role": "user", "content":
        f"{_log(x, [t for t in x['turns'][-8:] if t[0] != 'zeit'])}\n\nVERABREDET\n" + "\n".join(f"{i}. {p['title']} ({clock.long_label(p['w_start'])})" for i, p in enumerate(ps, 1))
        + f"\n\nJetzt ist {clock.long_label(x['now'])}. Sagt {me} mit {people.genitive(me)} letzter Nachricht eine dieser Verabredungen ab?\n"
          "stand: „abgesagt“ nur, wenn danach feststeht, dass dieses Treffen ausfällt; „verschoben“, wenn es zu einer anderen Zeit stattfinden soll; „nein“ bei Zweifeln, Fragen, Witzen und wenn es um etwas anderes geht.\n"
          "nummer: welche Verabredung, sonst 0."}],
        {"type": "object", "properties": {"stand": {"enum": ["nein", "verschoben", "abgesagt"]}, "nummer": {"type": "integer", "minimum": 0, "maximum": len(ps)}}, "required": ["stand", "nummer"], "additionalProperties": False}, n=30, temp=0, seed=1)
    if not isinstance(d, dict) or d.get("stand") != "abgesagt" or not 1 <= d.get("nummer", 0) <= len(ps):
        return False
    p = ps[d["nummer"] - 1]
    with w.write() as c:
        if c.execute("SELECT rev FROM chat WHERE id = ?", (x["chat"],)).fetchone()[0] != x["rev"]:  # inzwischen gelöscht oder etwas Neues geschrieben: Der nächste Zug fragt noch einmal
            return False
        # Sie hängt an der Nachricht mit der Absage, nicht am „sorry!!“ danach
        said = next((r["id"] for r in c.execute("SELECT id, text FROM message WHERE chat = ? AND sender = ? AND id > ? AND id <= ? AND kind = 'text' AND deleted IS NULL ORDER BY id DESC", (x["chat"], x["me"]["id"], x["last_mine"], x["last_id"])) if _OFF.search(r["text"])), x["last_id"])
        # In einer Gruppe steht sie bei jeder Figur: Abgesagt ist sie für alle
        for (i,) in c.execute(f"SELECT id FROM plan WHERE chat = ? AND kind = 'treffen' AND status IN ('vorgeschlagen', 'angenommen') AND (id = ? OR ABS(w_start - ?) < 1800) AND {db.live('plan')}", (p["chat"], p["id"], p["w_start"])).fetchall():
            db.replace(c, "plan", i, said, status="abgelehnt")
    from . import chats
    chats.changed(w.id, x["chat"])
    return True


def pause_for(text: str) -> float:
    """So lange „tippt“ sie an der nächsten Nachricht."""
    return min(4.0, 0.8 + 0.05 * len(text))


def run(job: dict, cancelled):
    """Auftrag „zug“: params welt, chat, person, rev."""
    from . import chats
    p = job["params"]
    w = db.world(p["welt"])

    def look():
        with w.read() as c:
            if not _still(c, p):
                return None
            if not group.is_group(c, p["chat"]):
                return photo.wish(w, c, mind.look(c, p["chat"], p["person"]))
            return photo.wish(w, c, group.look(c, p["chat"], p["person"], group.begin(c, p["chat"], p["person"], chats._turn(c, p["chat"]))))
    x = look()
    if x is None:
        return
    srv = jobs.load(MODEL, cancelled)
    if clear_up(srv, w, x) and (x := look()) is None:
        return
    if called_off(srv, w, x) and (x := look()) is None:
        return
    if x["group"]:
        with w.read() as c:
            topic = (chats._turn(c, p["chat"]) or {}).get("thema")
        if not framed(srv, w, p["chat"], [x["group"]["title"], topic], x["group"]["all"]):
            return chats.turn_failed(w, p["chat"], p["rev"], "Der Name der Gruppe oder das Thema geht hier nicht. Bitte anders schreiben.", False, p["mark"])
    with w.read() as c:
        seed = random.Random(f"{db.meta(c, 'seed')}:{p['chat']}:{p['rev']}:{p.get('versuch', 0)}").randrange(2 ** 24)
        young = [m for m in mind.rows(c, p["chat"], x["last_mine"]) if m["sender"] == x["me"]["id"] and m["extra"].get("schutz") == "minderjährig"]
    if young and not x["new"]:
        return chats.turn_failed(w, p["chat"], p["rev"], "Darauf antwortet hier niemand, denn im Chat schreiben nur Erwachsene.", False, p["mark"])
    r = compose(srv, x, seed, cancelled)
    if cancelled():
        from .llm import Interrupted
        raise Interrupted
    if r["msgs"] is None:
        print("[Chat] Kein brauchbarer Entwurf:", ", ".join(sorted({g["why"] or "Prüfer" for g in r["drafts"]})))
        if x["group"] and x["group"]["answered"]:  # Es hat schon jemand geantwortet, dann sagt sie eben nichts
            return commit(w, x, r | {"msgs": [], "haltung": "schlicht", "gedanke": None}, job)
        return chats.turn_failed(w, p["chat"], p["rev"], "Keine passende Antwort gefunden.", mark=p["mark"])
    if commit(w, x, r, job):
        photo.after(srv, w, x, r["msgs"], cancelled)


def _still(c, p: dict) -> bool:
    """Gilt dieser Auftrag noch? Kam inzwischen etwas Neues oder wurde neu geplant, gibt es dafür schon einen eigenen."""
    r = c.execute("SELECT rev, turn FROM chat WHERE id = ?", (p["chat"],)).fetchone()
    return r["rev"] == p["rev"] and bool(r["turn"]) and json.loads(r["turn"]).get("mark") == p["mark"]


def commit(w: db.World, x: dict, r: dict, job: dict) -> bool:
    """Alle Nachrichten auf einmal speichern, sichtbar nacheinander – nur, wenn seitdem nichts Neues kam."""
    from . import chats
    t, mood = clock.real(), {"haltung": r["haltung"]}
    with w.write() as c:
        if not _still(c, job["params"]):
            return False
        base = _write(c, x, r["msgs"], mood, job["id"], t)
        if r.get("reaktion"):
            emoji.put(c, x["last_id"], x["who"], r["reaktion"])
        if x["group"]:
            group.commit(c, x, r["msgs"])
            chats.changed(w.id, x["chat"])
            return True
        if not r["msgs"]:
            db.insert(c, "message", chat=x["chat"], sender=x["who"], kind="gelesen", turn=job["id"], extra=mood, w_at=base, at=t, visible=t)
        c.execute("UPDATE chat_member SET seen = ? WHERE chat = ? AND person = ?", (x["last_id"], x["chat"], x["who"]))
        c.execute("UPDATE chat SET turn = NULL WHERE id = ?", (x["chat"],))
        world.after_turn(c, x["chat"], x["who"], random.Random(f"{job['id']}:nachtrag"), own=False)
    chats.changed(w.id, x["chat"])
    return True


def _write(c, x: dict, msgs: list[str], mood: dict, turn: str, t: float) -> int:
    base, show = clock.now(c), t
    if x.get("group"):  # erst, wenn die Nachricht davor zu sehen ist
        show = max(t, (c.execute("SELECT MAX(visible) FROM message WHERE chat = ? AND visible < ?", (x["chat"], t + 60)).fetchone()[0] or 0) + pause_for(msgs[0] if msgs else ""))
    for i, m in enumerate(msgs):
        if i:
            show += pause_for(m)
        db.insert(c, "message", chat=x["chat"], sender=x["who"], text=m, turn=turn, extra=mood if not i else {}, w_at=int(base + show - t), at=t, visible=show)
    if msgs and x.get("lived"):
        world.told(c, x["who"], x["lived"], "\n".join(msgs))
    if msgs and x.get("thread"):  # Danach gefragt hat sie jetzt, nicht jeden Morgen wieder
        c.execute("UPDATE knowledge SET w_used = ? WHERE id = ?", (base, x["thread"]))
    return base


# ------------------------------------------------------------------ von sich aus
_AGAIN = {"key": "nachtrag", "text": "{me} hat auf deine letzte Nachricht noch nicht geantwortet, und dir fällt dazu noch eine Kleinigkeit ein: ein Nachsatz, eine Korrektur, ein Gedanke. "
                                     "Hast du nichts, was wirklich dazugehört, bleibt die Liste leer."}


def own(job: dict, cancelled):
    """Auftrag „impuls“: params welt, chat, person, impuls (und vorab=1: nur vorschreiben, solange der PC frei ist)."""
    from . import chats
    from .llm import Interrupted
    p, early = job["params"], bool(job["params"].get("vorab"))
    w, rng = db.world(p["welt"]), random.Random(f"impuls:{p['impuls']}")

    def look():
        """(Lage, Anlass) oder None, wenn es nicht mehr passt"""
        with w.read() as c:
            i = c.execute("SELECT * FROM impulse WHERE id = ? AND state = ?", (p["impuls"], "offen" if early else "eingereiht")).fetchone()
            if i is None or not early and world.hold(c, i, clock.now(c)) is not None:
                return None
            at = i["w_from"] + 60 if early else None
            fig, me = people.figure(c, p["person"]), people.me(c)
            why = _AGAIN if i["reason"] == "nachtrag" else world.reason(c, p["chat"], fig, me, people.relation(c, p["person"], me["id"]), at or clock.now(c), random.Random(rng.random()), i["reason"] == "sprung")
            if not why:
                return None
            x = (group if group.is_group(c, p["chat"]) else mind).look(c, p["chat"], p["person"], why, at)
            return x if early else photo.offer(w, c, x, why, rng), why
    state = rng.getstate()
    got = look()
    if got is None:
        return close(w, p["impuls"], "verfallen", early)
    srv = jobs.load(MODEL, cancelled)
    if clear_up(srv, w, got[0]):
        rng.setstate(state)
        if (got := look()) is None:
            return close(w, p["impuls"], "verfallen", early)
    x, why = got
    r = compose(srv, x, rng.randrange(2 ** 24), cancelled)
    if cancelled():
        raise Interrupted
    if not r["msgs"]:
        return close(w, p["impuls"], "verfallen", early)
    ready = {"msgs": r["msgs"], "haltung": r["haltung"], "rev": x["rev"], "why": why, "lived": x["lived"], "thread": x["thread"]}
    if early:
        with w.write() as c:
            c.execute("UPDATE impulse SET prepared = ? WHERE id = ? AND state = 'offen'", (json.dumps(ready, ensure_ascii=False), p["impuls"]))
        return
    if deliver(w, p["impuls"], ready, "eingereiht"):
        chats.changed(w.id, p["chat"])
        photo.after(srv, w, x, r["msgs"], cancelled)


def close(w: db.World, imp: int, state: str, early: bool = False):
    with w.write() as c:
        if early:
            c.execute("UPDATE impulse SET prepared = '' WHERE id = ? AND prepared IS NULL", (imp,))  # nicht noch einmal versuchen
        else:
            c.execute("UPDATE impulse SET state = ? WHERE id = ? AND state = 'eingereiht'", (state, imp))


def deliver(w: db.World, imp: int, ready: dict, state: str) -> bool:
    """Fertige Nachricht zustellen, wenn sich seit dem Schreiben nichts geändert hat."""
    with w.write() as c:
        i = c.execute("SELECT * FROM impulse WHERE id = ? AND state = ?", (imp, state)).fetchone()
        if i is None:
            return False
        rev = c.execute("SELECT rev FROM chat WHERE id = ?", (i["chat"],)).fetchone()[0]
        n = clock.now(c)
        if world.stale(c, i["chat"], i["person"], ready["why"], n):  # Davon war inzwischen schon die Rede: etwas anderes schreiben
            c.execute("UPDATE impulse SET prepared = NULL, state = ? WHERE id = ?", ("offen" if state == "offen" else "verfallen", imp))
            return False
        if rev != ready["rev"] or world.hold(c, i, n) is not None:
            c.execute("UPDATE impulse SET state = 'verfallen' WHERE id = ?", (imp,))
            return False
        crowd = group.is_group(c, i["chat"])
        x = {"chat": i["chat"], "who": i["person"], "lived": ready["lived"], "thread": ready["thread"], "group": crowd}
        _write(c, x, ready["msgs"], {"haltung": ready["haltung"], "anlass": ready["why"]["key"]}, f"impuls-{imp}", clock.real())
        if ready["why"].get("event"):
            c.execute("UPDATE perception SET told = 1 WHERE event = ? AND person = ?", (ready["why"]["event"], i["person"]))
        c.execute("UPDATE impulse SET state = 'erledigt', w_done = ?, reason = ?, prepared = NULL WHERE id = ?", (n, json.dumps({"key": ready["why"]["key"]}, ensure_ascii=False), imp))
        c.execute("UPDATE chat SET turn = NULL WHERE id = ? AND json_extract(turn, '$.state') = 'fehler'", (i["chat"],))  # Sie schreibt wieder: Die alte Fehlermeldung ist erledigt
        if crowd:  # Darauf reagieren die anderen, wenn der PC noch frei ist
            from . import chats
            chats._plan(c, i["chat"], clock.real(), rest=random.Random(f"{imp}:wer").choice((1, 2, 2)), leise=1)
        elif not i["series"] and i["reason"] not in ("sprung", "danach"):
            world.after_turn(c, i["chat"], i["person"], random.Random(f"{imp}:nachtrag"), own=True)
    return True

