"""Das Leben der Figuren: Termine, kleine Ereignisse, Wetter und die Anlässe, aus denen sie sich von selbst melden.

Hier entscheiden nur Regeln, kein Sprachmodell: Jeder Tag steht vorher fest (Zufall aus dem Startwert der Welt), deshalb
passt morgen noch zusammen, was sie heute erzählt. Texte sprechen die Figur mit „du“ an und kommen aus assets/leben_*.json.

Ein „Anlass“ (Tabelle impulse) hat ein Zeitfenster. Ist es so weit und der PC frei, sucht reason() den besten Grund aus
(Geburtstag, Prüfung von gestern, etwas Offenes, ein Erlebnis …), und erst dann schreibt das Modell. Verpasste Fenster
verfallen; war der PC aus, gibt es danach höchstens eine Nachricht, datiert auf jetzt."""
from __future__ import annotations

import json
import math
import random
import re
from calendar import isleap
from datetime import date, timedelta

from . import check, clock, db, people

HOUR, DAY = 3600, 86400
AHEAD = 4                 # so viele Tage im Voraus stehen fest („was machst du am Wochenende?“)
BACK = 14                 # so weit wird nachgeholt, wenn der PC lange aus war
LEVELS = {"aus": 0.0, "selten": 2 / 7, "normal": 0.9, "oft": 2.4}  # eigene Nachrichten je Tag
CLOSE = {"fremd": 0.5, "bekannt": 0.8, "vertraut": 1.0, "eng": 1.15}
MORE = {"aus": 0.0, "selten": 0.03, "normal": 0.06, "oft": 0.10}  # Chance, dass ihr gleich noch etwas einfällt
SPACE = 3 * HOUR          # Mindestabstand zwischen zwei Anläufen
TALKING = 25 * 60         # so lange nach der letzten Nachricht gilt das Gespräch noch als laufend
SILENCE = {2: 3 * DAY, 3: 7 * DAY, 4: 21 * DAY}  # unbeantwortete Anläufe → so lange Ruhe; danach meldet sie sich nicht mehr
WINDOW = 2 * HOUR


# ------------------------------------------------------------------ Wetter (erfunden, aber beständig)
def weather(seed, d: date) -> dict:
    r = lambda k, o: random.Random(f"{seed}:wetter:{k}:{o}").random()  # noqa: E731
    o = d.toordinal()
    top = 14.5 - 9.5 * math.cos(2 * math.pi * (d.timetuple().tm_yday - 20) / 365)
    t = round(top + 7 * sum(r("t", o - i) - 0.5 for i in range(4)))
    wet = sum(r("r", o - i) for i in range(3)) / 3
    kind = ("schnee" if t <= 1 else "gewitter" if t >= 24 and r("g", o) < 0.6 else "regen") if wet > 0.6 else "hitze" if t >= 30 else "frost" if t <= 0 else "wolken" if wet > 0.42 else "sonne"
    return {"art": kind, "grad": t}


_SKY = {"schnee": "es schneit", "gewitter": "es ist schwül und gewittert zwischendurch", "regen": "es regnet immer wieder", "hitze": "es ist heiß und sonnig", "frost": "es friert", "wolken": "es ist bewölkt",
        "sonne": "die Sonne scheint"}


def weather_line(seed, d: date, place: str, when: str = "heute") -> str:
    w = weather(seed, d)
    return f"Wetter in {place} {when}: {_SKY[w['art']]}, bis {w['grad']} Grad."


# ------------------------------------------------------------------ Tagesplan
def life(fig: dict) -> dict | None:
    name = fig["card"].get("leben")
    return people.asset(name) if name else None


def _at(d: date, hour: float) -> int:
    m = round(hour * 60 / 5) * 5
    return clock.stamp(d + timedelta(m // 1440), m // 60 % 24, m % 60)


def _free(d: date) -> bool:
    return clock.free_day(clock.stamp(d, 12))


def _last(c, pid: int, key: str, before: int) -> int | None:
    return c.execute("SELECT MAX(w_start) FROM plan WHERE person = ? AND key = ? AND w_start < ?", (pid, key, before)).fetchone()[0]


def plan_day(c, fig: dict, d: date, seed) -> int:
    """Einen Tag festlegen: Termine, kleine Vorfälle, das nächste Kapitel einer längeren Geschichte. Rückgabe: Zahl der Einträge."""
    a = life(fig)
    if not a:
        return 0
    pid, rng, iso, free, sky = fig["id"], random.Random(f"{seed}:{fig['id']}:{d}"), d.isoformat(), _free(d), weather(seed, d)["art"]
    t0, t1 = clock.stamp(d), clock.stamp(d + timedelta(1))
    busy = [(r[0] - HOUR, r[1] + HOUR) for r in c.execute("SELECT w_start, w_end FROM plan WHERE person = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start < ? AND w_end > ?", (pid, t1, t0))]
    busy += [(r[0], r[1]) for r in c.execute("SELECT w_start, w_end FROM plan WHERE person = ? AND day = ? AND kind = 'alltag' AND w_end > w_start", (pid, iso))]
    n = 0

    def clash(s: int, e: int) -> bool:
        return any(s < b and e > a_ for a_, b in busy)

    def add(key: str, s: int, e: int, title: str = "", after: str = "", place: str = "", tell: int = 0):
        nonlocal n
        db.insert(c, "plan", person=pid, kind="alltag", title=title, place=place, w_start=s, w_end=e, day=clock.day(s), key=key, after=after, tell=tell)
        n += 1
    big = 0
    for x in a["termine"]:
        lo, hi = x.get("monatstage", (1, 31))
        if d.weekday() not in x["tage"] or not lo <= d.day <= hi or (free and d.weekday() < 5) or big >= 2:
            continue
        s = _at(d, rng.uniform(*x["uhr"]))
        e, old = s + int(x["dauer"] * HOUR), _last(c, pid, x["key"], t1)
        if (old and s - old < (x["abstand"] - 0.5) * DAY) or rng.random() > x["chance"] or clash(s, e):
            continue
        used = {r[0] for r in c.execute("SELECT after FROM plan WHERE person = ? AND key = ? AND after != '' AND w_start > ?", (pid, x["key"], t0 - 330 * DAY))}
        left = [t for t in x["danach"] if t not in used]  # sonst war es eben ein Tag wie jeder andere
        add(x["key"], s, e, x["text"], rng.choice(left) if left else "", x.get("ort", ""), 2 if left else 0)
        busy.append((s, e))
        big += 1
    # höchstens zwei Vorfälle am Tag, oft keiner
    # Wer sich die Zeit frei einteilt oder nachts arbeitet, erlebt nichts im Büro
    fits = [x for x in a["vorfälle"] if (d.month in x.get("monate", range(1, 13)) and d.day <= x.get("tagbis", 31) and ("wetter" not in x or x["wetter"] == sky)
                                        and not (x["wo"] == "büro" and _no_office(fig)) and not (free and (x["wo"] == "büro" or x.get("werktag"))) and not ((old := _last(c, pid, x["key"], t1)) and t0 - old < x.get("abstand", 330) * DAY))]
    places = set()
    for _ in range(rng.choices((0, 1, 2), (35, 48, 17))[0]):
        x = rng.choices(fits, [6 if "wetter" in x or "monate" in x else 2 for x in fits])[0] if fits else None
        if x is None or x["wo"] in places:
            continue
        lo, hi = x.get("uhr") or {"büro": (8.6, 16.4), "zuhause": (10.5, 21.5) if free else (17.6, 21.5), "unterwegs": (11.0, 17.5) if free else (16.6, 17.4), "morgens": (9.2, 10.0) if free else (6.7, 7.4),
                  "immer": (12.5, 18.0)}[x["wo"]]
        for _try in range(6):
            s = _at(d, rng.uniform(lo, hi))
            if not clash(s, s + 60):
                add(x["key"], s, s, after=x["text"], tell=x["erzählen"])
                places.add(x["wo"])
                fits.remove(x)
                break
    n += _story(c, fig, a, d, rng)
    return n


def _no_office(fig: dict) -> bool:
    return fig["card"].get("rhythmus") in ("frei", "nachts")


def _story(c, fig: dict, a: dict, d: date, rng: random.Random) -> int:
    """Ab und zu beginnt etwas, das sich über Tage zieht. Alle Teile stehen sofort fest, erzählt wird erst, was schon war."""
    pid, now = fig["id"], clock.stamp(d)
    last = c.execute("SELECT MAX(w_start) FROM plan WHERE person = ? AND key LIKE 'g:%'", (pid,)).fetchone()[0]
    if (last and now - last < 3 * DAY) or rng.random() > 0.22:
        return 0
    fits = [g for g in a["geschichten"] if d.month in g.get("monate", range(1, 13)) and not ((old := _last(c, pid, f"g:{g['key']}:0", now + DAY)) and now - old < 330 * DAY)
            and not (_no_office(fig) and any(re.search(r"\bArbeit\b", text) for *_, text in g["teile"]))]
    if not fits:
        return 0
    g, day, n = rng.choice(fits), d - timedelta(1), 0
    for i, (off, hour, text) in enumerate(g["teile"]):
        day = max(d + timedelta(off), day + timedelta(1))
        while hour < 17 and _free(day):  # im Büro oder beim Handwerker passiert am Wochenende nichts
            day += timedelta(1)
        s = _at(day, hour)
        db.insert(c, "plan", person=pid, kind="alltag", title="", w_start=s, w_end=s, day=day.isoformat(), key=f"g:{g['key']}:{i}", after=text, tell=2)
        n += 1
    return n


def _mirror(c, fig: dict, n: float):
    """Was zwei zusammen machen, steht bei beiden im Plan und danach bei beiden im Gedächtnis, jeweils aus eigener Sicht
    (key „mit:<Nummer des anderen Eintrags>“). Wer später dazukommt, erinnert sich auch an die letzten Wochen."""
    for x in life(fig)["termine"]:
        if "mit" not in x or (other := people.by_template(c, x["mit"])) is None:
            continue
        for r in c.execute("SELECT * FROM plan p WHERE person = ? AND key = ? AND status IN ('angenommen', 'erledigt') AND w_start > ? AND NOT EXISTS (SELECT 1 FROM plan q WHERE q.person = ? AND q.key = 'mit:' || p.id)",
                           (fig["id"], x["key"], n - 30 * DAY, other)).fetchall():
            after = x["auch"][x["danach"].index(r["after"])] if r["after"] in x["danach"] else ""
            db.insert(c, "plan", person=other, kind="alltag", title=x["mittext"], place=r["place"], w_start=r["w_start"], w_end=r["w_end"], day=r["day"], key=f"mit:{r['id']}", after=after, tell=r["tell"])


def _agree(c):
    """Fällt so ein Termin bei der einen aus, dann auch bei der anderen."""
    c.execute("UPDATE plan SET status = 'abgelehnt' WHERE key LIKE 'mit:%' AND status = 'angenommen' AND (SELECT status FROM plan o WHERE o.id = CAST(substr(plan.key, 5) AS INTEGER)) = 'abgelehnt'")
    c.execute("UPDATE plan SET status = 'abgelehnt' WHERE kind = 'alltag' AND status = 'angenommen' AND id IN (SELECT CAST(substr(key, 5) AS INTEGER) FROM plan WHERE key LIKE 'mit:%' AND status = 'abgelehnt')")


def _what(c, fig: dict, key: str) -> str | None:
    """„gehst du schwimmen“: wie man diesen Termin ankündigt"""
    if not key.startswith("mit:"):
        return next((x.get("was") for x in life(fig)["termine"] if x["key"] == key), None)
    o = c.execute("SELECT person, key FROM plan WHERE id = ?", (int(key[4:]),)).fetchone()
    a = life(people.figure(c, o["person"])) if o else None
    return next((x.get("mitwas") for x in a["termine"] if x["key"] == o["key"]), None) if a else None


def _happen(c, fig: dict, n: float):
    """Was inzwischen vorbei ist, wird zu einem Erlebnis, von dem sie erzählen kann."""
    for r in c.execute("SELECT * FROM plan WHERE person = ? AND kind = 'alltag' AND status = 'angenommen' AND w_end <= ? ORDER BY w_end", (fig["id"], n)).fetchall():
        c.execute("UPDATE plan SET status = 'erledigt' WHERE id = ?", (r["id"],))
        if r["after"]:
            e = db.insert(c, "event", w_at=r["w_end"], kind="alltag", text=r["after"], place=r["place"])
            db.insert(c, "perception", event=e, person=fig["id"], source="selbst", text=r["after"], tell=r["tell"], w_at=r["w_end"])


def _yield(c, fig: dict, n: float):
    """Ein Treffen mit dem Nutzer geht vor: Was sonst zur selben Zeit geplant war, fällt aus."""
    c.execute("UPDATE plan SET status = 'abgelehnt' WHERE person = ?1 AND kind = 'alltag' AND status = 'angenommen' AND w_end > w_start AND w_start > ?2 AND EXISTS "
              "(SELECT 1 FROM plan t WHERE t.person = ?1 AND t.kind = 'treffen' AND t.status = 'angenommen' AND t.w_start - 3600 < plan.w_end AND t.w_end + 3600 > plan.w_start)", (fig["id"], n))


def _gossip(c, figs: list[dict], n: float, seed):
    """Wer sich nahesteht, erzählt einander, was los war: Die andere weiß es dann aus zweiter Hand (source „erzählt“, via). Nur aus
    ihrem eigenen Leben, nie etwas, das der Nutzer jemandem anvertraut hat. Höchstens drei Geschichten am Tag."""
    for a in figs:
        near = c.execute("SELECT p.id, p.name FROM relation JOIN person p ON p.id = b WHERE a = ? AND stage IN ('vertraut', 'eng') AND p.kind = 'figur' AND p.archived = 0", (a["id"],)).fetchall()
        for b, name in near:
            for r in c.execute("SELECT x.event, x.text, x.w_at FROM perception x JOIN event e ON e.id = x.event WHERE x.person = ? AND x.source = 'selbst' AND x.tell > 1 AND e.kind = 'alltag' AND x.w_at > ? AND x.w_at < ? "
                               "AND NOT EXISTS (SELECT 1 FROM perception y WHERE y.event = x.event AND y.person = ?)", (a["id"], n - BACK * DAY, n - 3 * HOUR, b)).fetchall():
                if re.search(rf"\b{re.escape(people.short(name))}s?\b", r["text"]):
                    continue  # das hat sie selbst miterlebt
                rng = random.Random(f"{seed}:{r['event']}:{b}")
                at = r["w_at"] + rng.randint(3 * HOUR, 30 * HOUR)
                if rng.random() < 0.4 and at <= n and c.execute("SELECT COUNT(*) FROM perception WHERE source = 'erzählt' AND w_at > ? AND w_at < ?", (at - DAY, at + DAY)).fetchone()[0] < 3:
                    db.insert(c, "perception", event=r["event"], person=b, source="erzählt", via=a["id"], text=r["text"], w_at=at)


def _heard_of(c, fig: dict, n: float, days: float) -> list[dict]:
    """Was ihr andere erzählt haben und sie noch nicht weitererzählt hat, das Neueste zuerst."""
    rs = c.execute("SELECT x.event, x.text, x.w_at, x.via FROM perception x JOIN person p ON p.id = x.via WHERE x.person = ? AND x.source = 'erzählt' AND x.told = 0 AND p.archived = 0 AND x.w_at > ? AND x.w_at <= ? ORDER BY x.w_at DESC LIMIT 20",
                   (fig["id"], n - days * DAY, n)).fetchall()
    out = []
    for r in rs:
        v = people.figure(c, r["via"])
        name = people.short(v["name"])
        out.append({"event": r["event"], "name": name, "raw": r["text"], "text": f"Das hat {name} dir {clock.ago(r['w_at'], n)} erzählt („du“ ist darin {name}): {people.fill(r['text'], v['tok'])}"})
    return out


def advance(c, n: float) -> dict:
    """Die Welt bis jetzt weiterrechnen. Rückgabe: Merkzettel der Welt (meta „welt“)."""
    st, seed, today = db.meta(c, "welt") or {}, db.meta(c, "seed"), clock.local(n).date()
    until = today + timedelta(AHEAD)
    done, figs = st.setdefault("bis", {}), []
    for r in c.execute("SELECT id FROM person WHERE kind = 'figur' AND archived = 0 ORDER BY id").fetchall():
        fig = people.figure(c, r["id"])
        people.cool(c, r["id"], n)
        if not life(fig):
            continue
        figs.append(fig)
        d = date.fromisoformat(done[str(fig["id"])]) + timedelta(1) if str(fig["id"]) in done else today
        d = max(d, today - timedelta(BACK))
        while d <= until:
            plan_day(c, fig, d, seed)
            done[str(fig["id"])] = d.isoformat()
            d += timedelta(1)
        _mirror(c, fig, n)
    for fig in figs:
        _yield(c, fig, n)
    _agree(c)
    for fig in figs:
        _happen(c, fig, n)
    _gossip(c, figs, n, seed)
    db.set_meta(c, "welt", st)
    return st


# ------------------------------------------------------------------ was sie gerade tut, was war, was kommt
def together(c, pid: int) -> str | None:
    """Spielt der Nutzer gerade ein Treffen mit ihr? Dann der Satz, worum es geht."""
    r = c.execute(f"SELECT title FROM plan WHERE person = ? AND kind = 'treffen' AND status = 'fällig' AND {db.live('plan')}", (pid,)).fetchone()
    return r and r[0]


def doing(c, fig: dict, me: dict, n: float, crowd: int | None = None) -> str:
    """crowd: für diese Gruppe. Von Verabredungen aus einem anderen Chat weiß dort niemand."""
    if crowd and c.execute(f"SELECT 1 FROM plan WHERE person = ? AND kind = 'treffen' AND chat != ? AND (status = 'fällig' OR status = 'angenommen' AND w_start <= ? AND w_end > ?) AND {db.live('plan')}", (fig["id"], crowd, n, n)).fetchone():
        return "Du bist gerade unterwegs."
    if t := together(c, fig["id"]):
        return f"Genau jetzt seid ihr zusammen unterwegs und schreibt euch nebenbei: {t}"
    m = c.execute(f"SELECT title FROM plan WHERE person = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start <= ? AND w_end > ? AND {db.live('plan')}", (fig["id"], n, n)).fetchone()
    if m:
        return f"Genau jetzt wärt ihr verabredet: {m['title']}"
    r = c.execute("SELECT title FROM plan WHERE person = ? AND kind = 'alltag' AND status = 'angenommen' AND title != '' AND w_start <= ? AND w_end > ? ORDER BY w_start DESC LIMIT 1", (fig["id"], n, n)).fetchone()
    return r["title"] if r else people.doing(fig["card"], f"{fig['id']}", n)


def away(c, fig: dict, n: float) -> bool:
    """Hat sie das Handy gerade wirklich nicht in der Hand (Schwimmbad, Zahnarzt)?"""
    keys = [x["key"] for x in (life(fig) or {"termine": []})["termine"] if x.get("weg")]
    return bool(keys) and c.execute(f"SELECT 1 FROM plan WHERE person = ? AND status = 'angenommen' AND key IN ({','.join('?' * len(keys))}) AND w_start <= ? AND w_end > ?",
                                    (fig["id"], *keys, n, n)).fetchone() is not None


_SKYQ = re.compile(r"\b(?:wetter|regn\w*|regen|schnei\w*|schnee|sonne|sonnig|warm|kalt|heiß|gewitter\w*|frier\w*|(?:\d+|wie ?viel|minus) ?grad)\b", re.I)
_NEWS = re.compile(r"\bwie (?:war|wars|war's|läuft|läufts|lief|liefs)\b|\bwas (?:hast|haste|machst|machste|treibst|geht|gibts|gibt's|war|ist)\b.*\b(?:heute|gestern|so|los|neues|passiert|gemacht|du)\b|\bbei dir\b|"
                   r"\bund (?:du|dir|selbst|sonst)\b|\berzähl\w*|\bneues\b|\bfeierabend\b|\bwie geht'?s\b|\bwie geht es dir\b|\bdein tag\b", re.I)
_SOON = re.compile(r"\b(?:morgen|übermorgen|wochenende|heute (?:noch|abend)|nachher|später|(?:mon|diens|donners|frei|sams|sonn)tag|mittwoch|hast du .{0,20}(?:vor|zeit))\b", re.I)


def _asked_days(query: str, today: date) -> tuple[str, list[date]]:
    """Nach welchem Tag wird gefragt? Ohne genauen Tag: die nächsten vier."""
    q = re.sub(r"\b(?:guten|heute|gestern) morgen\b", "", query.lower())
    for word, i in (("übermorgen", 2), ("morgen", 1), ("heute", 0)):
        if re.search(rf"\b{word}\b", q):
            return word, [today + timedelta(i)]
    if "wochenende" in q:
        sat = today + timedelta((5 - today.weekday()) % 7 if today.weekday() != 6 else 0)
        return "das Wochenende", [sat, sat + timedelta(1)] if sat.weekday() == 5 else [sat]
    for i, name in enumerate(clock.DAYS):
        if name.lower() in q:
            return name, [today + timedelta((i - today.weekday()) % 7)]
    return "die nächsten Tage", [today + timedelta(i) for i in range(4)]


_nouns = check.nouns


def lines(c, fig: dict, query: str, n: float) -> tuple[list[str], list[int]]:
    """Was aus ihrem Leben zu dieser Nachricht passt: (Sätze, Nummern der Erlebnisse, die sie damit erzählen könnte)."""
    a = life(fig)
    if not a or not query:
        return [], []
    out, ids, today, tok = [], [], clock.local(n).date(), fig["tok"]
    if _SKYQ.search(query):
        tomorrow = re.search(r"\bmorgen\b", query, re.I) and not re.search(r"\b(?:guten morgen|heute morgen)\b", query, re.I)
        out.append(weather_line(db.meta(c, "seed"), today + timedelta(1 if tomorrow else 0), fig["card"].get("wohnort", "deiner Stadt"), "morgen" if tomorrow else "heute"))
    soon = _SOON.search(re.sub(r"\b(?:guten|heute|gestern) morgen\b|\bschönen? \w+", "", query, flags=re.I)) and (check.is_question(query) or re.search(r"\bhast du\b|\bzeit\b", query, re.I))
    if soon:
        name, days = _asked_days(query, today)
        rs = [(clock.local(r["w_start"]), what) for r in c.execute("SELECT key, w_start FROM plan WHERE person = ? AND kind = 'alltag' AND status = 'angenommen' AND w_start > ? AND w_end > w_start ORDER BY w_start",
                                                                   (fig["id"], n)).fetchall() if (what := _what(c, fig, r["key"]))]
        rs = [(t, w) for t, w in rs if t.date() in days][:3]
        out.append("Bei dir steht an: " + "; ".join(f"{'heute' if t.date() == today else 'am ' + clock.DAYS[t.weekday()]} um {t:%H:%M} {w}" for t, w in rs) + "." if rs else f"Für {name} hast du noch nichts Festes vor.")
    tp = {t for t in check.topics(query) if len(t) > 4}
    if tp:
        for r in c.execute("SELECT event, text, w_at FROM perception WHERE person = ? AND source = 'selbst' AND w_at > ? AND w_at <= ? AND event IN (SELECT id FROM event WHERE kind = 'alltag') ORDER BY w_at DESC LIMIT 60",
                           (fig["id"], n - 60 * DAY, n)):
            if tp & _nouns(r["text"]):
                out.append(f"Von {clock.ago(r['w_at'], n)}, falls es darum geht: {people.fill(r['text'], tok)}".replace("Von vor", "Vor", 1))
                ids.append(r["event"])
                break
    if not ids:
        for h in _heard_of(c, fig, n, 14):
            if tp & _nouns(h["raw"]) or check.is_question(query) and re.search(rf"\b{re.escape(h['name'])}s?\b", query, re.I):
                out.append("Falls es passt: " + h["text"])
                ids.append(h["event"])
                break
    if not out and _NEWS.search(query):
        for r in c.execute("SELECT event, text, w_at FROM perception WHERE person = ? AND source = 'selbst' AND told = 0 AND w_at > ? AND w_at <= ? AND event IN (SELECT id FROM event WHERE kind = 'alltag') "
                           "ORDER BY tell DESC, w_at DESC LIMIT 1", (fig["id"], n - 30 * HOUR, n)):
            out.append(f"{'Heute' if clock.local(r['w_at']).date() == today else 'Gestern'} passiert, falls es passt: {people.fill(r['text'], tok)}")
            ids.append(r["event"])
    return out, ids


def told(c, who: int, ids: list[int], text: str, need: int = 1):
    """Hat sie das Erlebnis in ihrer Antwort wirklich erwähnt? need: so viele gemeinsame Wörter (lange Texte streifen vieles)."""
    tp = check.topics(text)
    for i in ids:
        r = c.execute("SELECT text FROM perception WHERE event = ? AND person = ?", (i, who)).fetchone()
        if r and len(tp & (own := check.topics(r["text"]))) >= max(1, min(need, len(own))):
            c.execute("UPDATE perception SET told = 1 WHERE event = ? AND person = ?", (i, who))


# ------------------------------------------------------------------ Anlässe
def settings(c, chat: int) -> dict:
    s = json.loads(c.execute("SELECT settings FROM chat WHERE id = ?", (chat,)).fetchone()[0])
    return {"initiative": s.get("initiative") if s.get("initiative") in LEVELS else "normal"}


def partner(c, chat: int, seed=0) -> int:
    """Wer sich hier von selbst melden könnte. In einer Gruppe ist es jeden Tag jemand anderes, meistens, wer gern redet."""
    ids = people.members(c, chat)
    if len(ids) < 2:
        return ids[0]
    talks = [(people.figure(c, i)["card"].get("gruppe") or {}).get("redet", 0.5) for i in ids]
    return random.Random(f"{db.meta(c, 'seed')}:{chat}:{seed}:wer").choices(ids, talks)[0]


def _crowd(c, chat: int) -> bool:
    return c.execute("SELECT kind FROM chat WHERE id = ?", (chat,)).fetchone()["kind"] == "gruppe"


def _slots(fig: dict, d: date) -> list:
    k = fig["card"].get("kontakt") or (life(fig) or {}).get("kontakt") or {"werktag": [[17.5, 22.5]], "frei": [[10.0, 22.5]]}
    return k["frei" if _free(d) else "werktag"]


def _blocked(c, pid: int, fig: dict, s: float, e: float) -> bool:
    keys = [x["key"] for x in (life(fig) or {"termine": []})["termine"] if x.get("weg")]
    return bool(keys) and c.execute(f"SELECT 1 FROM plan WHERE person = ? AND status = 'angenommen' AND key IN ({','.join('?' * len(keys))}) AND w_start < ? AND w_end > ?", (pid, *keys, e, s)).fetchone() is not None


def next_slot(c, fig: dict, n: float) -> int | None:
    """Der nächste Zeitpunkt, zu dem sie von sich aus schreiben würde (nicht nachts, nicht aus dem Büro)."""
    for i in range(3):
        d = clock.local(n).date() + timedelta(i)
        for lo, hi in _slots(fig, d):
            t = max(int(n), _at(d, lo))
            while t < _at(d, hi) - 600:
                if not _blocked(c, fig["id"], fig, t, t + 600):
                    return t
                t += 1200
    return None


def _known(c, pid: int, me: int, n: float) -> list[dict]:
    return [dict(r) for r in c.execute(f"SELECT id, kind, slot, text, status, via, w_at, w_used FROM knowledge WHERE owner = ? AND about = ? AND status NOT IN ('korrigiert', 'erledigt') AND (w_until IS NULL OR w_until > ?) "
                                       f"AND {db.live('knowledge')} ORDER BY id", (pid, me, n))]


def _special(c, chat: int, pid: int, me: int, n: float) -> tuple[bool, bool]:
    """(Geburtstag heute, bei ihm steht heute etwas an oder war gestern) – solche Tage vergisst sie nicht."""
    today, birthday, event, crowd = clock.local(n).date(), False, False, _crowd(c, chat)
    for f in _known(c, pid, me, n):
        if crowd and f["slot"] != "geburtstag" and f["via"] != f"gruppe:{chat}":
            continue  # davon weiß nur sie
        if f["slot"] == "geburtstag":
            birthday = birthday or _born(f["text"], today, n)
        elif d := _due(f):
            event = event or 0 <= (today - d).days <= 1 and not _done(c, chat, f"{'vor' if d == today else 'nach'}:{f['id']}", 30, n)
    return birthday, event


def birthday(c, chat: int, pid: int, me: int, n: float) -> bool:
    return _special(c, chat, pid, me, n)[0]


def _due(f: dict) -> date | None:
    """Der Tag, an dem bei ihm etwas ansteht oder anstand. Nicht: „hat sich am 12. Januar das Handgelenk gebrochen“"""
    if f["kind"] != "faden" and f["slot"] not in ("vorhaben", "gesundheit") or not (d := _dates(f["text"], f["w_at"])):
        return None
    said = clock.local(f["w_at"]).date()
    return d if d > said or d == said and f["slot"] != "gesundheit" else None


_OVER = re.compile(r"\b(?:bestanden|durchgefallen|geschafft|verhauen|verkackt|überstanden|hinter mir|durch damit|vorbei)\b|"
                   r"\b(?:war|wars|lief|liefs|gelaufen)\b[^.?!\n]{0,25}\b(?:gut|super|ok|okay|scheiße|schlecht|mies|katastrophe|leicht|easy|schwer|schlimm|furchtbar|perfekt|top|halb so wild)\b", re.I)


def _heard(c, chat: int, me: int, know: list[dict], f: dict, d: date, n: float) -> bool:
    """Weiß sie schon, wie es war: Er hat es von selbst erzählt, oder sie hat nach derselben Sache schon gefragt?"""
    if any(_OVER.search(r[0]) for r in c.execute("SELECT text FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL AND kind = 'text' AND w_at >= ?", (chat, me, clock.stamp(d)))):
        return True
    plain = check.topics(" ".join((*clock.DAYS, *clock.MONTHS, c.execute("SELECT name FROM person WHERE id = ?", (me,)).fetchone()[0])))
    about = check.topics(f["text"]) - plain  # „Matheprüfung“ und „Prüfung in Mathe“ sind dasselbe
    same = [g for g in know if g is f or _due(g) == d and any(a in b or b in a for a in about for b in check.topics(g["text"]) - plain)]
    return any(_done(c, chat, f"nach:{g['id']}", 30, n) for g in same)


def plan_contacts(c, chat: int, fig: dict, stage: str, n: float, seed) -> list[int]:
    """Für heute auslosen, wann sie sich von selbst melden könnte."""
    d = clock.local(n).date()
    rng = random.Random(f"{seed}:kontakt:{chat}:{d}")
    drive = c.execute("SELECT value FROM trait WHERE person = ? AND key = 'initiative'", (fig["id"],)).fetchone()
    x = LEVELS[settings(c, chat)["initiative"]] * CLOSE[stage] * (0.7 + (drive[0] if drive else 50) / 150)
    k, out = int(x) + (rng.random() < x % 1), []
    if any(_special(c, chat, fig["id"], people.me(c)["id"], n)):
        k = max(1, k)
    slots = [(a, b) for a, b in _slots(fig, d)]
    for _ in range(k * 8):
        if len(out) >= k:
            break
        lo, hi = rng.choices(slots, [b - a for a, b in slots])[0]
        s = _at(d, rng.uniform(lo, hi))
        if s < n + 600 or any(abs(s - o) < SPACE for o in out) or _blocked(c, fig["id"], fig, s, s + 900):
            continue
        out.append(s)
        db.insert(c, "impulse", person=fig["id"], chat=chat, reason="frei", w_from=s, w_to=min(s + WINDOW, _at(d, hi) + 900))
    return out


def _met(c, chat: int, who: int) -> tuple[int, int]:
    """(Nummer, Zeit) des letzten Eintrags „Treffen“ mit ihr, egal aus welchem Chat: Auch das war ein Lebenszeichen von ihm."""
    r = c.execute("SELECT MAX(id), MAX(w_at) FROM message m WHERE kind = 'hinweis' AND deleted IS NULL AND json_extract(extra, '$.treffen.art') IN ('szene', 'erzählt') "
                  "AND (chat = ? OR EXISTS (SELECT 1 FROM json_each(m.extra, '$.treffen.wer') WHERE value = ?))", (chat, who)).fetchone()
    return r[0] or 0, r[1] or 0


def unanswered(c, chat: int, who: int, me: int) -> tuple[int, int]:
    """(Wie oft sie sich seit seiner letzten Nachricht oder dem letzten Treffen von selbst gemeldet hat, wann zuletzt)
    Gezählt wird nach der Reihenfolge der Nachrichten: Eine einmal falsch gehende Uhr zählt so nicht."""
    r = c.execute("SELECT COUNT(DISTINCT i.id), MAX(i.w_done) FROM impulse i JOIN message m ON m.turn = 'impuls-' || i.id WHERE i.chat = ? AND i.state = 'erledigt' AND i.series = 0 AND m.id > "
                  "MAX(?, (SELECT COALESCE(MAX(id), 0) FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL))", (chat, _met(c, chat, who)[0], chat, me)).fetchone()
    return r[0], r[1] or 0


_DATE = re.compile(r"\b(\d{1,2})\. ?(?:(" + "|".join(clock.MONTHS) + r")|(1[0-2]|0?[1-9])\.)(?: ?(\d{4}))?", re.I)


def _dates(text: str, n: float) -> date | None:
    m = _DATE.search(text)
    if not m:
        return None
    today, month = clock.local(n).date(), [x.lower() for x in clock.MONTHS].index(m[2].lower()) + 1 if m[2] else int(m[3])
    try:
        d = date(int(m[4]) if m[4] else today.year, month, int(m[1]))
    except ValueError:
        return date(today.year, 2, 28) if (month, int(m[1])) == (2, 29) else None  # Schalttag
    if not m[4] and (d - today).days < -200:  # im Dezember vom Januar die Rede
        d = d.replace(year=d.year + 1) if (d.month, d.day) != (2, 29) else d
    return d


def _born(text: str, today: date, n: float) -> bool:
    """Ist heute dieser Geburtstag? Wer am 29. Februar geboren ist, feiert ohne Schalttag am 28."""
    d = _dates(text, n)
    return bool(d) and ((d.month, d.day) == (today.month, today.day) or (d.month, d.day) == (2, 29) and (today.month, today.day) == (2, 28) and not isleap(today.year))


def _count(c, chat: int, key: str) -> int:
    return c.execute("SELECT COUNT(*) FROM impulse WHERE chat = ? AND state = 'erledigt' AND json_valid(reason) AND json_extract(reason, '$.key') = ?", (chat, key)).fetchone()[0]


def _done(c, chat: int, key: str, days: float, n: float) -> bool:
    return c.execute("SELECT 1 FROM impulse WHERE chat = ? AND state = 'erledigt' AND json_valid(reason) AND json_extract(reason, '$.key') = ? AND w_done > ?", (chat, key, n - days * DAY)).fetchone() is not None


def reason(c, chat: int, fig: dict, me: dict, rel: dict, n: float, rng: random.Random, jump: bool = False) -> dict | None:
    """Der beste Anlass, sich jetzt zu melden: {"key", "text", "event"?, "thread"?} oder None (dann schreibt sie nicht)."""
    pid, tok, now = fig["id"], me["tok"] | fig["tok"], clock.local(n)
    today, stage, crowd = now.date(), rel["stage"], _crowd(c, chat)
    count, last = unanswered(c, chat, pid, me["id"])
    whom = "der Gruppe" if crowd else "{me}"
    if rel.get("conflict") and crowd:
        return None
    if rel.get("conflict"):
        r = c.execute("SELECT MAX(w_at) FROM relation_log WHERE a = ? AND b = ? AND what = 'Streit'", (pid, me["id"])).fetchone()[0] or n
        if rel.get("sorry") and n - rel["sorry"] > 14 * HOUR and stage != "fremd" and not count and not _done(c, chat, "streit", 3, n):
            return {"key": "streit", "text": "{me} hat sich bei dir entschuldigt, und du hast darüber geschlafen. Du gehst einen kleinen Schritt auf {ihn} zu, auf deine Art und ohne großes Gerede."}
        if n - r > 30 * HOUR and stage in ("vertraut", "eng") and not rel.get("sorry") and not count and not _done(c, chat, "streit", 3, n):
            return {"key": "streit", "text": "Zwischen euch ist noch Streit. Du bist nicht fertig damit, aber die Stille nervt dich. Du schreibst etwas Knappes dazu, ohne nachzugeben."}
        return None
    silent = max(c.execute("SELECT MAX(w_at) FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL", (chat, me["id"])).fetchone()[0] or 0, _met(c, chat, pid)[1])
    birthday = _special(c, chat, pid, me["id"], n)[0] and not _done(c, chat, f"geburtstag:{today.year}", 300, n)
    if count and not jump and not birthday and n - (silent or n) >= 3 * DAY and not crowd:
        return {"key": "still", "text": "{me} hat sich " + clock.ago(silent, n).replace("vor", "seit", 1) + " nicht mehr gemeldet. Du schreibst einmal kurz, ohne Vorwurf und ohne Drama."}
    best = []
    know = _known(c, pid, me["id"], n)
    for f in know:
        if crowd and f["slot"] != "geburtstag" and f["via"] != f"gruppe:{chat}":
            continue
        d = _due(f) if f["slot"] != "geburtstag" else None
        if f["slot"] == "geburtstag" and _born(f["text"], today, n) and not _done(c, chat, f"geburtstag:{today.year}", 300, n):
            return {"key": f"geburtstag:{today.year}", "text": "{me} hat heute Geburtstag. Du gratulierst, auf deine Art."}
        if d:
            gone = (today - d).days
            if gone == 0 and now.hour < 14 and not _done(c, chat, f"vor:{f['id']}", 30, n):
                best.append((9, {"key": f"vor:{f['id']}", "text": f"Heute steht bei {{me}} an: {f['text']} Du denkst daran und schreibst kurz etwas dazu.", "thread": f["id"]}))
            elif (gone == 0 and now.hour >= 18 or 1 <= gone <= 3) and not _heard(c, chat, me["id"], know, f, d, n):
                best.append((8, {"key": f"nach:{f['id']}", "text": f"Das müsste inzwischen vorbei sein: {f['text']} Du willst wissen, wie es war.", "thread": f["id"]}))
        elif f["kind"] == "faden" and n - f["w_at"] > 20 * HOUR and (not f["w_used"] or n - f["w_used"] > 6 * DAY) and _count(c, chat, f"faden:{f['id']}") < 2:
            best.append((3, {"key": f"faden:{f['id']}", "text": f"Zwischen euch ist seit {clock.ago(f['w_at'], n)} offen: {f['text']} Du kommst darauf zurück.".replace("seit vor ", "seit ").replace("seit heute", "noch"), "thread": f["id"]}))
    feast = {(1, 1): "Heute ist Neujahr", (12, 24): "Heute ist Heiligabend", (12, 31): "Heute ist Silvester"}.get((today.month, today.day))
    if feast and stage != "fremd" and not _done(c, chat, f"fest:{today}", 300, n):
        best.append((6, {"key": f"fest:{today}", "text": f"{feast}. Du schreibst {whom} etwas dazu, auf deine Art."}))
    for p in c.execute(f"SELECT id, title, w_start FROM plan WHERE chat = ? AND person = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start > ? AND w_start < ? AND {db.live('plan')}", (chat, pid, n + HOUR, n + 26 * HOUR)):
        if not _done(c, chat, f"treffen:{p['id']}", 30, n):
            best.append((7, {"key": f"treffen:{p['id']}", "text": f"Ihr seid verabredet: {p['title']} Das ist {clock.label(p['w_start'])}. Du schreibst kurz deswegen: eine Kleinigkeit, die noch offen ist, oder eine Bedingung."}))
    for r in c.execute("SELECT event, text, tell, w_at FROM perception WHERE person = ? AND source = 'selbst' AND told = 0 AND tell > 0 AND w_at > ? AND w_at <= ? AND event IN (SELECT id FROM event WHERE kind = 'alltag')", (pid, n - 22 * HOUR, n)):
        when = "Heute" if clock.local(r["w_at"]).date() == today else "Gestern"
        best.append(({1: 0.7, 2: 3, 3: 5}[r["tell"]], {"key": f"erlebnis:{r['event']}", "event": r["event"],
                                                      "text": f"{when} ist bei dir das passiert: {people.fill(r['text'], tok)} Das erzählst du {whom} in deinen eigenen Worten: kurz, aber so, dass man versteht, was daran komisch, ärgerlich oder schön war."}))
    for r in c.execute(f"SELECT event.id, event.w_at, p.text, json_array_length(m.extra, '$.treffen.wer') AS people FROM event JOIN perception p ON p.event = event.id AND p.person = ? JOIN source s ON s.tbl = 'event' AND s.row = event.id JOIN message m ON m.id = s.message "
                       f"WHERE event.kind = 'treffen' AND m.chat = ? AND event.w_at > ? AND {db.live('event')}", (pid, chat, n - 20 * HOUR)).fetchall():
        if not _done(c, chat, f"danach:{r['id']}", 30, n) and not (crowd and r["people"] == 1):  # War nur sie dabei, geht es die Gruppe nichts an
            best.append((9, {"key": f"danach:{r['id']}", "text": f"Ihr habt euch {clock.ago(r['w_at'], n)} getroffen, jetzt bist du wieder für dich. So war es: {r['text']} Du schreibst {whom} noch eine Kleinigkeit dazu, "
                             "die nur jemand schreiben kann, der dabei war. Kein Dankeschön und keine Zusammenfassung."}))
    if not crowd and stage != "fremd" and (h := next(iter(_heard_of(c, fig, n, 2)), None)) and not c.execute("SELECT 1 FROM impulse WHERE chat = ? AND state = 'erledigt' AND reason LIKE '%\"gehört:%' AND w_done > ?", (chat, n - 5 * DAY)).fetchone():
        best.append((0.9, {"key": f"gehört:{h['event']}", "event": h["event"], "text": f"{h['text']} Das erzählst du {{me}} kurz weiter, in deinen eigenen Worten und so, dass klar ist, dass es {h['name']} passiert ist und nicht dir."}))
    chatted = c.execute("SELECT COUNT(*) FROM message WHERE chat = ? AND kind = 'text' AND deleted IS NULL", (chat,)).fetchone()[0]
    if chatted >= 30 and not c.execute("SELECT 1 FROM impulse WHERE chat = ? AND state = 'erledigt' AND reason LIKE '%\"frage:%' AND w_done > ?", (chat, n - 4 * DAY)).fetchone():
        left = [q for i, q in enumerate((life(fig) or {}).get("fragen", [])) if not _done(c, chat, f"frage:{i}", 400, n)]
        if left:
            q = rng.choice(left)
            best.append((1.6, {"key": f"frage:{life(fig)['fragen'].index(q)}", "text": f"Dir geht eine Frage nicht aus dem Kopf: {people.fill(q, {'me': 'jemand von euch'}) if crowd else q}. Die stellst du {whom} einfach so, in deinen eigenen Worten."}))
    if not best:
        return {"key": "sprung", "text": f"Seit eurem letzten Gespräch ist etwas Zeit vergangen, jetzt ist {clock.label(n)}. Du schreibst {whom} etwas Kleines aus deinem Moment."} if jump else None
    top = [b for b in best if b[0] >= 6]
    return rng.choices([b[1] for b in top or best], [b[0] for b in top or best])[0]


def stale(c, chat: int, who: int, why: dict, n: float) -> bool:
    """Ist dieser Anlass inzwischen verbraucht? Zwischen dem Schreiben und dem Zustellen können Stunden liegen."""
    if why.get("event") and not c.execute("SELECT 1 FROM perception WHERE event = ? AND person = ? AND told = 0", (why["event"], who)).fetchone():
        return True
    return why["key"].split(":")[0] in ("geburtstag", "fest", "vor", "nach", "treffen", "danach", "frage", "faden") and _done(c, chat, why["key"], 5, n)


def after_turn(c, chat: int, who: int, seed: random.Random, own: bool):
    """Nach einer Antwort (own: nachdem sie sich selbst gemeldet hat) fällt ihr manchmal noch etwas ein. Nur, wenn er nicht vorher schreibt."""
    level = settings(c, chat)["initiative"]
    if seed.random() >= MORE[level] * (4 if own else 1):
        return
    n = clock.now(c)
    lo, hi = (3 * 60, 18 * 60) if own else (45, 170)
    s = n + seed.randint(lo, hi)
    rev = c.execute("SELECT rev FROM chat WHERE id = ?", (chat,)).fetchone()[0]
    db.insert(c, "impulse", person=who, chat=chat, reason="nachtrag", w_from=s, w_to=s + (900 if own else 300), rev=rev, series=1)


def after_jump(c, chat: int, seed: random.Random) -> bool:
    """Nach dem Vorspulen fängt sie oft selbst wieder an (eine Nachricht)."""
    who, me, n = partner(c, chat, seed.random()), people.me(c), clock.now(c)
    r = c.execute("SELECT contact FROM chat WHERE id = ?", (chat,)).fetchone()
    wrote = c.execute("SELECT 1 FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL", (chat, me["id"])).fetchone()
    if r["contact"] == "pause" or settings(c, chat)["initiative"] == "aus" or not wrote or unanswered(c, chat, who, me["id"])[0] >= 2 or seed.random() > 0.8 or away(c, people.figure(c, who), n):
        return False
    if c.execute("SELECT 1 FROM plan WHERE chat = ? AND kind = 'treffen' AND status IN ('angenommen', 'fällig') AND w_start BETWEEN ? AND ?", (chat, n - 3 * HOUR, n + HOUR)).fetchone():
        return False  # Ihr seht euch gleich
    c.execute("UPDATE impulse SET state = 'verfallen', w_to = 0 WHERE chat = ? AND state = 'offen' AND (series > 0 OR reason = 'sprung' OR w_from < ?)", (chat, n + SPACE))
    db.insert(c, "impulse", person=who, chat=chat, reason="sprung", w_from=n, w_to=n + 600)
    return True


def upkeep(c, chat: int, n: float, gap: float = 0) -> None:
    """Anlässe eines Chats pflegen: für heute auslosen, Verpasstes verfallen lassen und höchstens einmal nachholen.
    gap: so viele Sekunden war der PC gerade aus oder im Standby."""
    who, me = partner(c, chat, clock.day(n)), people.me(c)
    fig, rel = people.figure(c, who), people.relation(c, who, me["id"])
    r = c.execute("SELECT contact FROM chat WHERE id = ?", (chat,)).fetchone()
    late = c.execute("UPDATE impulse SET state = 'verfallen' WHERE chat = ? AND state = 'offen' AND w_to < ?", (chat, n)).rowcount
    c.execute("UPDATE plan SET status = 'erledigt' WHERE chat = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start < ?", (chat, n - 3 * DAY))  # Niemand hat gesagt, wie es war
    off = r["contact"] == "pause" or settings(c, chat)["initiative"] == "aus"
    if off:
        c.execute("UPDATE impulse SET state = 'verfallen' WHERE chat = ? AND state = 'offen'", (chat,))
        return
    if not c.execute("SELECT 1 FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL LIMIT 1", (chat, me["id"])).fetchone():
        return  # wer noch nie geschrieben hat, wird nicht angeschrieben
    st, today = db.meta(c, "welt") or {}, clock.day(n)
    if st.get("kontakt", {}).get(str(chat)) != today:
        st.setdefault("kontakt", {})[str(chat)] = today
        db.set_meta(c, "welt", st)
        plan_contacts(c, chat, fig, rel["stage"], n, db.meta(c, "seed"))
    away_, rate = random.Random(f"{chat}:{today}:pause"), LEVELS[settings(c, chat)["initiative"]] * CLOSE[rel["stage"]]
    missed = gap > 12 * HOUR and away_.random() < rate * gap / DAY or c.execute("SELECT COUNT(*) FROM impulse WHERE chat = ? AND state = 'verfallen' AND series = 0 AND reason != 'sprung' AND w_to > ?", (chat, n - 2 * DAY)).fetchone()[0]
    busy = c.execute("SELECT 1 FROM impulse WHERE chat = ? AND (state IN ('offen', 'eingereiht') OR (state = 'erledigt' AND w_done > ?))", (chat, n - 20 * HOUR)).fetchone()
    talked = c.execute("SELECT MAX(w_at) FROM message WHERE chat = ? AND deleted IS NULL", (chat,)).fetchone()[0] or 0
    if (late or gap) and missed and not busy and n - talked > SPACE and (t := next_slot(c, fig, n + 120)) and t < n + 18 * HOUR:
        c.execute("UPDATE impulse SET w_to = 0 WHERE chat = ? AND state = 'verfallen' AND w_to > ?", (chat, n - 2 * DAY))  # zählt nur einmal als verpasst
        s, d = t + random.Random(f"{chat}:{t}").randint(0, 600), clock.local(t).date()
        end = next((_at(d, hi) for lo, hi in _slots(fig, d) if _at(d, lo) <= t < _at(d, hi)), t + WINDOW)  # nicht nachts und nicht aus dem Büro
        db.insert(c, "impulse", person=who, chat=chat, reason="nachholen", w_from=s, w_to=min(s + WINDOW, end + 900))


def hold(c, imp, n: float) -> float | str | None:
    """Darf dieser Anlass jetzt heraus? None: ja. Zahl: in so vielen Sekunden wieder nachsehen. Text: verfällt, mit Grund."""
    chat, who, me, now = imp["chat"], imp["person"], people.me(c)["id"], clock.real()
    ch = c.execute("SELECT contact, turn, rev FROM chat WHERE id = ?", (chat,)).fetchone()
    if ch["contact"] == "pause" or settings(c, chat)["initiative"] == "aus":
        return "Kontakt pausiert"
    if n > imp["w_to"]:
        return "zu spät"
    if imp["rev"] is not None and imp["rev"] != ch["rev"]:
        return "es kam eine neue Nachricht"
    if ch["turn"] and json.loads(ch["turn"])["state"] != "fehler" or c.execute("SELECT 1 FROM message WHERE chat = ? AND visible > ? AND at <= ?", (chat, now, now)).fetchone():
        return 20
    if together(c, who):
        return 600
    if imp["reason"] in ("nachtrag", "sprung", "danach") and away(c, people.figure(c, who), n):
        return "beschäftigt"
    if imp["reason"] in ("nachtrag", "sprung", "danach"):
        return None
    last = c.execute("SELECT w_at FROM message WHERE chat = ? AND deleted IS NULL AND kind != 'zeit' ORDER BY id DESC LIMIT 1", (chat,)).fetchone()
    if last and 0 <= n - last["w_at"] < TALKING:
        return TALKING - (n - last["w_at"]) + 60
    count, when = unanswered(c, chat, who, me)
    if when and 0 <= n - when < SPACE:
        return "gerade erst gemeldet"
    if (count > 4 or 0 <= n - when < SILENCE.get(count, 0)) and not (count < 5 and _special(c, chat, who, me, n)[0]):
        return "keine Antwort auf die letzten Nachrichten"
    if c.execute("SELECT 1 FROM impulse WHERE chat != ? AND state = 'erledigt' AND w_done > ? AND w_done <= ?", (chat, n - 1800, n)).fetchone():
        return 600  # nicht alle auf einmal
    if away(c, people.figure(c, who), n):
        return 900
    return None
