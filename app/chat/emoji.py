"""Emojis im Alltags-Chat: welche die Figuren benutzen, wie oft, und die kleinen Reaktionen an einer Nachricht.

Wie oft, entscheidet hier der Zufall, nicht das Sprachmodell: Es ahmt sonst seine letzten Antworten nach und setzt bald hinter jede
Nachricht eins oder nie wieder eins."""
from __future__ import annotations

import json
import random
import re

_ONE = r"[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u25aa-\u25fe\u2600-\u27bf\u2934\u2935\u2b05-\u2b55\u3030\u303d\u3297\u3299\U0001f004-\U0001faff]"
# Ein ganzes Emoji: Flagge, Tastenkappe oder Zeichen mit Hautton und allem, was mit ihm verbunden ist (🤷‍♂️)
MARK = re.compile(rf"[\U0001f1e6-\U0001f1ff]{{2}}|[0-9#*]\ufe0f?\u20e3|{_ONE}(?:[\ufe0f\U0001f3fb-\U0001f3ff])*(?:\u200d{_ONE}(?:[\ufe0f\U0001f3fb-\U0001f3ff])*)*")
TAIL = re.compile(rf"(?:\s*(?:{MARK.pattern}))+\s*$")
# Mehr benutzen die Figuren nicht. Zweideutiges fehlt mit Absicht
KNOWN = frozenset("😂🤣😅😄😁😆😊🙂🙃😉😍🥰😘😎🤓🧐🤔🙄😏😒😴🥱😭😢🥺😔😞😳😱😤😡😠🤬🤯🤷🤦👀👍👎👏🙌🙏💪🤝🤞✌👋👌🫠🫣🫡🤭😬😇🤡💀👻❤💔💕🫶🔥🎉🥳✨☕🍕🍰🍺🍪🌧☀⛄🌙🐶🐱🐈🎂🎁🤗😋😌🤐🤢🤮🤒🤧🥶🙈🙉😐😑😮😲🫤😕☹😩😫🌚🌝🍀🌸🎬🎵📚🚲🏃🛋🍝🥐🍫✅❌❗❓")
SPICY = frozenset("🍆🍑💦👅🌮🍒🥵🔞💋👙🫦")  # als Reaktion nicht möglich
QUICK = ("👍", "❤️", "😂", "😮", "😢", "🙏")  # dieselben sechs wie in den meisten Messengern
LEVELS = ("nie", "selten", "manchmal", "oft")
_VOICE = {"locker": "manchmal", "sprunghaft": "oft", "ordentlich": "selten", "wortkarg": "selten"}
_OFTEN = {"nie": 0.0, "selten": 0.12, "manchmal": 0.35, "oft": 0.65}  # So viele ihrer Antworten dürfen eins haben
_REACT = {"nie": 0.0, "selten": 0.08, "manchmal": 0.22, "oft": 0.4}   # … und bei so vielen darf sie auch reagieren


def base(mark: str) -> str:
    return mark[0]


def fine(mark) -> bool:
    """Ist das genau ein Emoji, mit dem man auf eine Nachricht reagieren kann?"""
    return isinstance(mark, str) and len(mark) <= 16 and MARK.fullmatch(mark) is not None and not SPICY & set(mark)


def level(c, fig: dict) -> str:
    """Wie oft diese Figur Emojis benutzt: aus ihrem Chat (⋮ → Einstellungen), sonst so, wie sie schreibt. Gilt auch in Gruppen."""
    r = c.execute("SELECT ch.settings FROM chat ch JOIN chat_member m ON m.chat = ch.id WHERE ch.kind = 'einzel' AND ch.archived = 0 AND m.person = ? ORDER BY ch.id DESC LIMIT 1", (fig["id"],)).fetchone()
    own = json.loads(r[0]).get("emojis") if r else None
    return own if own in LEVELS else _VOICE.get(fig["card"].get("stimme") or "locker", "manchmal")


def limit(msgs: list[str], most: int) -> list[str]:
    """Höchstens so viele Emojis in einer Antwort, und nur bekannte. Was dann leer ist, fällt weg."""
    left, out = most, []

    def keep(m: re.Match) -> str:
        nonlocal left
        if left < 1 or base(m[0]) not in KNOWN:
            return ""
        left -= 1
        return m[0]
    for t in msgs:
        t = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s{2,}", " ", MARK.sub(keep, t))).strip()
        if t:
            out.append(t)
    return out


def plan(x: dict, seed: int, last: str) -> dict:
    """Für einen Zug: wie viele Emojis höchstens, welche Reaktionen zur Wahl stehen, und was das Sprachmodell dazu liest."""
    lv, rng, rel = x["fig"].get("emojis", "nie"), random.Random(f"{seed}:emoji"), x.get("rel") or {}
    grief, quarrel = bool(x.get("ernst")), bool(rel.get("conflict") and not rel.get("sorry"))
    a, b = rng.random(), rng.random()
    most = 0 if grief or quarrel or a >= _OFTEN[lv] + (0.2 if lv != "nie" and MARK.search(last) else 0) else 2 if lv == "oft" else 1
    react = [] if quarrel or not x["new"] or x.get("own") or x["last_id"] <= x["last_mine"] or b >= _REACT[lv] else ["❤️"] if grief else list(QUICK)
    say = " Passt es zur Stimmung, steht am Ende ein Emoji, das jemand wie du wirklich nimmt." if most else " Diesmal kein Emoji."
    if react:
        say += (f" Unter „reaktion“ kannst du außerdem ein Emoji an die letzte Nachricht von {x['me']['name']} heften, wie im Messenger üblich: nur, wenn sie wirklich lustig, lieb, traurig oder überraschend ist oder ein Daumen als Antwort genügt, sonst „keine“."
                if not grief else f" Unter „reaktion“ kannst du außerdem ein Herz an die letzte Nachricht von {x['me']['name']} heften, wenn es tröstet, sonst „keine“.")
    return {"most": most, "react": react, "say": say}


# ------------------------------------------------------------------ Reaktionen: extra.reaktion = {Nummer der Person: Emoji}
def of(extra: dict) -> dict[int, str]:
    r = extra.get("reaktion")
    return {int(i): e for i, e in r.items() if str(i).isdecimal() and fine(e)} if isinstance(r, dict) else {}


def put(c, mid: int, who: int, mark: str | None):
    """Reaktion setzen oder (None) wegnehmen. Jeder hat an einer Nachricht höchstens eine."""
    r = c.execute("SELECT extra FROM message WHERE id = ? AND deleted IS NULL", (mid,)).fetchone()
    if r is None:
        return
    x = json.loads(r[0])
    now = {str(i): e for i, e in of(x).items() if i != who} | ({str(who): mark} if mark else {})
    x.pop("reaktion", None)
    c.execute("UPDATE message SET extra = ? WHERE id = ?", (json.dumps(x | ({"reaktion": now} if now else {}), ensure_ascii=False), mid))


def lines(m: dict, text: str, me: dict, fig: int, names: dict[int, str]) -> list[str]:
    """Die Reaktionen an dieser Nachricht in Worten, wie das Sprachmodell sie im Verlauf liest."""
    out = []
    for i, e in of(m["extra"]).items():
        who = "Du hast" if i == fig else (me["name"] if i == me["id"] else names.get(i, "Jemand")) + " hat"
        whose = "" if i == fig else "deine " if m["sender"] == fig else ""
        what = f"auf {whose or 'die '}Nachricht „{text[:60]}{' …' if len(text) > 60 else ''}“" if text else "auf dein Foto" if m["sender"] == fig else "auf das Foto"
        out.append(f"({who} {what} mit {e} reagiert.)")
    return out
