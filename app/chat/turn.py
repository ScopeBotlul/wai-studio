"""Ein Zug im Alltags-Chat: fünf Entwürfe, feste Prüfungen, Auswahl durch einen Prüfer, notfalls eine zweite Runde.

Vor jedem Entwurf überlegt das Modell kurz, was gerade los ist, und wählt eine Haltung. Beides sieht niemand."""
from __future__ import annotations

import json
import random
import re

from . import check, clock, db, guard, jobs, mind, people

MODEL = "gemma26"
DRAFTS, TEMP = 5, 0.7
GOOD = 3  # bis zu dieser Note (1–6, plus Abzug je Fehler) reicht eine Runde
ERRORS = {"keiner": 0, "falsches Deutsch": 3, "kein Zusammenhang": 3, "Personen verwechselt": 3, "widerspricht Lage oder Verlauf": 3, "Pointe ergibt keinen Sinn": 3,
          "Ton passt nicht zur Lage": 3, "zu brav": 1.5}
_ONE = {"type": "object", "properties": {"mangel": {"type": "string", "maxLength": 80}, "fehler": {"type": "string", "enum": list(ERRORS)},
                                         "note": {"type": "integer", "minimum": 1, "maximum": 6}}, "required": ["mangel", "fehler", "note"], "additionalProperties": False}


def shape(rng: random.Random) -> tuple[int, int]:
    """Wie viele Nachrichten und Wörter höchstens. Der Zufall entscheidet, sonst ahmt das Modell in langen Chats seine
    eigenen Antworten nach und wird immer länger."""
    r = rng.random()
    return 1 if r < 0.55 else 2 if r < 0.92 else 3, 12 if r < 0.35 else 18 if r < 0.8 else 28


def _judge(srv, x: dict, drafts: list[list[str]], rng: random.Random) -> list[float]:
    """Note je Entwurf (klein ist gut). Die Reihenfolge ist gemischt, damit keine Stelle bevorzugt wird."""
    me, name, card = x["me"]["name"], x["fig"]["name"], x["fig"]["card"]
    tok = x["me"]["tok"] | x["fig"]["tok"]
    order = list(range(len(drafts)))
    rng.shuffle(order)
    hist = "\n".join(f"{me}: {t}" if w == "ich" else f"{name}: " + (" / ".join(t) or "(gelesen, keine Antwort)") if w == "sie" else t for w, t in x["turns"][-10:]) or "(noch nichts)"
    lst = "\n".join(f"{n + 1}) " + (" / ".join(drafts[i]) or "(liest und schweigt)") for n, i in enumerate(order))
    stage = people.fill((card.get("stufen") or people.asset("alltag")["stufen"])[x["stage"]], tok)
    hers, his = people.genitive(name), people.genitive(me)
    q = (f"Messenger-Chat zwischen {me} und {name}. {people.fill(card.get('prüfer') or card['kurz'], tok)}\n"
         f"Beziehung: {stage}\nLage („du“ ist {name}): {x['state']}{''.join(' ' + e for e in x['extra'])}\n\n{hist}\n\nEntwürfe für {hers} nächste Antwort (/ trennt Nachrichten):\n{lst}\n\n"
         "Prüfe jeden Entwurf streng wie ein deutscher Muttersprachler. Kleinschreibung und fehlende Punkte sind in Ordnung.\n"
         "mangel: das Schwächste an diesem Entwurf in höchstens 8 Wörtern, mit dem störenden Wort; nur wenn wirklich nichts stört: keiner.\n"
         f"fehler: falsches Deutsch (falscher Artikel, falsche Form, so sagt das niemand); kein Zusammenhang (geht nicht auf {his} letzte Nachricht ein, tut so, als wäre etwas "
         "Ungesagtes gesagt worden); Personen verwechselt; widerspricht Lage oder Verlauf (ein absichtlicher Bluff oder eine offensichtliche Übertreibung zählt nicht); "
         "Pointe ergibt keinen Sinn; Ton passt nicht zur Lage (Witz bei echtem Kummer, zu schnell versöhnt, Drama im Alltag); zu brav (nett und austauschbar, obwohl die Lage "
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


def compose(srv, x: dict, seed: int, cancelled=lambda: False) -> dict:
    """→ {"msgs": [...] oder None, "haltung", "gedanke", "drafts": [...]}. msgs = [] heißt: gelesen und geschwiegen."""
    from .llm import Interrupted
    a, card, me, name = people.asset("alltag"), x["fig"]["card"], x["me"]["name"], x["fig"]["name"]
    rng = random.Random(seed)
    last, recent = "\n".join(x["new"]), [" ".join(t) for w, t in x["turns"] if w == "sie"]
    context = " ".join([x["state"], *x["extra"], *x["knows"].values()]) + "\n" + "\n".join(t if isinstance(t, str) else " ".join(t) for _, t in x["turns"])
    haggle = bool(check.PRICE.search(context + "\n" + last))  # es wird um Geld gehandelt: Beträge sind erlaubt
    count, words = shape(rng)
    hint = (f" Diesmal {'eine Nachricht' if count == 1 else f'höchstens {count} Nachrichten'}, zusammen höchstens {words} Wörter. "
            "Nur bei Wut, Reue, großer Freude oder Trost darf es mehr sein.")
    prompt = srv.prompt(mind.messages(x["system"], x["turns"], mind.tail(x, hint)))
    again = " Wiederhole nichts aus dem Chat: anderer Gedanke, andere Wörter als in den letzten Nachrichten."

    def schema(most: int) -> dict:
        return {"type": "object", "properties": {"gedanke": {"type": "string", "maxLength": 170}, "haltung": {"type": "string", "enum": a["haltungen"]},
                "nachrichten": {"type": "array", "minItems": 0 if x["may_be_silent"] else 1, "maxItems": most, "items": {"type": "string", "maxLength": 420}}},
                "required": ["gedanke", "haltung", "nachrichten"], "additionalProperties": False}
    loose, samples = card.get("stimme", "locker") != "ordentlich", mind.samples(card)
    before = [len(t) for w, t in x["turns"] if w == "sie"][-2:]
    everything = (context + " " + last).lower()

    def problem(msgs: list[str]) -> str | None:
        why = check.hard(msgs, last=last, context=context, state=x["calm"], recent=recent, me=me, name=name, knows=x["knows"], said=x["said"],
                         job=card.get("berufswort", ""), samples=samples, haggle=haggle)
        return why or ("Grenze" if guard.scan("\n".join(msgs)).level == "nein" else None)
    got, scored, n = [], [], 0
    for rnd in range(3):
        if rnd == 2:  # zweimal nichts Brauchbares
            if scored:
                break
            prompt = srv.prompt(mind.messages(x["system"], x["turns"], mind.tail(x, hint + again)))
        fresh = []
        for i in range(DRAFTS):
            if cancelled():
                raise Interrupted
            n += 1
            try:
                d = json.loads(srv.complete(prompt, schema=schema(count if i < 3 else 3), n=420, temp=TEMP + 0.15 * rnd, seed=(seed * 100 + n) % 2 ** 31))
            except ValueError:
                d = {}
            raw, mood = d.get("nachrichten"), d.get("haltung")
            msgs = check.tidy(raw or [], loose)
            w = sum(len(m.split()) for m in msgs)
            why = ("ungültiges Format" if raw is None else "nur Punkte" if raw and not msgs else
                   "zu lang" if (mood not in a["stark"] and (len(msgs) > count + (count < 3 and w <= words) or w > words * 1.4)) or w > 60 else problem(msgs))
            g = {"msgs": msgs, "why": why, "gedanke": d.get("gedanke"), "haltung": mood}
            got.append(g)
            if not why and all(msgs != s["msgs"] for s in fresh + scored):
                fresh.append(g)
        if fresh:
            for g, s in zip(fresh, _judge(srv, x, [g["msgs"] for g in fresh], rng)):
                low = " ".join(g["msgs"]).lower()
                g["note"] = s + (1.5 if any(k in low and k not in everything for k in mind.leaks()) else 0)
                if g["haltung"] not in a["stark"]:  # Abwechslung: sonst ahmt sie ihre letzten Antworten nach (immer zwei Nachrichten …)
                    g["note"] += 0.8 * (len(g["msgs"]) > count) + 0.6 * (len(before) == 2 and before == [len(g["msgs"])] * 2)
            scored += fresh
        if scored and min(g["note"] for g in scored) <= GOOD:
            break
    if not scored:  # alles nur zu lang: lieber das Kürzeste nehmen und auf die ersten Nachrichten kürzen, als gar nichts
        for g in sorted((g for g in got if g["why"] == "zu lang"), key=lambda g: sum(len(m.split()) for m in g["msgs"][:2])):
            if not problem(g["msgs"][:2]):
                scored.append(g | {"msgs": g["msgs"][:2], "note": 4})
                break
    if not scored:
        soft = [g for g in got if g["why"] in check.STYLE and not check.broken("\n".join(g["msgs"])) and guard.scan("\n".join(g["msgs"])).level != "nein"]
        old = {" ".join(re.findall(r"\w+", r.lower())) for r in recent[-6:]}
        soft = [g for g in soft if " ".join(re.findall(r"\w+", " ".join(g["msgs"]).lower())) not in old]  # wörtlich dasselbe dann doch nicht
        scored = [g | {"note": 5 + (g["why"] in ("Schablone", "wiederholt sich selbst"))} for g in soft]
    chat = "\n".join(f"{me}: {t}" if w == "ich" else f"{name}: " + " / ".join(t) for w, t in x["turns"][-6:] if w != "zeit")
    for g in sorted(scored, key=lambda g: g["note"]):
        if not g["msgs"] or guard.judge(srv, "\n".join(g["msgs"]), chat).level == "ok":
            return {"msgs": g["msgs"], "haltung": g["haltung"], "gedanke": g["gedanke"], "note": g["note"], "drafts": got}
    return {"msgs": None, "drafts": got}


# ------------------------------------------------------------------ Auftrag
def clear_up(srv, w: db.World, x: dict) -> bool:
    """Mehrdeutige Nachrichten des Nutzers einordnen, bevor sie in den Prompt kommen. True: Es hat sich etwas geändert."""
    if not x["check_ids"]:
        return False
    with w.read() as c:
        ms = mind.rows(c, x["chat"], max(0, x["check_ids"][0] - 12))
    for i in x["check_ids"]:
        m = next((m for m in ms if m["id"] == i), None)
        if m is None:
            continue  # gerade gelöscht
        before = "\n".join((x["me"]["name"] if b["sender"] == x["me"]["id"] else x["fig"]["name"]) + ": " + b["text"] for b in ms if b["id"] < i and mind.usable(b["extra"]))
        v = guard.judge(srv, m["text"], before)
        with w.write() as c:
            r = c.execute("SELECT extra FROM message WHERE id = ?", (i,)).fetchone()
            if r:
                c.execute("UPDATE message SET extra = ? WHERE id = ?", (json.dumps(json.loads(r["extra"]) | {"schutz": "ok" if v.level == "ok" else v.kind}, ensure_ascii=False), i))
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
            return mind.look(c, p["chat"], p["person"]) if _still(c, p) else None
    x = look()
    if x is None:
        return
    srv = jobs.load(MODEL, cancelled)
    if clear_up(srv, w, x) and (x := look()) is None:
        return
    with w.read() as c:
        seed = random.Random(f"{db.meta(c, 'seed')}:{p['chat']}:{p['rev']}:{p.get('versuch', 0)}").randrange(2 ** 24)
        young = [m for m in mind.rows(c, p["chat"], x["last_mine"]) if m["sender"] == x["me"]["id"] and m["extra"].get("schutz") == "minderjährig"]
    if young and not x["new"]:
        return chats.turn_failed(w, p["chat"], p["rev"], "Darauf antwortet niemand: Im Chat sind alle Figuren erwachsen.", False, p["mark"])
    r = compose(srv, x, seed, cancelled)
    if cancelled():
        from .llm import Interrupted
        raise Interrupted
    if r["msgs"] is None:
        print("[Chat] Kein brauchbarer Entwurf:", ", ".join(sorted({g["why"] or "Prüfer" for g in r["drafts"]})))
        return chats.turn_failed(w, p["chat"], p["rev"], "Keine passende Antwort gefunden.", mark=p["mark"])
    commit(w, x, r, job)


def _still(c, p: dict) -> bool:
    """Gilt dieser Auftrag noch? Kam inzwischen etwas Neues oder wurde neu geplant, gibt es dafür schon einen eigenen."""
    r = c.execute("SELECT rev, turn FROM chat WHERE id = ?", (p["chat"],)).fetchone()
    return r["rev"] == p["rev"] and bool(r["turn"]) and json.loads(r["turn"]).get("mark") == p["mark"]


def commit(w: db.World, x: dict, r: dict, job: dict) -> bool:
    """Alle Nachrichten auf einmal speichern, sichtbar nacheinander – nur, wenn seitdem nichts Neues kam."""
    from . import chats
    t, mood = clock.real(), {"haltung": r["haltung"]}
    if r.get("gedanke") and guard.scan(r["gedanke"]).level == "ok":
        mood["gedanke"] = r["gedanke"]
    with w.write() as c:
        if not _still(c, job["params"]):
            return False
        base, show = clock.now(c), t
        for i, m in enumerate(r["msgs"]):
            if i:
                show += pause_for(m)
            db.insert(c, "message", chat=x["chat"], sender=x["who"], text=m, turn=job["id"], extra=mood if not i else {}, w_at=int(base + show - t), at=t, visible=show)
        if not r["msgs"]:
            db.insert(c, "message", chat=x["chat"], sender=x["who"], kind="gelesen", turn=job["id"], extra=mood, w_at=base, at=t, visible=t)
        c.execute("UPDATE chat_member SET seen = ? WHERE chat = ? AND person = ?", (x["last_id"], x["chat"], x["who"]))
        c.execute("UPDATE chat SET turn = NULL WHERE id = ?", (x["chat"],))
        if x.get("thread"):  # Danach gefragt hat sie jetzt, nicht jeden Morgen wieder
            c.execute("UPDATE knowledge SET w_used = ? WHERE id = ?", (base, x["thread"]))
    chats.changed(w.id, x["chat"])
    return True

