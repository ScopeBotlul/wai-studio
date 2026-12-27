"""Der Chat fürs Handy: die Wege aus dem Router „shared“, nur enger, und die Meldungen dazu.

Anmeldung und Erlaubnis prüft mobile.py. Hier kommen zwei Dinge dazu: Testwelten gibt es am Handy nicht, und für Liste, Verlauf und
Suche gelten feste Feldlisten. Bekommt der PC später mehr zu sehen (warum jemand schreibt, was jemand verschweigt), steht das
am Handy nicht von selbst mit drin.

Meldungen nennen nur, wer schreibt oder wie die Gruppe heißt, nie was."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request

from . import api, chats, clock, db, group, people

KINDS = ("alltag", "rollenspiel")
READ = 5.0             # so lange hat man Zeit, die Nachricht am PC oder in der offenen App zu lesen, bevor sie gemeldet wird
AGAIN = (60, 300)      # kam die Meldung nicht durch: nach so vielen Sekunden noch einmal, solange nichts gelesen ist
QUIET = [23, 7]        # Ruhezeit ohne Meldungen, von und bis (volle Stunden); zweimal dieselbe Stunde: keine

_open: dict[str, tuple[str, float]] = {}  # Gerät -> (Chat, der dort offen ist, wann es zuletzt nachgesehen hat)


# ------------------------------------------------------------------ was das Handy zu sehen bekommt
def _f(names: str, **inside) -> dict:
    return dict.fromkeys(names.split()) | inside


_PERSON = _f("id name about picture gone")
_CHAT = _f("key kind mode title about names picture unread at typing", last=_f("text me who"))
_LIST = _f("blocked ready", me=_f("name"), chats=_CHAT)
_MESSAGE = _f("id me who kind text at uuid blocked edited", reply=_f("id text me who"), meet=_f("how title when scene"))
_VIEW = _f("tag same typing seen unread paused undo writer meeting mode group title scene more me", clock=_f("now label lead paused"), options=_f("id label text"), busy=_f("who again"),
           status=_f("state text again"), due=_f("title when early"), meet=_f("home when ended"), versions=_f("id n of"), people=_PERSON, person=_PERSON | _f("start"), messages=_MESSAGE)
_HIT = _f("id text me who when")


def only(d, want: dict):
    """Nur diese Felder, auch in Listen und in dem, was darin steckt."""
    if isinstance(d, list):
        return [only(x, want) for x in d]
    return {k: only(d[k], w) if w else d[k] for k, w in want.items() if k in d} if isinstance(d, dict) else None


def _own(wid: str) -> bool:
    """Eine Welt, die auch am Handy zu sehen ist (keine Testwelt, nicht abgelegt)."""
    info = dict(db.worlds()).get(wid)
    return bool(info) and info["kind"] in KINDS and not info.get("test")


def _there(request: Request):
    k = request.path_params.get("k")
    if k is not None and not _own(k.partition(".")[0]):
        raise HTTPException(404, "Diesen Chat gibt es nicht mehr.")


def chat_list():
    d = api._call(chats.overview)
    d["chats"] = [c for c in d["chats"] if _own(c["world"])]
    d = only(d, _LIST)
    return d | {"unread": sum(c["unread"] for c in d["chats"])}


def chat_view(request: Request, k: str, tag: str = "", before: int | None = None, around: int | None = None, since: int | None = None):
    from .. import mobile
    v = only(api._call(chats.view, k, tag, before, around, since), _VIEW)
    _open[mobile.device(request)] = (k, clock.real())
    return v


def chat_search(k: str, q: str = ""):
    return only(api._call(chats.search, k, q), _HIT)


_INSTEAD = {api.chat_overview: chat_list, api.chat_view: chat_view, api.chat_search: chat_search}
router = APIRouter()
for _r in api.shared.routes:
    router.add_api_route(_r.path, _INSTEAD.get(_r.endpoint, _r.endpoint), methods=sorted(_r.methods), dependencies=[Depends(_there)])


# ------------------------------------------------------------------ Meldungen
def wishes(body: dict, old: dict) -> dict:
    """Was dieses Gerät über Meldungen aus dem Chat wissen will. Fehlt eine Angabe, bleibt es, wie es war."""
    q = body.get("quiet")
    ok = isinstance(q, list) and len(q) == 2 and all(type(h) is int and 0 <= h <= 23 for h in q)
    return {"chat": body["chat"] if isinstance(body.get("chat"), bool) else old.get("chat") is True, "quiet": q if ok else old.get("quiet") or QUIET}


def _silent(sub: dict, t: float) -> bool:
    (a, b), h = sub.get("quiet") or QUIET, clock.local(t).hour
    return a <= h < b if a <= b else h >= a or h < b


def _headline(w: db.World, chat: int) -> str | None:
    """Text der Meldung, ohne Inhalt. None: Es ist nichts (mehr) ungelesen."""
    now = clock.real()
    with w.read() as c:
        me, ch = people.me(c)["id"], c.execute("SELECT kind, title FROM chat WHERE id = ?", (chat,)).fetchone()
        if ch is None or not chats._unread(c, chat, me, now):
            return None
        names = [people.figure(c, i)["name"].split()[0] for i in people.members(c, chat)]
    if ch["kind"] == "gruppe":
        return f"Neues in „{ch['title']}“" if ch["title"] else f"Neues in der Gruppe mit {group.listing(names)}"
    return f"{names[0]} hat dir geschrieben"


def announce(w: db.World, chat: int, shown: float):
    """Neue Nachricht (zu sehen seit shown) auf die Handys melden, die das wollen. Läuft in einem eigenen Thread.
    Nicht, wenn sie inzwischen gelesen ist oder der Chat dort gerade offen ist."""
    from .. import mobile
    if not _own(w.id):
        return
    k, left, wait = chats.key(w.id, chat), None, max(0.0, shown + READ - clock.real())
    for more in (*AGAIN, None):
        time.sleep(wait)
        now = clock.real()
        subs = {s: v for s, v in mobile._subs().items() if v.get("chat") and (left is None or s in left)} if mobile._allowed()["chat"] else {}
        # Wer seitdem in diesem Chat nachgesehen hat, hat die Nachricht schon auf dem Bildschirm
        left = [s for s, v in subs.items() if not _silent(v, now) and not (_open.get(s, ("", 0))[0] == k and _open[s][1] >= shown)]
        text = _headline(w, chat) if left else None
        if text is None:
            return
        left = [s for s in left if mobile._push([s], text, "", f"chat-{k}", chat=k)]
        if not left or more is None:
            return
        wait = more
