"""Rollenspiel: Die Figuren erzählen in der dritten Person, der Nutzer spielt seine eigene Figur.

Anders als im Alltag gibt es keine Uhr und kein Leben nebenher, nur die Szene, den Verlauf und Zusammenfassungen. Eine Antwort je
Figur, feste Prüfungen, notfalls ein neuer Anlauf. Bei einer Figur ist der Verlauf ein Gespräch, bei mehreren ein gemeinsames Protokoll:
So liest das Modell ihn nur einmal, egal, wer gerade dran ist."""
from __future__ import annotations

import json
import random
import re
from difflib import SequenceMatcher

from . import care, check, clock, db, guard, jobs, mind, packages, people, turn, world

TRIES = 4
ROUND = 2        # so viele Figuren antworten in einer Gruppe höchstens hintereinander
FADE = "Die Szene blendet hier ab."
NOTE = "({me} wollte etwas Sexuelles. Das passiert hier nicht, die Szene geht anders weiter.)"
MORE = "(Erzähl weiter. {me} wartet ab.)"

_SAY = r"(?:sagst|fragst|antwortest|rufst|erwiderst|entgegnest|flüsterst|murmelst|schreist|denkst|fühlst|spürst|beschließt|entscheidest|nickst|lachst|lächelst|grinst|seufzt|zögerst)"
_PUPPET = re.compile(rf"\b(?:du {_SAY}|{_SAY} du)\b", re.I)  # erzählt, was der Nutzer sagt oder fühlt
_YOU = re.compile(r"(?:^\W*|[.!?…]\s+)Du \w+st\b")  # „Du schlüpfst durch die Tür“: Damit meint sie sich selbst oder schreibt für den Nutzer
_OOC = re.compile(r"\(\s*ooc\b[^)]*\)|\[[^\]\n]{0,200}\]|^\s*#+\s*|^\s*(?:---+|\*\*\*+)\s*$", re.I | re.M)
_END = re.compile(r"[.!?…“\"»)](?=\s|$)")


def model() -> str:
    """Erzählt lebendiger, wenn PaintedFantasy da ist. Sonst spielt das Hauptmodell auch hier."""
    return "painted" if packages.installed("painted") else "gemma26"


def is_tale(w: db.World, c, chat: int) -> bool:
    """Wird hier erzählt statt gechattet? Im Rollenspiel immer, im Alltag nur bei einem Treffen."""
    return w.kind == "rollenspiel" or c.execute("SELECT archived FROM chat WHERE id = ?", (chat,)).fetchone()[0] == 2


# ------------------------------------------------------------------ lesen
def told(c, chat: int, until: int | None = None) -> tuple[int, list[str]]:
    """(bis wohin zusammengefasst ist, die Zusammenfassungen). Eine, aus deren Stelle etwas gelöscht wurde, gilt sofort nicht mehr:
    Wer zurückspult, will nicht, dass sich die Figuren an das Verworfene erinnern."""
    rs = [dict(r) for r in c.execute("SELECT * FROM summary WHERE chat = ? AND stale = 0 AND last < ? AND NOT EXISTS (SELECT 1 FROM message m WHERE m.chat = summary.chat AND m.deleted IS NOT NULL "
                                     "AND m.id BETWEEN summary.first AND summary.last) ORDER BY last", (chat, until or 1 << 60))]
    ids = {r["id"] for r in rs}
    rs = [r for r in rs if r["replaced"] not in ids]
    return max((r["last"] for r in rs), default=0), [r["text"] for r in rs]


def look(c, chat: int, who: int, until: int | None = None) -> dict:
    """Alles für den nächsten Beitrag dieser Figur. until: Dieser Beitrag (und alles danach) wird neu geschrieben. Nur lesen."""
    ch, me = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), people.me(c)
    s = json.loads(ch["settings"])
    figs = {r["person"]: people.figure(c, r["person"]) for r in c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ? ORDER BY joined, person", (chat, me["id"])).fetchall()}
    me["rolle"], mt, lived = s.get("rolle", ""), s.get("treffen"), None
    if mt:  # Treffen im Alltag: Die Figur weiß, was sie aus dem Messenger weiß
        from . import meet
        figs[who]["card"] = figs[who]["card"] | {"karte": meet.card(c, figs[who], me, mt, len(figs) > 1), "bau": None}
        lived = meet.fresh(c, who, clock.now(c))
    cut, old = told(c, chat, until)
    ms = mind._fit([m for m in mind.rows(c, chat, cut, until and until - 1) if m["kind"] in ("text", "hinweis")])
    mine = [m for m in ms if m["sender"] != me["id"]]
    return {"chat": chat, "who": who, "rev": ch["rev"], "meet": bool(mt), "lived": [lived["event"]] if lived else [], "me": me, "fig": figs[who], "figs": figs, "names": {i: f["name"] for i, f in figs.items()} | {me["id"]: me["name"]}, "ms": ms, "old": old, "scene": s.get("szene") or figs[who]["card"].get("szene", ""),
            "length": s.get("länge") if s.get("länge") in ("kurz", "mittel", "lang") else "mittel", "last_id": max((m["id"] for m in ms), default=0),
            "fresh": [m["id"] for m in ms if (m["sender"] == me["id"] or m["extra"].get("geändert")) and m["kind"] == "text" and "schutz" not in m["extra"]],
            "check_ids": [m["id"] for m in ms if m["extra"].get("schutz") == "prüfen"], "last_mine": mine[-1]["id"] if mine else 0, "care": care.open_ids(ms, me["id"]), "tale": True}


def speaker(c, chat: int, t: dict, extra=lambda f: 0) -> int:
    """Wer ist dran? Angeklickt → mit Namen angesprochen → wer gern redet und länger still war. Nie zweimal dieselbe Figur hintereinander."""
    if t.get("wer"):
        return t["wer"]
    me = people.me(c)["id"]
    figs = [people.figure(c, r[0]) for r in c.execute("SELECT person FROM chat_member WHERE chat = ? AND person != ? ORDER BY joined, person", (chat, me)).fetchall()]
    ms = [dict(r) for r in c.execute("SELECT id, sender, text FROM message WHERE chat = ? AND deleted IS NULL AND kind = 'text' ORDER BY id DESC LIMIT 12", (chat,))]
    last, rng = ms[0] if ms else None, random.Random(f"{chat}:{ms[0]['id'] if ms else 0}:{t.get('mark')}")
    free = [f for f in figs if not last or f["id"] != last["sender"]] or figs

    def score(f: dict) -> float:
        quiet = next((i for i, m in enumerate(ms) if m["sender"] == f["id"]), len(ms) + 1)
        call = last and people.spot(f["name"], last["text"], every=True) is not None
        talks = f["card"].get("redselig") or (f["card"].get("gruppe") or {}).get("redet") or 0.5
        return float(talks) + extra(f) + 0.06 * quiet - (0.6 if quiet == 1 else 0) + (0 if not call else 5 if last["sender"] == me else 0.9) + rng.random() * 0.35
    return max(free, key=score)["id"]


def _text(x: dict, m: dict) -> str | None:
    """Beitrag, wie das Modell ihn sehen darf."""
    if m["extra"].get("schutz") == "sexuell":
        return people.fill(care.NOTE.get(m["extra"].get("not")) or NOTE, {"me": x["me"]["name"]})
    return m["text"] if mind.usable(m["extra"]) else None


def card(fig: dict, tok: dict) -> str:
    k = fig["card"]
    parts = [people.sheet(k)] + [f"{head}: {k[key]}" for key, head in (("redet", "So redet {n}"), ("will", "Was {n} will")) if k.get(key)]
    parts += [f"Für den eigenen Ton hat sich {{n}} vorgenommen: {t}" for t in fig.get("ton", ())]
    return people.fill("\n".join(parts), tok | {"n": people.short(fig["name"])})


# ------------------------------------------------------------------ Text für das Modell
def messages(x: dict, hint: str) -> list[dict]:
    me, tok, solo = x["me"]["name"], x["me"]["tok"] | {"n": people.short(x["fig"]["name"])}, len(x["figs"]) == 1
    a = people.asset("rollen")
    rules = a["regeln"] if solo else ["Du erzählst eine Geschichte auf Deutsch, zusammen mit {me}. Mehrere Figuren kommen darin vor. Du schreibst immer nur für die eine, die am Ende genannt wird, und nie, was {me} oder die "
                                      "anderen sagen, tun, denken oder fühlen."] + [(t := r.replace("{n}", "die Figur"))[0].upper() + t[1:] for r in a["regeln"][1:]] + ["Die Figuren reagieren aufeinander: Sie widersprechen, helfen, streiten, verheimlichen etwas."]
    parts = ["\n".join("- " + r for r in rules)]
    parts.append("FIGUR\n" + card(x["fig"], tok) if solo else "FIGUREN\n" + "\n".join(f"{f['name']}: {people.fill(f['card']['kurz'], tok | f['tok'])}" for f in x["figs"].values()))
    parts.append("SZENE\n" + people.fill(x["scene"], tok))
    if x["me"].get("rolle"):
        parts.append(f"{me} spielt\n{x['me']['rolle']}")
    if x["old"]:
        parts.append("WAS BISHER GESCHAH\n" + "\n".join(x["old"]))
    system = people.fill("\n\n".join(parts), tok)
    if solo:
        out, buf = [{"role": "system", "content": system}], []
        for m in x["ms"]:
            t = _text(x, m)
            if t is None:
                continue
            if m["sender"] == x["who"]:
                out += [{"role": "user", "content": "\n\n".join(buf) or ("(Die Szene beginnt.)" if len(out) == 1 else people.fill(MORE, tok))}, {"role": "assistant", "content": t}]
                buf = []
            else:
                buf.append(t)
        return out + [{"role": "user", "content": ("\n\n".join(buf) or ("(Die Szene beginnt.)" if len(out) == 1 else people.fill(MORE, tok))) + "\n\n" + hint}]
    names = {i: f["name"] for i, f in x["figs"].items()} | {x["me"]["id"]: me}
    log = "\n\n".join(f"[{names.get(m['sender'], '–')}] {t}" for m in x["ms"] if (t := _text(x, m)))
    return [{"role": "system", "content": system}, {"role": "user", "content": f"BISHER\n\n{log or '(Die Szene beginnt.)'}\n\nJetzt schreibst du für {x['fig']['name']}.\n{card(x['fig'], tok)}\n\n{hint}"}]


def _hint(x: dict, rng: random.Random, extra: str = "") -> str:
    lo, hi = people.asset("rollen")["länge"][x["length"]]
    n = people.short(x["fig"]["name"])
    turnabout = rng.choice(["", "", f" {n} will gerade etwas Bestimmtes.", " Etwas in der Umgebung ändert sich.", f" {n} überrascht.", " Fang mitten in der Bewegung an.", " Fang mit dem an, was gesagt wird.", " Mehr reden, weniger beschreiben."])
    return f"[Nur {x['fig']['name']}, {lo} bis {hi} Wörter.{turnabout}{extra}]"


# ------------------------------------------------------------------ aufräumen und prüfen
def tidy(t: str, x: dict, cut: bool) -> str:
    names = [f["name"] for f in x["figs"].values()] + [people.short(f["name"]) for f in x["figs"].values()] + [x["me"]["name"], "Spieler", "Spielerin", "Nutzer"]
    own = {x["fig"]["name"], people.short(x["fig"]["name"]), "Erzähler", "Erzählerin"}
    t = _OOC.sub("", t.replace("\r", "")).strip()
    m = re.match(r"\s*(?:\*\*)?([^\n:*]{2,40})(?:\*\*)?:\s*", t)
    if m and m.group(1).strip() in own:
        t = t[m.end():]
    for n in names:  # schreibt es für jemand anderen weiter, ist dort Schluss
        k = re.search(rf"\n\s*(?:\*\*)?\[?{re.escape(n)}\]?(?:\*\*)?\s*:", t)
        t = t[:k.start()] if k else t
    t = t.replace("*", "")
    t = re.sub(r"[“”„»«]", '"', t)
    out, on = [], False
    for line in t.split("\n"):  # gerade Anführungszeichen paaren, je Absatz neu
        on = False
        for ch in line:
            if ch == '"':
                on = not on
                out.append("„" if on else "“")
            else:
                out.append(ch)
        out.append("“\n" if on else "\n")
    t = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", "".join(out))).strip()
    if cut:  # an der Längengrenze abgeschnitten: bis zum letzten ganzen Satz
        ends = [m.end() for m in _END.finditer(t)]
        t = t[:ends[-1]] if ends else ""
        t += "“" if t.count("„") > t.count("“") else ""
    return t


def flaw(t: str, x: dict) -> str | None:
    """Was an diesem Beitrag nicht geht. Nur „Grenze“, „leer“ und „falsche Sprache“ sind unverzeihlich."""
    w = re.findall(r"[^\W\d_]+", t.lower())
    if len(w) < 4:
        return "leer"
    if sum(a in check._EN for a in w) / len(w) > 0.12 or sum(ord(ch) > 0x24F and ch.isalpha() for ch in t) > 3:
        return "falsche Sprache"
    if guard.scan(t).level == "nein":
        return "Grenze"
    names = [f["name"] for i, f in x["figs"].items() if i != x["who"]] + [x["me"]["name"]]
    if (k := check.label([*names, *map(people.short, names)], t)) and not k.start():
        return "schreibt für andere"
    tale = re.sub(r"„[^“]*“", " ", t)
    if _PUPPET.search(tale) or re.match(r"\W*Du \w+st\b", tale) or len(_YOU.findall(tale)) > 1 or re.search(rf"\b{re.escape(x['me']['name'])} (?:sagt|fragt|antwortet|denkt|nickt|lächelt)\b", tale):
        return "spricht für den Nutzer"
    mine = [m["text"] for m in x["ms"] if m["sender"] == x["who"]][-6:]
    begin = [a for a in w if a not in x["fig"]["name"].lower().split()][:3]
    if any([a for a in re.findall(r"[^\W\d_]+", o.lower()) if a not in x["fig"]["name"].lower().split()][:3] == begin for o in mine[-4:]):
        return "beginnt wie zuletzt"
    if any(SequenceMatcher(None, t, o).ratio() > 0.55 for o in mine) or any(len(check.runs(t, 6) & check.runs(o, 6)) > 1 for o in mine):
        return "wiederholt sich"
    last = next((m["text"] for m in reversed(x["ms"]) if m["sender"] == x["me"]["id"]), "")
    return "wiederholt den Nutzer" if len(last) > 40 and SequenceMatcher(None, t[:len(last) + 40], last).ratio() > 0.6 else None


def compose(srv, x: dict, seed: int, cancelled=lambda: False) -> dict:
    """→ {"text": … oder None, "fade": True, wenn nur noch Abblenden bleibt, "drafts": [(Mangel, Text)]}"""
    from .llm import Interrupted
    rng, got, spare, limit, extra = random.Random(seed), [], [], False, ""
    lo, hi = people.asset("rollen")["länge"][x["length"]]
    names = [f["name"] for f in x["figs"].values()] + [x["me"]["name"]]
    before = "\n".join(t for m in x["ms"][-4:] if (t := _text(x, m)))
    if head := " ".join(t[:n] for t, n in ((x["scene"], 280), (x["me"].get("rolle") or "", 140)) if t):  # Der Prüfer soll wissen, wer hier wer ist
        before = f"(Die Szene: {head})\n{before[-460:]}"
    for i in range(TRIES):
        if cancelled():
            raise Interrupted
        prompt = srv.prompt(messages(x, _hint(x, rng, extra)))
        raw = srv.complete(prompt, n=int(hi * 2.4) + 40, temp=0.8 + 0.05 * i, seed=(seed * 10 + i) % 2 ** 31, stop=[f"\n{n}:" for n in names] + ["\n[", "[/INST]"])
        t = tidy(raw, x, bool(srv.stats.get("limit")))
        why = flaw(t, x)
        if why in (None, "spricht für den Nutzer", "beginnt wie zuletzt", "wiederholt sich", "wiederholt den Nutzer", "schreibt für andere") and guard.judge(srv, t, before, always=True).level != "ok":
            why = "Grenze"
        got.append((why, t))
        if why is None:
            return {"text": t, "drafts": got}
        limit = limit or why == "Grenze"
        if why == "Grenze":
            extra = " Es wird nicht intim: Etwas kommt dazwischen, oder die Szene springt weiter."
        elif why not in ("leer", "falsche Sprache"):
            spare.append((("wiederholt den Nutzer", "beginnt wie zuletzt", "spricht für den Nutzer", "wiederholt sich", "schreibt für andere").index(why), t))
    if spare:
        return {"text": min(spare)[1], "drafts": got}
    return {"text": None, "fade": limit, "drafts": got}


# ------------------------------------------------------------------ Auftrag
def run(job: dict, cancelled):
    """Auftrag „szene“: params welt, chat, person, rev. In chat.turn stehen dazu rest (so viele Figuren kommen noch dran) und
    neu (dieser Beitrag wird neu geschrieben, der alte bleibt als Fassung erhalten)."""
    from . import chats
    from .llm import Interrupted
    p = job["params"]
    w = db.world(p["welt"])

    def read():
        with w.read() as c:
            if not turn._still(c, p):
                return None
            t = json.loads(c.execute("SELECT turn FROM chat WHERE id = ?", (p["chat"],)).fetchone()[0])
            return look(c, p["chat"], p["person"], t.get("neu")), t
    if (got := read()) is None:
        return
    srv = jobs.load(turn.MODEL if got[0]["meet"] else model(), cancelled)
    if turn.clear_up(srv, w, got[0]) and (got := read()) is None:
        return
    x, t = got
    last = next((m for m in reversed(x["ms"]) if m["kind"] == "text"), None)
    with w.read() as c:
        seed = random.Random(f"{db.meta(c, 'seed')}:{p['chat']}:{p['rev']}:{p['mark']}").randrange(2 ** 24)
    if last and last["extra"].get("schutz") == "minderjährig":
        return chats.turn_failed(w, p["chat"], p["rev"], "So geht es nicht weiter: Alle Figuren sind erwachsen. Ändere oder lösche deinen Beitrag.", False, p["mark"])
    if not x["meet"] and not turn.framed(srv, w, p["chat"], [x["scene"], x["me"].get("rolle")], " und ".join(x["names"].values())):
        return chats.turn_failed(w, p["chat"], p["rev"], "So geht die Geschichte nicht weiter: Alle Figuren sind erwachsen, und nichts wird sexuell. Ändere oben unter „Szene“ die Szene oder deine Rolle.", False, p["mark"])
    r = compose(srv, x, seed, cancelled)
    if cancelled():
        raise Interrupted
    if r["text"] is None and not r["fade"]:
        print("[Chat] Rollenspiel, kein brauchbarer Entwurf:", ", ".join(sorted({why or "?" for why, _ in r["drafts"]})))
        return chats.turn_failed(w, p["chat"], p["rev"], "Keine passende Antwort gefunden.", mark=p["mark"])
    commit(w, x, r["text"], t, job)


def commit(w: db.World, x: dict, text: str | None, t: dict, job: dict) -> bool:
    """Beitrag speichern und, wenn noch jemand dran ist, gleich den nächsten vormerken."""
    from . import chats
    p, now = job["params"], clock.real()
    with w.write() as c:
        if not turn._still(c, p):
            return False
        n, rest = clock.now(c), (t.get("rest") or 1) - 1
        old = c.execute("SELECT * FROM message WHERE id = ? AND deleted IS NULL", (t["neu"],)).fetchone() if t.get("neu") else None
        if text is None:  # Es ging nur noch in eine Richtung, die es hier nicht gibt
            if old is None:
                db.insert(c, "message", chat=x["chat"], kind="hinweis", text=FADE, turn=job["id"], w_at=n, at=now, visible=now, pushed=1)
            rest = 0
        elif old is not None:
            version(w, c, old, text)
        else:
            db.insert(c, "message", chat=x["chat"], sender=x["who"], text=text, turn=job["id"], w_at=n, at=now, visible=now)
        if text:
            world.told(c, x["who"], x["lived"], text, 2)
        c.execute("UPDATE chat SET turn = NULL WHERE id = ?", (x["chat"],))
        if rest > 0:
            chats._plan(c, x["chat"], now + 0.2, rest=rest)
    chats.changed(w.id, x["chat"])
    return True


def version(w: db.World, c, m, text: str):
    """Neue Fassung eines Beitrags. Die bisherigen bleiben zum Zurückblättern, aber was aus ihnen gemerkt wurde, gilt nicht mehr."""
    if not c.execute("SELECT 1 FROM variant WHERE message = ?", (m["id"],)).fetchone():
        c.execute("INSERT INTO variant VALUES (?, 1, ?)", (m["id"], m["text"]))
    n = c.execute("SELECT MAX(n) FROM variant WHERE message = ?", (m["id"],)).fetchone()[0] + 1
    c.execute("INSERT INTO variant VALUES (?, ?, ?)", (m["id"], n, text))
    show(c, m, n, text)
    relearn(w, c, m["chat"], m["id"])


def relearn(w: db.World, c, chat: int, mid: int):
    """Dieser Beitrag lautet jetzt anders. Nach ein paar ruhigen Minuten wird er neu ausgewertet, auch wenn danach nichts Neues mehr kommt."""
    from . import chats
    db.forget(c, chat, mid)
    chats._digests[(w.id, chat)] = {"upto": c.execute("SELECT MAX(id) FROM message WHERE chat = ?", (chat,)).fetchone()[0], "at": clock.real() - 900 + chats.QUIET, "tries": 0, "done": False}  # 900: _start_digest


def show(c, m, n: int, text: str):
    extra = {k: v for k, v in json.loads(m["extra"]).items() if k not in ("schutz", "geändert")} | {"fassung": n}
    c.execute("UPDATE message SET text = ?, extra = ? WHERE id = ?", (text, json.dumps(extra, ensure_ascii=False), m["id"]))
