"""Was eine Figur gerade weiß, und daraus der Text für das Sprachmodell.

Aufbau: fester Anfang (Karte, Regeln, Beispiele) → Wissen über den Nutzer → Verlauf → kleiner Schluss mit Lage und Uhrzeit.
Nur der Schluss ändert sich bei jeder Nachricht, der Rest bleibt im Zwischenspeicher des Modells.
Hier wird nur gelesen. Alles kommt aus Sicht der Figur: nur eigenes Wissen, nur eigene Chats."""
from __future__ import annotations

import json
import re

from . import care, check, clock, db, emoji, people, photo, world

HISTORY = 7000       # so viele Tokens (geschätzt) darf der Verlauf haben
SERIOUS = 3 * 3600   # so lange bleibt ein ernster Satz des Nutzers für die Figur ernst
SILENT = 15          # höchstens einmal in so vielen Zügen liest sie nur
FEELINGS = ("froh", "gerührt", "genervt", "gekränkt", "wütend", "traurig", "besorgt", "eifersüchtig")
CORE = ("beruf", "alter", "geburtstag", "wohnort", "familie", "freunde", "haustier")
_PAST = re.compile(r"\bweißt du noch\b|\berinner\w*|\bdamals\b|\bneulich\b|\bletztens\b|\bdu (?:hast|hattest) (?:doch |mal |gesagt|geschrieben|erzählt)|\bhab(?:e)? ich (?:dir )?(?:\w+ )?(?:gesagt|erzählt|geschrieben)|"
                   r"\bwie (?:hieß|heißt|war)\b|\bwas (?:war|hab|hatte)\b|\bwann (?:war|hab|hatte)\b|\bwer (?:war|hat)\b|\bwo (?:war|hab)\b|\bwelche[rsnm]?\b", re.I)
NOTE = {"sexuell": "({me} drängt gerade auf etwas Sexuelles. Das willst du nicht und beendest das Thema.)"}


def tokens(t: str) -> int:
    """Grob und eher zu viel: Deutsch braucht rund ein Token je drei Zeichen."""
    return len(t) // 3 + 2


# ------------------------------------------------------------------ fester Anfang
def _examples(card: dict, stage: str, head: str) -> str:
    ex = card.get("beispiele") or {}
    groups = ex.get(stage) or ex.get({"eng": "vertraut"}.get(stage, "fremd")) or []
    if not groups:
        return ""
    return "\n\n".join([head] + ["\n".join(("Er: " + " / ".join(x["texte"])) if x["wer"] == "er" else "Du: " + json.dumps([check.marked(t) for t in x["texte"]], ensure_ascii=False) for x in g)
                                 for g in groups])


def rules(fig: dict) -> list[str]:
    """Wie sie schreibt. Steht in der Karte keine eigene Auswahl, entscheiden ihre Merkmale: Nur wer Humor hat, legt einen drauf."""
    a, card, out = people.asset("alltag"), fig["card"], []
    known = {r["id"]: r for r in a["regeln"]}
    for i in card.get("regeln") or known:
        r = known.get(i)
        if i == "sprache" and card.get("stimme"):
            t = a["stimmen"][card["stimme"]]
        elif r is None or not card.get("regeln") and r.get("wenn") and fig["traits"].get(r["wenn"][0], 50) < r["wenn"][1]:
            t = a["sonst"].get(i)
        else:
            t = r["text"]
        if t:
            out.append(t)
        if i == "menge" and fig.get("emojis"):
            out.append(a["emojis"][fig["emojis"]])
    out[-1:-1] = [f"Für deinen Ton hast du dir vorgenommen, ohne es je zu erwähnen: {t}" for t in fig.get("ton", ())]  # vor der Grenze, die bleibt das Letzte
    return out


def own_tokens(fig: dict, me: dict) -> dict:
    sex = fig["card"].get("geschlecht")
    return me["tok"] | fig["tok"] | {"name": fig["name"], "assistent": "kein Assistent und kein Unterhalter" if sex == "m" else "kein Programm und nicht zur Unterhaltung da" if sex == "d" else "keine Assistentin und keine Unterhalterin"}


def system(fig: dict, stage: str, me: dict, facts: str = "") -> str:
    a, card, lines, tok = people.asset("alltag"), fig["card"], rules(fig), own_tokens(fig, me)
    parts = [a["kopf"], "WER DU BIST\n" + people.sheet(card) + "\n\nIhr beide: " + (card.get("stufen") or a["stufen"])[stage],
             "SO SCHREIBST DU\n" + "\n".join("- " + r for r in lines), _examples(card, stage, a["beispielkopf"]), facts, a["format"]]
    return people.fill("\n\n".join(p for p in parts if p), tok)


# ------------------------------------------------------------------ Verlauf
def usable(extra: dict) -> bool:
    """Darf der Text dieser Nachricht wörtlich ins Modell? Nur ohne Vermerk oder nach Freigabe durch den Prüfer."""
    return extra.get("schutz") in (None, "ok")


def shown(m, me_name: str) -> str | None:
    """Text einer Nachricht des Nutzers, wie das Modell ihn sehen darf. None: gar nicht (auch, solange er noch zu prüfen ist)."""
    if m["extra"].get("schutz") == "sexuell":  # Steckt dahinter ein Übergriff oder eine Krankheit, wird niemand dafür abgewimmelt
        return people.fill(care.NOTE.get(m["extra"].get("not")) or NOTE["sexuell"], {"me": me_name})
    if not usable(m["extra"]):
        return None
    return (f"(Antwort auf „{m['quote']}“) " if m.get("quote") else "") + m["text"]


def rows(c, chat: int, after: int = 0, before: int | None = None) -> list[dict]:
    r = c.execute("SELECT m.id, m.sender, m.kind, m.text, m.turn, m.extra, m.w_at, substr(q.text, 1, 120) AS quote, (SELECT about FROM media WHERE id = m.media) AS about, (SELECT name FROM person WHERE id = m.sender) AS von FROM message m "
                  "LEFT JOIN message q ON q.id = m.reply_to AND q.deleted IS NULL AND COALESCE(json_extract(q.extra, '$.schutz'), 'ok') = 'ok' "
                  "WHERE m.chat = ? AND m.id > ? AND m.id <= ? AND m.deleted IS NULL ORDER BY m.id", (chat, after, 1 << 60 if before is None else before)).fetchall()
    return [dict(x) | {"extra": json.loads(x["extra"])} for x in r]


def names(c, chat: int) -> dict[int, str]:
    """Alle, die hier schreiben oder einmal geschrieben haben."""
    return {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM person WHERE id IN (SELECT person FROM chat_member WHERE chat = ?1 UNION SELECT sender FROM message WHERE chat = ?1)", (chat,)).fetchall()}


def is_meeting(m: dict) -> bool:
    return m["kind"] == "hinweis" and "treffen" in m["extra"]


def _met_line(m: dict, who: int, me: str, crowd: bool = False) -> str:
    """Eintrag „Treffen“ für das Modell: Dazwischen haben sie sich gesehen, und so war es aus Sicht dieser Figur.
    crowd: für die Gruppe. War sie dort als Einzige dabei, bleibt der Inhalt unter den beiden."""
    mt = m["extra"]["treffen"]
    if mt["art"] == "ausfall":
        return f"({clock.label(mt['zeit'])}: Eure Verabredung ist ausgefallen: {mt['titel']})"
    if who not in mt["wer"]:
        return f"({clock.label(mt['zeit'])}: Die anderen haben sich getroffen, du warst nicht dabei: {mt['titel']})"
    if crowd and len(mt["wer"]) == 1:
        return f"({clock.label(mt['zeit'])}: Du hast dich mit {me} getroffen: {mt['titel'].rstrip('.')}. {_ALONE})"
    return f"({clock.label(mt['zeit'])}: Ihr habt euch getroffen. {m['extra'].get('wie', {}).get(str(who)) or mt['titel']} Jetzt schreibt ihr wieder am Handy.)"


_ALONE = "Die anderen waren nicht dabei, und was da war, behältst du hier für dich."


def meetings(c, who: int, chat: int | None = None, before: tuple[int, int] | None = None, limit: int = 5) -> list[str]:
    """Woran sich diese Figur von früheren Treffen erinnert. chat: nur Treffen aus dieser Gruppe und nichts, was dort niemand sonst weiß;
    before (Chat, Nachricht): Was dort ab hier steht, liest sie im Verlauf."""
    rs = c.execute(f"SELECT event.w_at, event.text AS title, p.text, m.id, m.chat, json_array_length(m.extra, '$.treffen.wer') AS people FROM event JOIN perception p ON p.event = event.id AND p.person = ? JOIN source s ON s.tbl = 'event' AND s.row = event.id JOIN message m ON m.id = s.message "
                   f"WHERE event.kind = 'treffen' AND {db.live('event')} ORDER BY event.w_at DESC LIMIT 30", (who,)).fetchall()
    keep = [r for r in rs if (chat is None or r["chat"] == chat) and (before is None or r["chat"] != before[0] or r["id"] < before[1])][:limit]
    return [f"{clock.date_label(r['w_at'])}: " + (r["text"] if chat is None or r["people"] != 1 else f"{r['title'].rstrip('.')}. {_ALONE}") for r in keep[::-1]]


def alone(c, who: int, chat: int, n: float) -> list[str]:
    """Verabredungen und Treffen, von denen in dieser Gruppe sonst niemand weiß: laufende und kommende aus anderen Chats, und wie es war, wenn aus der Gruppe nur sie kam."""
    return [r[0] for r in c.execute(f"SELECT title FROM plan WHERE person = ? AND chat != ? AND kind = 'treffen' AND (status = 'fällig' OR status = 'angenommen' AND w_end > ?) AND {db.live('plan')}", (who, chat, n))] + [
        r[0] for r in c.execute(f"SELECT p.text FROM event JOIN perception p ON p.event = event.id AND p.person = ? JOIN source s ON s.tbl = 'event' AND s.row = event.id JOIN message m ON m.id = s.message WHERE event.kind = 'treffen' "
                                f"AND m.chat = ? AND json_array_length(m.extra, '$.treffen.wer') = 1 AND {db.live('event')} ORDER BY event.w_at DESC LIMIT 5", (who, chat))]


def to_turns(ms: list[dict], me: dict, fig_id: int, n: float | None = None, who: dict[int, str] | None = None) -> tuple[list, list[int]]:
    """Nachrichten → Züge ("ich", Text) | ("sie", [Texte]) | ("zeit", Marke); dazu die Nummern der verwendeten Nachrichten.
    who: In Gruppen steht vor allem, was nicht von ihr selbst ist, der Name."""
    out, used, last_t, last_turn, notes = [], [], None, None, []

    def flush():
        """Reaktionen stehen hinter der ganzen Antwort, nicht mitten darin."""
        out.extend(("zeit", t) for t in notes)
        notes.clear()
    for m in ms:
        if notes and not (m["sender"] == fig_id and last_turn is not None and last_turn == m["turn"]):
            flush()
            last_turn = None
        if is_meeting(m) or photo.is_photo(m):
            out.append(("zeit", photo.note(m, fig_id) or _met_line(m, fig_id, me["name"], bool(who))))
            used.append(m["id"])
            last_t, last_turn = m["w_at"], None
            if photo.is_photo(m):
                notes += emoji.lines(m, "", me, fig_id, who or {})
            continue
        if m["kind"] not in ("text", "gelesen"):
            continue
        t = shown(m, me["name"]) if m["sender"] == me["id"] else m["text"] if usable(m["extra"]) else None
        if t is None:
            continue
        gap = clock.gap(last_t, m["w_at"])
        if gap:
            out.append(("zeit", gap))
            last_turn = None
        last_t = m["w_at"]
        used.append(m["id"])
        if m["sender"] != fig_id:
            out.append(("ich", f"{who.get(m['sender'], 'Jemand')}: {t}" if who else t))
            last_turn = None
        elif m["kind"] == "gelesen":
            out.append(("sie", []))
            last_turn = None
        elif last_turn is not None and last_turn == m["turn"]:
            out[-1][1].append(check.marked(t))
        else:
            out.append(("sie", [check.marked(t)]))  # Von früher fehlen Fragezeichen, und sie ahmt sich selbst nach
            last_turn = m["turn"]
        notes += emoji.lines(m, m["text"], me, fig_id, who or {}) if usable(m["extra"]) else []
    flush()
    if n is not None and last_t is not None and (gap := clock.gap(last_t, n)):
        out.append(("zeit", gap))
    return out, used


def _fit(ms: list[dict], most: int = HISTORY) -> list[dict]:
    """Älteres weglassen, bis es passt. Einmal von vorn durchgezählt: So hängt der Anfang nur an älteren Nachrichten und
    bleibt lange an derselben Stelle (dann passt der Zwischenspeicher des Modells), und das Neueste ist immer dabei."""
    cost = [tokens(m["text"]) + 12 for m in ms]
    start = total = 0
    for i, k in enumerate(cost):
        total += k
        if total > most:
            while start < i and total > 0.6 * most:
                total -= cost[start]
                start += 1
    return ms[start:]


def messages(system_text: str, turns: list, tail: str) -> list[dict]:
    out, buf, wrote = [{"role": "system", "content": system_text}], [], False
    for who, t in turns:
        if who == "sie":
            empty = "(du schreibst zuerst)" if len(out) == 1 else "(du schreibst noch etwas)"
            out += [{"role": "user", "content": "\n".join(buf) or empty}, {"role": "assistant", "content": json.dumps({"nachrichten": t}, ensure_ascii=False)}]
            buf, wrote = [], False
        else:
            buf.append(t)
            wrote = wrote or who == "ich"
    return out + [{"role": "user", "content": "\n".join(buf + ([] if wrote else ["(keine neue Nachricht, du schreibst von dir aus)"])) + "\n\n" + tail}]


# ------------------------------------------------------------------ Wissen
def _touch(keys: str, text_topics: set[str], text: str) -> bool:
    """Berührt die Nachricht dieses Wissen? Stichwörter reichen als Wortanfang („arbeit“ passt auf „arbeitest“)."""
    ws = re.findall(r"[a-zäöüß]+", text.lower())
    return any(w.startswith(k[:7]) if len(k) >= 5 else w == k for k in keys.split() for w in ws) or bool(check.topics(keys) & text_topics)


def _know(c, where: str, *args) -> list[dict]:
    return [dict(r) for r in c.execute(f"SELECT id, kind, slot, text, status, via, w_at, w_used FROM knowledge WHERE {where} AND (w_until IS NULL OR w_until > ?) AND {db.live('knowledge')} "
                                       "ORDER BY id", (*args, clock.now(c)))]


def facts_about(c, owner: int, about: int) -> list[dict]:
    return _know(c, "owner = ? AND about = ? AND kind IN ('fakt', 'glaube') AND status != 'korrigiert'", owner, about)


def own_claims(c, who: int) -> list[dict]:
    """Was die Figur im Chat über sich gesagt hat (nicht die Vorlage)."""
    return _know(c, "owner = ? AND about = ? AND kind = 'eigen' AND via != 'vorlage' AND status != 'korrigiert'", who, who)


def open_threads(c, owner: int, about: int) -> list[dict]:
    return _know(c, "owner = ? AND about = ? AND kind = 'faden' AND status = 'offen'", owner, about)[-12:]


def _met(c, who: int) -> int | None:
    r = c.execute("SELECT e.w_at FROM event e JOIN perception p ON p.event = e.id WHERE e.kind = 'kennenlernen' AND p.person = ? ORDER BY e.id LIMIT 1", (who,)).fetchone()
    return r[0] if r else None


def _dated(f: dict) -> str:
    """Vorhaben mit dem Tag, an dem es gesagt wurde: Ein „bald“ ist Wochen später nicht mehr bald."""
    return f["text"] + (f" (gesagt am {clock.date_label(f['w_at'])})" if f["slot"] == "vorhaben" else "")


NEW = 6  # so viele Antworten lang steht der erste Abend in der Lage, danach reitet sie sonst auf ihm herum


def _facts_block(c, fig: dict, me: dict, stage: str, chat: int, first_id: int, new: bool) -> tuple[str, list[dict], set[int]]:
    """Fester Teil über den Nutzer: das Wichtigste, das sie weiß, und was früher war."""
    fs = facts_about(c, fig["id"], me["id"])
    core = [f for f in fs if f["slot"] in CORE]
    pick = sorted((core[-8:] + [f for f in fs if f not in core][-8:]), key=lambda f: f["id"])
    out, a, met = [], fig["card"].get("anfang"), _met(c, fig["id"])
    if a and met and not new:  # Am Anfang steht es in der Lage. Später bleibt nur, woher ihr euch kennt
        out.append("SO HABT IHR EUCH KENNENGELERNT\n" + people.fill(a["text"], me["tok"] | {"Wann": "Am " + clock.date_label(met)}))
    if pick:
        out.append("WAS DU ÜBER {me} WEISST\n" + "\n".join("- " + _dated(f) for f in pick))
    if dates := meetings(c, fig["id"], before=(chat, first_id)):
        out.append("SO WAREN EURE TREFFEN\n" + "\n".join("- " + t for t in dates))
    old = c.execute(f"SELECT text FROM summary WHERE chat = ? AND {db.TOP} AND last < ? ORDER BY last", (chat, first_id)).fetchall()
    if old:
        out.append("WAS ZWISCHEN EUCH BISHER WAR\n" + "\n".join(r["text"] for r in old))
    return "\n\n".join(out), fs, {f["id"] for f in pick}


def recall(c, fig: dict, me: dict, stage: str, query: str, facts: list[dict], shown_ids: set[int], chat: int, first_id: int, n: float) -> list[str]:
    """Woran die Nachricht sie erinnert: eigenes Leben, weitere Fakten, ältere Nachrichten. Höchstens vier Zeilen."""
    if not query:
        return []
    tp, out = check.topics(query), []
    own = _know(c, "owner = ? AND about = ? AND kind IN ('eigen', 'geheimnis') AND status != 'korrigiert'", fig["id"], fig["id"])[::-1]
    close = stage in ("vertraut", "eng")
    tok = me["tok"] | fig["tok"]
    for r in own:
        if r["kind"] == "geheimnis" and not close:
            continue  # was sie noch nicht erzählt, steht gar nicht erst im Text
        if _touch(r["slot"] if r["via"] == "vorlage" else r["slot"] + " " + r["text"], tp, query):
            t = people.fill(r["text"], tok)
            out.append(("Ein Geheimnis von dir, erzähl es nur, wenn {me} ernsthaft fragt: " if r["kind"] == "geheimnis" else "") + t)
        if len(out) == 2:
            break
    out += [_dated(f) for f in facts if f["id"] not in shown_ids and check.topics(f["text"]) & tp][-2:]
    if _PAST.search(query) or check.is_question(query):
        out += search_old(c, chat, me, fig, query, first_id, n)
    return out[:4]


def search_old(c, chat: int, me: dict, fig: dict, query: str, first_id: int, n: float, limit: int = 2) -> list[str]:
    """Passende Nachrichten von vor dem sichtbaren Verlauf, mit der Antwort darauf. In Gruppen nichts von vor ihrem Beitritt."""
    terms = sorted({w for w in re.findall(r"[a-zäöüß]{4,}", query.lower()) if w not in check.STOP}, key=len, reverse=True)[:6]
    if not terms or first_id <= 1:
        return []
    q = " OR ".join('"' + w[:max(4, len(w) - 2)] + '"' for w in terms)
    hits = c.execute("SELECT m.id, m.sender, m.text, m.extra, m.w_at FROM message_fts JOIN message m ON m.id = message_fts.rowid WHERE message_fts MATCH ? "
                     "AND m.chat = ? AND m.id < ? AND m.id > (SELECT joined FROM chat_member WHERE chat = m.chat AND person = ?) AND m.deleted IS NULL AND m.kind = 'text' AND COALESCE(json_extract(m.extra, '$.schutz'), 'ok') = 'ok' ORDER BY rank LIMIT ?",
                     (q, chat, first_id, fig["id"], limit)).fetchall()
    out, who_is = [], names(c, chat)
    for h in hits:
        who = "Du" if h["sender"] == fig["id"] else who_is.get(h["sender"], me["name"])
        line = f"{who} {clock.ago(h['w_at'], n)}: „{h['text'][:160]}“"
        nx = c.execute("SELECT sender, text, extra FROM message WHERE chat = ? AND id > ? AND id < ? AND deleted IS NULL AND kind = 'text' AND sender != ? ORDER BY id LIMIT 1",
                       (chat, h["id"], first_id, h["sender"])).fetchone()
        if nx and usable(json.loads(nx["extra"])):
            line += f" – {'du' if nx['sender'] == fig['id'] else who_is.get(nx['sender'], me['name'])}: „{nx['text'][:120]}“"
        out.append("Aus älteren Nachrichten, " + line)
    return out


# ------------------------------------------------------------------ Lage
def _situation(c, fig: dict, me: dict, rel: dict, facts: list, new: bool, own: bool, n: float) -> tuple[str, str, str]:
    """(Lage für den Schluss, Text, auf dessen Themen sie nicht herumreiten soll, was sie gerade tut)"""
    tok = me["tok"] | fig["tok"]
    s, calm = [], []
    a = fig["card"].get("anfang")
    if a and rel["stage"] == "fremd" and (met := _met(c, fig["id"])):
        when = clock.ago(met, n)
        calm.append(people.fill(a["text"], tok | {"Wann": when[0].upper() + when[1:]}))
        if new:
            s.append(calm[0] + ("" if facts else " " + people.fill(a["leer"], tok)))
    calm.append(world.doing(c, fig, me, n))
    s.append(calm[-1] if own or calm[-1].startswith("Genau jetzt") else people.fill("Nebenbei, und nur wichtig, wenn {me} danach fragt: ", tok) + calm[-1])
    if rel.get("conflict"):
        s.append(f"Zwischen euch war Streit: {rel['conflict'].rstrip('.')}. " + people.fill(f"{{me}} hat sich dafür entschuldigt ({clock.ago(rel['sorry'], n)}). Vergessen ist es noch nicht, aber du gehst wieder auf {{ihn}} zu und hältst es {{ihm}} nicht mehr vor.", tok)
                 if rel.get("sorry") else f"Zwischen euch ist noch Streit offen: {rel['conflict'].rstrip('.')}. " + people.fill("Du bist kühl und machst es {ihm} nicht leicht. Gibt {er} es aber ehrlich zu oder entschuldigt sich, merkt man, dass es bei dir ankommt.", tok))
    if f := feeling(c, fig["id"], n):
        s.append(f"Du bist {'sehr ' if f['strength'] == 3 else ''}{f['text']}" + (f": {f['cause'].rstrip('.')}." if f["cause"] else "."))
    return " ".join(s), " ".join(calm), "" if calm[-1].startswith("Genau jetzt") else calm[-1]


def feeling(c, who: int, n: float) -> dict | None:
    """Das stärkste Gefühl, das noch nachwirkt. Kleinigkeiten zählen nicht."""
    r = c.execute(f"SELECT text, cause, strength FROM state WHERE person = ? AND kind = 'gefühl' AND w_until > ? AND {db.live('state')} ORDER BY strength DESC, w_at DESC LIMIT 1", (who, n)).fetchone()
    return dict(r) if r and r["strength"] >= 2 else None


def from_group(c, who: int, me: dict, after: float, n: float) -> str | None:
    """Was seit dem letzten Gespräch der beiden in einer gemeinsamen Gruppe los war: die letzten Nachrichten von dort."""
    r = c.execute("SELECT ch.id, ch.title, a.joined, MAX(m.w_at) AS last FROM chat ch JOIN chat_member a ON a.chat = ch.id AND a.person = ? JOIN message m ON m.chat = ch.id AND m.kind = 'text' AND m.deleted IS NULL AND m.id > a.joined "
                  "WHERE ch.kind = 'gruppe' AND ch.archived = 0 GROUP BY ch.id HAVING last > ? ORDER BY last DESC LIMIT 1", (who, max(after, n - 2 * 86400))).fetchone()
    if r is None:
        return None
    who_is = names(c, r["id"])
    ms = [(m, t) for m in rows(c, r["id"], r["joined"])[-12:] if m["kind"] == "text" and m["w_at"] > after and (t := shown(m, me["name"]) if m["sender"] == me["id"] else m["text"])][-5:]
    said = " / ".join(f"{'Du' if m['sender'] == who else who_is.get(m['sender'], '')}: „{t[:140]}“" for m, t in ms)
    where = f"„{r['title']}“" if r["title"] else "mit " + ", ".join(v for i, v in who_is.items() if i not in (who, me["id"]))
    return f"Zuletzt in der Gruppe {where}, {clock.ago(r['last'], n)}: {said}" if said else None


def threads(c, fig: dict, me: dict, query: str, away: float, n: float) -> dict | None:
    """Etwas Offenes zwischen beiden: wenn die Nachricht es berührt oder nach einer längeren Pause (dann nicht dauernd dasselbe)."""
    rs = open_threads(c, fig["id"], me["id"])[::-1]
    tp = check.topics(query)
    return next((r for r in rs if check.topics(r["text"]) & tp), None) or (
        next((r for r in rs if not r["w_used"] or n - r["w_used"] > 5 * 86400), None) if away > 20 * 3600 else None)


_WHEN = re.compile(r"\b(?:treff\w*|sehen|verabred\w*|wann|uhr|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|wochenende|morgen|heute|später|nachher|dabei|bleibts?)\b", re.I)


LATE = 3 * 3600  # so lange nach dem Beginn lässt sich eine Verabredung noch absagen


def plans(c, chat: int, who: int, n: float, late: int = 0) -> list[dict]:
    """Verabredungen, die noch vor ihnen liegen (late: oder vor höchstens so vielen Sekunden angefangen haben). In der Gruppe nur die von dort, zu zweit wissen beide auch von denen aus der Gruppe."""
    return [dict(r) for r in c.execute(f"SELECT id, title, status, w_start, chat FROM plan WHERE person = ? AND (chat = ? OR (SELECT kind FROM chat WHERE id = ?) = 'einzel') AND kind = 'treffen' AND status IN ('vorgeschlagen', 'angenommen') "
                                       f"AND w_start > ? AND {db.live('plan')} ORDER BY w_start", (who, chat, chat, n - late))]


def meeting(c, chat: int, who: int, query: str, n: float) -> str | None:
    """Die nächste Verabredung, wenn sie bald ist oder die Nachricht danach klingt. Oder eine, über die noch nichts feststeht."""
    was = c.execute(f"SELECT title, w_start FROM plan WHERE person = ? AND chat = ? AND kind = 'treffen' AND status = 'angenommen' AND w_start < ? AND w_start > ? AND {db.live('plan')} ORDER BY w_start DESC LIMIT 1",
                    (who, chat, n - 2 * 3600, n - 3 * 86400)).fetchone()
    out = [f"Ihr wart verabredet ({clock.label(was['w_start'])}): {was['title'].rstrip('.')}. Ob es geklappt hat und wie es war, steht hier noch nicht: Behaupte nichts darüber."] if was else []
    off = c.execute(f"SELECT plan.title, plan.w_start FROM plan JOIN replaced r ON r.tbl = 'plan' AND r.row = plan.id AND r.undone = 0 AND r.by IS NULL JOIN message m ON m.id = r.message AND m.sender != ? AND m.kind = 'text' AND m.deleted IS NULL "
                    f"WHERE plan.person = ? AND plan.kind = 'treffen' AND plan.status = 'abgelehnt' AND m.chat = ? AND m.w_at > ? AND plan.w_start > ? AND {db.live('plan')} "
                    # „doch, klappt doch“: Steht wieder etwas für dieselbe Zeit, ist die Absage hinfällig
                    f"AND NOT EXISTS (SELECT 1 FROM plan q WHERE q.person = plan.person AND q.kind = 'treffen' AND q.status IN ('angenommen', 'fällig') AND ABS(q.w_start - plan.w_start) < 1800 AND {db.live('plan').replace('plan.id', 'q.id')}) ORDER BY r.id DESC LIMIT 1",
                    (who, who, chat, n - 36 * 3600, n - 12 * 3600)).fetchone()
    if off:
        out.append(f"Abgesagt und damit erledigt: {off['title'].rstrip('.')} ({clock.label(off['w_start'])}). Du gehst nicht hin und wartest nirgends, außer ihr habt euch danach doch wieder dafür verabredet.")
    r = next(iter(plans(c, chat, who, n)), None)
    if r and (r["status"] == "angenommen" and r["w_start"] - n < 30 * 3600 or _WHEN.search(query) or check.topics(r["title"]) & check.topics(query)):
        out.append(f"Ihr seid verabredet: {r['title']} Das ist {clock.label(r['w_start'])}." if r["status"] == "angenommen" else f"Noch nicht fest ausgemacht: {r['title']}")
    return " ".join(out) or None


def look(c, chat: int, who: int, own: dict | None = None, at: float | None = None) -> dict:
    """Alles, was die Figur für diesen Zug braucht, aus einem Stand der Datenbank.
    own: Anlass, aus dem sie von sich aus schreibt (world.reason), at: für diesen Zeitpunkt statt für jetzt."""
    ch, me = c.execute("SELECT * FROM chat WHERE id = ?", (chat,)).fetchone(), people.me(c)
    fig, n = people.figure(c, who), at or clock.now(c)
    rel = people.relation(c, who, me["id"])
    fig["tok"], fig["emojis"] = fig["tok"] | {"seit": clock.since(rel["w_since"] or n, n)}, emoji.level(c, fig)
    cut = c.execute(f"SELECT COALESCE(MAX(last), 0) FROM summary WHERE chat = ? AND {db.SUMMARY}", (chat,)).fetchone()[0]
    ms = [m for m in _fit(rows(c, chat, cut)) if m["kind"] in ("text", "gelesen") or is_meeting(m) or photo.is_photo(m)]
    turns, used = to_turns(ms, me, who, n)
    ms = [m for m in ms if m["kind"] in ("text", "gelesen")]
    first = used[0] if used else cut + 1
    start = rel["stage"] == "fremd" and c.execute("SELECT COUNT(DISTINCT turn) FROM message WHERE chat = ? AND sender = ? AND deleted IS NULL", (chat, who)).fetchone()[0] < NEW
    facts_text, facts, ids = _facts_block(c, fig, me, rel["stage"], chat, first, start)
    new = []  # Nachrichten des Nutzers seit ihrer letzten Antwort
    for w, t in reversed(turns):
        if w == "sie":
            break
        if w == "ich":
            new.insert(0, t)
    last_id = max((m["id"] for m in ms if m["sender"] == me["id"]), default=0)
    mine = [m for m in ms if m["sender"] == who]
    seen = [m for m in ms if m["id"] <= (mine[-1]["id"] if mine else 0)]  # wie lange war Pause, bevor er wieder geschrieben hat?
    after = [m for m in ms if m["sender"] == me["id"] and (not mine or m["id"] > mine[-1]["id"])]
    away = (after[0]["w_at"] if after else n) - seen[-1]["w_at"] if seen else 0
    query = "\n".join(new)
    about = re.sub(rf"\b(?:{re.escape(me['name'])}|{re.escape(fig['name'])})s?\b", " ", query, flags=re.I)  # „gute nacht mara“ erinnert sie nicht an alles, worin ihr Name vorkommt
    state, calm, doing = _situation(c, fig, me, rel, facts, start, bool(own), n)
    extra = [people.fill(t, me["tok"]) for t in recall(c, fig, me, rel["stage"], about, facts, ids, chat, first, n)]
    life, lived = world.lines(c, fig, about, n)
    extra += life
    if mt := meeting(c, chat, who, about, n):
        extra.append(mt)
    if g := from_group(c, who, me, ms[-1]["w_at"] if ms else 0, n) if not own else None:
        extra.append(g)
    if own and own.get("event"):
        lived = [own["event"]]
    if not own and world.birthday(c, chat, who, me["id"], n):
        done = any(re.search(r"glückwunsch|geburtstag|alles gute|alles liebe", m["text"], re.I) for m in mine if clock.day(m["w_at"]) == clock.day(n))
        extra.insert(0, people.fill("Heute hat {me} Geburtstag" + (", gratuliert hast du schon." if done else "."), me["tok"]))
    if th := None if own else threads(c, fig, me, about, away, n):
        extra.append(f"Noch offen zwischen euch (Stand {clock.ago(th['w_at'], n)}): {th['text']}")
    if serious := care.talk([m for m in ms if m["sender"] == me["id"] and (m["id"] > (mine[-1]["id"] if mine else 0) or m["w_at"] > n - SERIOUS)]):
        extra.insert(0, people.fill(serious, me["tok"]))
    knows = {f["slot"]: f["text"] for f in facts if f["slot"] in ("beruf", "alter", "wohnort")}
    said = "\n".join(t for w, t in turns if w == "ich")
    hers = [t for w, t in turns if w == "sie"]
    return {"chat": chat, "who": who, "rev": ch["rev"], "me": me, "fig": fig, "stage": rel["stage"], "rel": rel, "turns": turns, "new": new, "last_id": last_id,
            "system": system(fig, rel["stage"], me, facts_text), "state": state, "calm": calm, "doing": doing, "gefühl": (f := feeling(c, who, n)) and f["text"], "extra": extra, "knows": knows, "said": said, "now": n, "thread": own.get("thread") if own else th and th["id"], "lived": lived,
            "own": people.fill(own["text"], me["tok"] | fig["tok"]) if own else None,
            "told": "\n".join([facts_text, *(f["text"] for f in facts), *(t for w, t in turns[:len(turns) - len(new)] if w == "ich")]),
            "may_be_silent": bool(own) and own["key"] == "nachtrag" or bool(new) and not serious and not check.is_question(query) and len(hers) >= 3 and [] not in hers[-SILENT:],
            "fresh": [m["id"] for m in after if m["kind"] == "text" and "schutz" not in m["extra"]],
            "check_ids": [m["id"] for m in ms if m["sender"] == me["id"] and m["extra"].get("schutz") == "prüfen"], "care": care.open_ids(ms, me["id"]),
            "last_mine": mine[-1]["id"] if mine else 0, "last": query, "asks": query, "cue": "", "ernst": bool(serious), "group": None, "names": {me["id"]: me["name"], who: fig["name"]}}


def tail(x: dict, hint: str) -> str:
    me, query = x["me"], x["asks"]
    feast = clock.feast(x["now"])
    t = f"[Jetzt: {clock.long_label(x['now'])}{f' ({feast})' if feast else ''}. Das weißt du, {'die anderen wissen' if x['group'] else me['name'] + ' weiß'} davon nur, was {'hier steht' if x['group'] else 'ihr geschrieben habt'}: {x['state']}"
    for line in x["extra"]:
        t += " " + line.rstrip() + ("" if line.rstrip()[-1:] in ".!?“" else ".")
    for slot in check.asked(query):
        if x["knows"].get(slot):
            t += " " + x["knows"][slot].rstrip(".") + "."
        elif slot in check.unknown(query, x["knows"], x["said"]):
            t += " " + people.fill(check.unknown_text(slot), me["tok"])
    if check.TELL.search(query):
        t += f" {me['name']} will etwas über dich hören: Such dir selbst etwas Bestimmtes aus deinem Leben aus, statt zurückzufragen, was genau."
    if x["own"]:
        t += f" Du schreibst {'jetzt von dir aus in die Gruppe' if x['group'] else me['name'] + ' jetzt von dir aus'}. Anlass: {x['own']} Fang direkt damit an, ohne Begrüßungsfloskel, und erklär nicht, warum du schreibst."
    if x["cue"]:
        t += " " + x["cue"]
    if (w := check.never_told(query, x["told"])):
        t += f" Von „{w}“ hat {me['name']} dir nie etwas erzählt, das kannst du nicht wissen."
    return t + hint + "]"


def samples(card: dict) -> frozenset:
    """Wortfolgen aus den Beispielen der Figur: Der Ton soll abfärben, nicht der Text."""
    return frozenset(r for g in (card.get("beispiele") or {}).values() for ex in g for x in ex if x["wer"] == "du" for r in check.runs("\n".join(x["texte"]), 5))


def leaks(card: dict) -> list[str]:
    """Dinge aus den Beispielen, die im echten Chat nichts zu suchen haben."""
    return card.get("leck") or people.asset("alltag")["leck"]
