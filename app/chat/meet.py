"""Verabredungen im Alltag. Ist eine fällig, gibt es drei Wege: Der Nutzer erzählt hinterher, wie es war, beide spielen das Treffen als
Szene, oder es ist ausgefallen. Das Programm denkt sich nie aus, was der Nutzer dort getan hat.

Eine Szene ist ein eigener Chat (archived = 2, taucht in keiner Liste auf), geschrieben vom Rollenspiel, aber mit dem Wissen der Figur
aus dem Alltag. Danach steht im Messenger nur ein Eintrag „Treffen“ und dazu ein Ereignis, an das sich jede Figur aus ihrer Sicht erinnert."""
from __future__ import annotations

import json
import random
import re
import sqlite3

from ..engine import ENGINE
from . import chats, clock, db, digest, group, guard, jobs, llm, mind, packages, people, scene, turn, world

EARLY = 30 * 60        # so lange vorher kann es schon losgehen
LATE = 3 * 86400       # so lange danach fragt die Seite noch, wie es war
TOGETHER = 2 * 3600    # näher beieinander ist es dieselbe Verabredung
MAX_TEXT = 1500
_HELLO = re.compile(r"^(?:(?:hallo|hey|hi|liebe[rs]?)\b[^.:!?]{0,30}[,:!.] *)?(?:(?:hier|das)\b[^.:!?]{0,60}\b(?:erinnerung|zusammenfassung)\b[^.:!?]{0,40}: *)?", re.I)  # „Hallo Mara, hier ist die Erinnerung:“
_tries: dict[tuple, dict] = {}


# ------------------------------------------------------------------ lesen
def of(c, chat: int) -> dict | None:
    """Ist dieser Chat die Szene eines Treffens? → {"chat": zugehöriger Messenger-Chat, "plan", "titel", "zeit", "ende"?}"""
    r = c.execute("SELECT json_extract(settings, '$.treffen') FROM chat WHERE id = ?", (chat,)).fetchone()
    return json.loads(r[0]) if r and r[0] else None


def due(c, chat: int, n: float) -> dict | None:
    """Die Verabredung, die gerade dran ist oder war und über die noch nichts feststeht."""
    there = people.members(c, chat)
    rs = [dict(r) for r in c.execute(f"SELECT id, person, title, short, place, w_start FROM plan WHERE chat = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start <= ? AND w_start > ? AND {db.live('plan')} ORDER BY w_start",
                                     (chat, n + EARLY, n - LATE)) if r["person"] in there]
    rs = [r for r in rs if r["w_start"] - rs[0]["w_start"] < TOGETHER]
    if not rs:
        return None
    return {"ids": [r["id"] for r in rs], "title": " ".join(dict.fromkeys(r["title"] for r in rs)), "short": " · ".join(dict.fromkeys(r["short"] or r["title"] for r in rs)), "place": next((r["place"] for r in rs if r["place"]), ""), "at": rs[0]["w_start"],
            "who": [i for i in there if i in {r["person"] for r in rs}]}


def running(c, chat: int) -> int | None:
    """Die Szene, in der sich dieser Chat gerade trifft."""
    r = c.execute("SELECT id FROM chat WHERE archived = 2 AND json_extract(settings, '$.treffen.chat') = ? AND json_extract(settings, '$.treffen.ende') IS NULL", (chat,)).fetchone()
    return r and r[0]


def state(c, wid: str, chat: int, n: float) -> dict:
    """Für die Seite: was fällig ist oder gerade läuft."""
    now, d = running(c, chat), due(c, chat, n)
    return {"due": {"title": d["short"], "when": clock.label(d["at"]), "early": d["at"] > n} if d and not now else None, "meeting": chats.key(wid, now) if now else None}


def upcoming(c, chat: int, n: float) -> dict | None:
    """Knopf „Zum Treffen“ beim Vorspulen."""
    r = c.execute(f"SELECT w_start FROM plan WHERE chat = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start > ? AND {db.live('plan')} ORDER BY w_start LIMIT 1", (chat, n + EARLY)).fetchone()
    return {"id": "treffen", "label": "Zum Treffen", "target": r[0], "text": clock.label(r[0])} if r and r[0] - clock.real() <= clock.MAX_LEAD else None


# ------------------------------------------------------------------ Szene vorbereiten
def _setting(c, d: dict, figs: list[dict], n: float) -> str:
    """Wann und wo, in der Welt des Alltags. Was jede Figur dazu weiß und denkt, steht bei ihr."""
    at = max(d["at"], n) if d["at"] > n - TOGETHER else d["at"]
    t = f"{clock.long_label(at)}. {d['title'].rstrip('.')}."
    if d["place"] and d["place"].lower() not in d["title"].lower():
        t += f" Ort: {d['place']}."
    return t + " " + world.weather_line(db.meta(c, "seed"), clock.local(at).date(), figs[0]["card"].get("wohnort", "der Stadt"))


def fresh(c, who: int, n: float):
    """Was ihr gerade erst passiert ist und sie noch niemandem erzählt hat → (event, text)"""
    return c.execute("SELECT event, text FROM perception WHERE person = ? AND source = 'selbst' AND told = 0 AND tell > 1 AND w_at > ? AND w_at <= ? AND event IN (SELECT id FROM event WHERE kind = 'alltag') ORDER BY tell DESC, w_at DESC LIMIT 1",
                     (who, n - 30 * 3600, n)).fetchone()


def card(c, fig: dict, me: dict, mt: dict, crowd: bool) -> str:
    """Die Figur mit allem, was sie über den Nutzer weiß. In einer Runde bleibt draußen, was er ihr einzeln erzählt hat."""
    n, home, name = clock.now(c), mt["chat"], people.short(fig["name"])
    k, rel = fig["card"], people.relation(c, fig["id"], me["id"])
    tok = mind.own_tokens(fig, me) | {"seit": clock.since(rel["w_since"] or n, n)}
    out = [f"So ist {name}. „Du“ ist hier {name}:\n" + people.sheet(k) + "\n" + (k.get("stufen") or people.asset("alltag")["stufen"])[rel["stage"]]]
    if k.get("anfang") and (met := mind._met(c, fig["id"])):
        out.append(f"So haben sich {name} und {{me}} kennengelernt. " + people.fill(k["anfang"]["text"], tok | {"Wann": "Am " + clock.date_label(met)}))
    facts = [f for f in mind.facts_about(c, fig["id"], me["id"]) if not crowd or f["via"] in (f"gruppe:{home}", "vorlage")]
    pick = [f for f in facts if f["slot"] in mind.CORE][-8:]
    pick += [f for f in facts if f not in pick][-8:]
    if pick:
        out.append(f"Das weiß {name} über {{me}}:\n" + "\n".join("- " + mind._dated(f) for f in pick))
    old = mind.meetings(c, fig["id"], home if crowd else None)
    out.append(f"So war es, als sie sich getroffen haben (du: {name}):\n" + "\n".join("- " + t for t in old) if old else f"{name} und {{me}} waren bisher noch nie verabredet, das hier ist das erste Mal.")
    if rel["conflict"]:
        out.append(f"Zwischen beiden ist Streit offen: {rel['conflict'].rstrip('.')}." + (" {me} hat sich dafür schon entschuldigt." if rel.get("sorry") else "") if not crowd else f"Zwischen {name} und {{me}} ist noch Streit offen. Worum es geht, sagt {name} nicht vor allen.")
    if f := mind.feeling(c, fig["id"], n):
        out.append(f"{name} ist gerade {f['text']}" + (f": {f['cause'].rstrip('.')}." if f["cause"] and not crowd else "."))
    if r := fresh(c, fig["id"], n):
        out.append(f"Das ist {name} gerade erst passiert, wenn es passt, erzählt {name} davon (du: {name}): {people.fill(r['text'], tok)}")
    who, there = mind.names(c, home), c.execute("SELECT joined FROM chat_member WHERE chat = ? AND person = ?", (home, fig["id"])).fetchone()  # nichts von vor ihrem Beitritt
    said = [f"{who.get(m['sender'], '–')}: {t}" for m in mind.rows(c, home, there[0] if there else 1 << 60)[-24:] if m["kind"] == "text" and (t := mind.shown(m, me["name"]) if m["sender"] == me["id"] else m["text"])][-8:]
    if said:
        out.append("Zuletzt am Handy geschrieben:\n" + "\n".join(said))
    return people.fill("\n\n".join(out), tok)


# ------------------------------------------------------------------ wie es weitergeht
def decide(k: str, how: str, text: str = "") -> str:
    """how: „szene“, „erzählt“ (mit Text) oder „ausfall“. Rückgabe: der Chat, in dem es weitergeht."""
    w, chat = chats.find(k)
    if how not in ("szene", "erzählt", "ausfall"):
        raise ValueError("Unbekannte Auswahl")
    if how == "erzählt":
        text = chats._clean(str(text or ""))
        if len(text) < 10:
            raise ValueError("Schreib kurz auf, was passiert ist.")
        if len(text) > MAX_TEXT:
            raise ValueError(f"Der Text ist zu lang (höchstens {MAX_TEXT} Zeichen).")
        if (v := guard.scan(text)).level == "nein":
            raise ValueError("Das geht hier nicht: Alle Figuren sind erwachsen, und dabei bleibt es." if v.kind == "minderjährig" else "Das geht hier nicht: keine sexuellen Inhalte.")
    with w.write() as c:
        if clock.paused(c):
            raise ValueError("Die Welt ist angehalten. Lass sie zuerst weiterlaufen.")
        n, d = clock.touch(c), None
        if not running(c, chat):
            d = due(c, chat, n)
        if d is None:
            raise ValueError("Gerade ist kein Treffen offen.")
        c.executemany("UPDATE plan SET status = ? WHERE id = ?", [({"szene": "fällig", "erzählt": "erledigt", "ausfall": "abgelehnt"}[how], i) for i in d["ids"]])
        mt = {"chat": chat, "plan": d["ids"], "titel": d["title"], "kurz": d["short"], "zeit": int(min(d["at"], n)), "wer": d["who"]}
        if how == "szene":
            me, now, figs = people.me(c), clock.real(), [people.figure(c, i) for i in d["who"]]
            new = db.insert(c, "chat", kind="einzel" if len(figs) == 1 else "gruppe", archived=2, created=int(now), settings={"szene": _setting(c, d, figs, n), "länge": "mittel", "rolle": "", "treffen": mt})
            for i, p in enumerate([me["id"], *d["who"]]):
                db.insert(c, "chat_member", chat=new, person=p, joined=i)
            chats._plan(c, new, now, rest=1)
        else:
            new = chat
            _note(c, mt, how, text or d["short"], n)
    chats.changed(w.id, chat)
    chats.changed(w.id, new)
    return chats.key(w.id, new)


_AT = re.compile(r"\b(?:beim|zum|zur|im|am|ins|bei \w+em|auf \w+em)\s+(?:(?:nächsten|gemeinsamen|ersten)\s+)?([a-zäöüß]+)", re.I)


def _settled(c, mt: dict, note: int, n: float):
    """„Tom zahlt beim Treffen am Samstag den Kuchen“: Ist das Treffen vorbei, ist auch das nicht mehr offen. Hängt am Eintrag „Treffen“."""
    me, day, figs = people.me(c), clock.local(mt["zeit"]), [people.figure(c, i) for i in mt["wer"]]
    what = digest._matter(f"{mt['titel']} {mt['kurz']}") - digest._matter(" ".join(p["name"] for p in [me, *figs])) | {"treffen", "verabredung", "date"}
    for i in mt["wer"]:
        for f in mind.open_threads(c, i, me["id"]):
            t = f["text"].lower()
            days, d = [x for x in clock.DAYS if re.search(rf"\b{x.lower()}", t)], world._dates(t, f["w_at"])
            if f["w_at"] <= mt["zeit"] and (not days or clock.DAYS[day.weekday()] in days) and (d is None or d == day.date()) and any(w.startswith(tuple(what)) for w in _AT.findall(t)):
                db.replace(c, "knowledge", f["id"], note, status="erledigt", w_until=int(n))


def _note(c, mt: dict, how: str, text: str, n: float, story: int | None = None):
    """Der Eintrag „Treffen“ im Messenger. An ihm hängt alles, was daraus wird: Wird er gelöscht, war es nie."""
    now = clock.real()
    note = db.insert(c, "message", chat=mt["chat"], kind="hinweis", text=text, extra={"treffen": {"art": how, "zeit": mt["zeit"], "titel": mt["titel"], "kurz": mt["kurz"], "wer": mt["wer"], "szene": story}}, w_at=int(n), at=now, visible=now, pushed=1)
    _settled(c, mt, note, n)
    c.execute("UPDATE chat SET rev = rev + 1 WHERE id = ?", (mt["chat"],))


def end(k: str) -> str:
    """Szene beenden. Rückgabe: der Messenger-Chat."""
    w, chat = chats.find(k)
    with w.write() as c:
        mt = of(c, chat)
        if mt is None or mt.get("ende"):
            raise ValueError("Dieses Treffen ist schon vorbei.")
        chats.quiet(c, chat)
        if not c.execute("SELECT 1 FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL AND kind = 'text'", (chat, people.me(c)["id"])).fetchone():
            raise ValueError("Du hast noch nichts gemacht. Spiel erst ein Stück, oder brich das Treffen ab.")
        n = clock.touch(c)
        c.execute("UPDATE chat SET settings = json_set(settings, '$.treffen.ende', ?), turn = NULL WHERE id = ?", (int(n), chat))
        c.executemany("UPDATE plan SET status = 'erledigt' WHERE id = ?", [(i,) for i in mt["plan"]])
        _note(c, mt, "szene", mt["kurz"], n, chat)
    chats.changed(w.id, chat)
    chats.changed(w.id, mt["chat"])
    return chats.key(w.id, mt["chat"])


def cancel(k: str) -> str:
    """Szene verwerfen: Das Treffen steht wieder aus."""
    w, chat = chats.find(k)
    with w.write() as c:
        mt = of(c, chat)
        if mt is None or mt.get("ende"):
            raise ValueError("Dieses Treffen ist schon vorbei.")
        t = chats._turn(c, chat)
        c.execute("UPDATE chat SET turn = NULL, rev = rev + 1, settings = json_set(settings, '$.treffen.ende', 1) WHERE id = ?", (chat,))
        c.executemany("UPDATE plan SET status = 'angenommen' WHERE id = ?", [(i,) for i in mt["plan"]])
    chats._stop_job(t)
    _drop(w, chat)
    chats.changed(w.id, mt["chat"])
    return chats.key(w.id, mt["chat"])


def _drop(w: db.World, *chat: int):
    try:
        w.drop_chat(*chat)
    except (RuntimeError, OSError, sqlite3.Error) as e:  # steht in der Welt vermerkt, der Taktgeber macht weiter
        print("[Chat] Szene löschen:", e)


def sweep(w: db.World):
    """Szenen, deren Eintrag im Messenger es nicht mehr gibt, verschwinden mit ihm."""
    with w.read() as c:
        old = [r[0] for r in c.execute("SELECT s.id FROM chat s WHERE s.archived = 2 AND (NOT EXISTS (SELECT 1 FROM chat h WHERE h.id = json_extract(s.settings, '$.treffen.chat')) OR "
                                       "json_extract(s.settings, '$.treffen.ende') IS NOT NULL AND NOT EXISTS (SELECT 1 FROM message m WHERE m.kind = 'hinweis' AND json_extract(m.extra, '$.treffen.szene') = s.id))")]
    if old:
        _drop(w, *old)


# ------------------------------------------------------------------ was davon bleibt
def look_after(w: db.World, now: float) -> float:
    """Einträge, zu denen noch keine Erinnerung geschrieben ist. Klappt es dreimal nicht, bleibt nur, dass es das Treffen gab."""
    with w.read() as c:
        r = c.execute("SELECT id, chat FROM message WHERE kind = 'hinweis' AND deleted IS NULL AND json_extract(extra, '$.treffen.art') IN ('szene', 'erzählt') AND json_type(extra, '$.wie') IS NULL ORDER BY id LIMIT 1").fetchone()
    if r is None or ENGINE.waiting("notiz"):  # Ein Auftrag dafür steht noch hinter einem Training an oder läuft gerade: Das ist kein Fehlversuch
        return 60
    t = _tries.setdefault((w.id, r["id"]), {"n": 0, "at": 0.0})
    if now < t["at"]:
        return min(60, t["at"] - now)
    if not packages.ready():
        return 60
    if not llm.LLM.alive():
        try:
            llm.plan(turn.MODEL, llm.vram_room(), llm.ram_free())
        except llm.NoRoom:
            return 30
    if t["n"] >= 3:
        _save(w, r["id"], {})
        return 1
    t |= {"n": t["n"] + 1, "at": now + 180}
    jobs.submit("treffen", welt=w.id, chat=r["chat"], notiz=r["id"])
    return 60


def _memory(srv, me: str, fig: dict, story: str, played: bool) -> str:
    name = people.short(fig["name"])
    q = (f"Fasse zusammen, was bei diesem Treffen passiert ist. Schreib an {name} gerichtet, als Erinnerung: „du“ ist {name}, {me} heißt {me}. Höchstens 90 Wörter, einfache Sätze in der Vergangenheit, in zeitlicher Reihenfolge. "
         f"Wichtig ist, was ihr gemacht habt, worüber ihr geredet habt, was {me} von sich erzählt hat, was komisch, peinlich oder schön war, Abmachungen und wie ihr auseinandergegangen seid. Namen und Zahlen genau wie im Text. Erfinde nichts. Fang ohne Anrede und ohne Einleitung gleich mit dem Ersten an, was passiert ist. Was nur für später geplant ist, steht da als Plan, nicht als geschehen.\n"
         + (f"In der Geschichte schreibt {me} selbst in der Ich-Form, und „du“ ist dort {me}." if played else f"{me} hat aufgeschrieben, wie es war. „Ich“ ist dort {me}."))
    t = _HELLO.sub("", digest._short(srv, q, story, 90)).strip()
    return t[:1].upper() + t[1:]


def run(job: dict, cancelled):
    """Auftrag „treffen“: params welt, chat, notiz. Aus Szene oder Erzählung wird die Erinnerung jeder Figur."""
    p = job["params"]
    w = db.world(p["welt"])
    with w.read() as c:
        m = c.execute("SELECT text, extra FROM message WHERE id = ? AND deleted IS NULL", (p["notiz"],)).fetchone()
        if m is None:
            return
        mt, me = json.loads(m["extra"])["treffen"], people.me(c)
        figs = [people.figure(c, i) for i in mt["wer"]]
    try:
        srv = jobs.load(turn.MODEL, cancelled)
    except llm.NoRoom:
        _tries[(w.id, p["notiz"])] = {"n": 0, "at": clock.real() + 60}
        job["status"], job["message"] = "abgebrochen", "Kein Platz"
        return
    if mt["art"] == "szene":
        digest.work(w, mt["szene"], lambda: srv)  # was er dort von sich erzählt hat, Gefühle, neue Verabredungen
        with w.read() as c:
            cut, old = scene.told(c, mt["szene"])
            names = mind.names(c, mt["szene"])
            story = "\n\n".join(old + [f"{names.get(x['sender'], '–')}: {x['text']}" for x in mind.rows(c, mt["szene"], cut) if x["kind"] == "text" and mind.usable(x["extra"])])
    else:
        story = m["text"] if guard.judge(srv, m["text"], always=True).level == "ok" else ""
    _save(w, p["notiz"], {f["id"]: _memory(srv, me["name"], f, story, mt["art"] == "szene") for f in figs} if story else {})


def _save(w: db.World, note: int, how: dict[int, str]):
    with w.write() as c:
        r = c.execute("SELECT chat, extra FROM message WHERE id = ? AND deleted IS NULL", (note,)).fetchone()
        if r is None or "wie" in (extra := json.loads(r["extra"])):
            return
        mt, n = extra["treffen"], clock.now(c)
        how = {i: how.get(i) or f"Ihr habt euch getroffen: {mt['titel']}" for i in mt["wer"]}
        c.execute("UPDATE message SET extra = ? WHERE id = ?", (json.dumps(extra | {"wie": how}, ensure_ascii=False), note))
        e = db.derived(c, "event", [note], kind="treffen", w_at=mt["zeit"], text=mt["titel"])
        for i, t in how.items():
            db.insert(c, "perception", event=e, person=i, source="selbst", text=t, told=1, w_at=mt["zeit"])
        ch = c.execute("SELECT contact, rev FROM chat WHERE id = ?", (r["chat"],)).fetchone()
        if ch["contact"] == "offen" and world.settings(c, r["chat"])["initiative"] != "aus":  # Kurz danach kommt meistens noch etwas
            s = n + random.Random(f"{note}:danach").randint(5 * 60, 25 * 60)
            db.insert(c, "impulse", person=random.Random(note).choice(mt["wer"]), chat=r["chat"], reason="danach", w_from=s, w_to=s + 2 * 3600, rev=ch["rev"])
    chats.changed(w.id, r["chat"])


jobs.HANDLERS["treffen"] = run
