"""Schnittstelle des Chats. „shared“ bekommt auch das Handy (dort mit festen Feldlisten, siehe phone.py), „pc“ nur der PC."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse

from . import chats, export, group, insight, lab, maker, meet, packages, people, photo, preview, reflect, roles, shape

shared = APIRouter(prefix="/api/chat")
pc = APIRouter(prefix="/api/chat")


def _call(f, *a):
    try:
        return f(*a)
    except KeyError as e:
        raise HTTPException(404, "Diesen Chat gibt es nicht mehr.") from e
    except OverflowError as e:  # größer, als die Datenbank zählen kann
        raise HTTPException(400, "Diese Nummer gibt es nicht.") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except (OSError, sqlite3.Error) as e:
        print("[Chat]", type(e).__name__, e)
        raise HTTPException(409, "Eine Datei ließ sich nicht lesen oder schreiben. Ist das Laufwerk voll, oder hält ein anderes Programm sie fest?") from e


def _number(body: dict, key: str) -> int:
    if not isinstance(body.get(key), int) or isinstance(body[key], bool):
        raise HTTPException(400, "Nummer fehlt")
    return body[key]


# ------------------------------------------------------------------ Chats (PC und Handy)
@shared.get("")
def chat_overview():
    return _call(chats.overview)


@shared.get("/c/{k}")
def chat_view(k: str, tag: str = "", before: int | None = None, around: int | None = None, since: int | None = None):
    return _call(chats.view, k, tag, before, around, since)


@shared.post("/c/{k}/send")
def chat_send(k: str, body: dict = Body(...)):
    reply = body.get("reply")
    return _call(chats.send, k, body.get("text", ""), body.get("uuid", ""), reply if isinstance(reply, int) else None)


@shared.post("/c/{k}/react")
def chat_react(k: str, body: dict = Body(...)):
    """Emoji an einer Nachricht (id): mark setzt es, ohne mark verschwindet es."""
    if not isinstance(body.get("id"), int):
        raise HTTPException(400, "Nummer fehlt")
    _call(chats.react, k, body["id"], body["mark"] if body.get("mark") else None)
    return {"ok": True}


@shared.post("/c/{k}/typing")
def chat_typing(k: str):
    _call(chats.typing, k)
    return {"ok": True}


@shared.post("/c/{k}/seen")
def chat_seen(k: str, body: dict = Body(...)):
    if not isinstance(body.get("id"), int):
        raise HTTPException(400, "Nummer fehlt")
    _call(chats.seen, k, body["id"])
    return {"ok": True}


@shared.post("/c/{k}/helped")
def chat_helped(k: str):
    _call(chats.helped, k)
    return {"ok": True}


@shared.post("/c/{k}/first")
def chat_first(k: str):
    _call(chats.ask_first, k)
    return {"ok": True}


@shared.post("/c/{k}/retry")
def chat_retry(k: str):
    _call(chats.retry, k)
    return {"ok": True}


@shared.post("/c/{k}/skip")
def chat_skip(k: str):
    _call(chats.skip, k)
    return {"ok": True}


@shared.get("/c/{k}/search")
def chat_search(k: str, q: str = ""):
    return _call(chats.search, k, q)


@shared.post("/c/{k}/remove")
def chat_remove(k: str, body: dict = Body(...)):
    ids = body.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise HTTPException(400, "Nummern fehlen")
    return {"removed": _call(chats.remove, k, ids)}


@shared.post("/c/{k}/undo")
def chat_undo(k: str):
    return {"back": _call(chats.undo, k)}


@shared.post("/c/{k}/jump")
def chat_jump(k: str, body: dict = Body(...)):
    return {"text": _call(chats.jump, k, str(body.get("option", "")))}


@shared.post("/c/{k}/options")
def chat_options(k: str, body: dict = Body(...)):
    """Wie oft sie von sich aus schreibt (initiative), Kontakt pausieren (pause), wie oft mit Emojis (emojis)."""
    a, b, e = body.get("initiative"), body.get("pause"), body.get("emojis")
    _call(chats.set_options, k, a if isinstance(a, str) else None, b if isinstance(b, bool) else None, e if isinstance(e, str) else None)
    return {"ok": True}


# ------------------------------------------------------------------ Rollenspiel
@pc.get("/roles")
def role_cast():
    return _call(roles.cast)


@pc.post("/roles/start")
def role_start(body: dict = Body(...)):
    figures = body.get("figures")
    if not isinstance(figures, list):
        raise HTTPException(400, "Figuren fehlen")
    if chats.blocked or not packages.ready():
        raise HTTPException(409, chats.blocked or "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    return {"key": _call(roles.start, figures, body.get("scene", ""), str(body.get("length", "mittel")), body.get("role", ""), body.get("title", ""))}


@shared.post("/c/{k}/on")
def role_on(k: str, body: dict = Body(...)):
    """Weiterschreiben lassen: who (diese Figur) und n (so viele Beiträge)."""
    who, n = body.get("who"), body.get("n", 1)
    _call(roles.go_on, k, who if isinstance(who, int) else None, n if isinstance(n, int) else 1)
    return {"ok": True}


# ------------------------------------------------------------------ Treffen
@shared.post("/c/{k}/meet")
def meet_decide(k: str, body: dict = Body(...)):
    """Fällige Verabredung: how = szene, erzählt (mit text) oder ausfall."""
    if chats.blocked or not packages.ready():
        raise HTTPException(409, chats.blocked or "Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
    return {"key": _call(meet.decide, k, str(body.get("how", "")), body.get("text", ""))}


@shared.post("/c/{k}/meet/end")
def meet_end(k: str):
    return {"key": _call(meet.end, k)}


@shared.post("/c/{k}/meet/cancel")
def meet_cancel(k: str):
    """Szene verwerfen, die Verabredung bleibt offen."""
    return {"key": _call(meet.cancel, k)}


# ------------------------------------------------------------------ Gruppen und neue Bekannte im Alltag
@pc.get("/people")
def group_choice():
    return _call(group.choice)


@pc.post("/people/{pid}")
def group_join(pid: int):
    """Jemand aus dem Umfeld schreibt ab jetzt selbst mit."""
    return {"key": _call(group.join, pid)}


@pc.post("/groups")
def group_create(body: dict = Body(...)):
    ids = body.get("people")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise HTTPException(400, "Figuren fehlen")
    return {"key": _call(group.create, ids, body.get("title", ""))}


@pc.post("/c/{k}/group")
def group_change(k: str, body: dict = Body(...)):
    """Umbenennen (title), jemanden dazuholen (add) oder herausnehmen (remove)."""
    title, add, remove = body.get("title"), body.get("add"), body.get("remove")
    _call(group.change, k, title if isinstance(title, str) else None, add if isinstance(add, int) else None, remove if isinstance(remove, int) else None)
    return {"ok": True}


@shared.post("/c/{k}/watch")
def group_watch(k: str, body: dict = Body(...)):
    """Zusehen: who (diese Figur), n (so viele Nachrichten), topic (worum es gehen soll)."""
    who, n = body.get("who"), body.get("n", 1)
    _call(group.go_on, k, who if isinstance(who, int) else None, n if isinstance(n, int) else 1, str(body.get("topic") or ""))
    return {"ok": True}


@shared.post("/c/{k}/again")
def role_again(k: str):
    _call(roles.again, k)
    return {"ok": True}


@shared.post("/c/{k}/version")
def role_version(k: str, body: dict = Body(...)):
    _call(roles.version, k, _number(body, "id"), _number(body, "n"))
    return {"ok": True}


@pc.post("/c/{k}/edit")
def role_edit(k: str, body: dict = Body(...)):
    _call(roles.edit, k, _number(body, "id"), body.get("text", ""))
    return {"ok": True}


@pc.post("/c/{k}/rewind")
def role_rewind(k: str, body: dict = Body(...)):
    return {"removed": _call(roles.rewind, k, _number(body, "id"))}


@pc.post("/c/{k}/story")
def role_story(k: str, body: dict = Body(...)):
    _call(roles.story, k, body.get("scene"), body.get("length"), body.get("role"), body.get("title"))
    return {"ok": True}


@pc.delete("/c/{k}")
def role_drop(k: str):
    return {"ok": True, "done": _call(roles.drop, k)}


# ------------------------------------------------------------------ Bilder: ansehen (auch am Handy), malen lassen (nur PC)
_PRIVATE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}  # Gelöschtes soll auch nicht im Browser liegen bleiben


@shared.get("/pic/{wid}/{mid}")
def picture(wid: str, mid: int):
    return FileResponse(_call(photo.file, wid, mid), media_type="image/jpeg", headers=_PRIVATE)


@shared.get("/pic/{wid}/{mid}/klein")
def picture_small(wid: str, mid: int):
    return FileResponse(_call(photo.file, wid, mid, True), media_type="image/jpeg", headers=_PRIVATE)


@pc.get("/faces/{wid}/{pid}")
def face_state(wid: str, pid: int):
    """Profilbild: das jetzige, die Vorschläge und wie weit das Malen ist."""
    return _call(photo.faces, wid, pid)


@pc.post("/faces/{wid}/{pid}")
def face_propose(wid: str, pid: int):
    _call(photo.propose, wid, pid)
    return {"ok": True}


@pc.post("/faces/{wid}/{pid}/choose")
def face_choose(wid: str, pid: int, body: dict = Body(...)):
    """id: dieses Bild nehmen; ohne: wieder der Buchstabe."""
    _call(photo.choose, wid, pid, None if body.get("id") is None else _number(body, "id"))
    return {"ok": True}


@pc.post("/faces/{wid}/{pid}/style")
def face_style(wid: str, pid: int, body: dict = Body(...)):
    """style: „foto“ oder „anime“. Gilt für alle künftigen Bilder dieser Figur."""
    _call(photo.set_style, wid, pid, body.get("style"))
    return {"ok": True}


@pc.delete("/faces/{wid}/{pid}")
def face_stop(wid: str, pid: int):
    _call(photo.unpropose, wid, pid)
    return {"ok": True}


@pc.post("/c/{k}/scene")
def scene_picture(k: str, body: dict = Body(...)):
    """Bild zur Szene malen, auch noch einmal."""
    _call(photo.draw, k, _number(body, "id"))
    return {"ok": True}


@pc.post("/c/{k}/scene/remove")
def scene_picture_remove(k: str, body: dict = Body(...)):
    _call(photo.undraw, k, _number(body, "id"))
    return {"ok": True}


@pc.post("/c/{k}/photo/cancel")
def photo_cancel(k: str):
    _call(photo.cancel, k)
    return {"ok": True}


@pc.post("/c/{k}/photo/auto")
def photo_auto(k: str, body: dict = Body(...)):
    """Darf die Figur von sich aus Fotos schicken?"""
    _call(photo.set_auto, k, body.get("on") is True)
    return {"ok": True}


# ------------------------------------------------------------------ einrichten, von vorn beginnen (nur PC)
@pc.post("/setup")
def chat_setup(body: dict = Body(...)):
    if chats.blocked or packages.blocked():
        raise HTTPException(409, chats.blocked or packages.blocked())
    _call(people.begin, body.get("name", ""), body.get("pron", ""), body.get("adult"))
    return {"ok": True}


@pc.post("/when")
def chat_when(body: dict = Body(...)):
    _call(chats.set_when, str(body.get("when", "")))
    return {"ok": True}


@pc.post("/worlds/{wid}/restart")
def chat_restart(wid: str, body: dict = Body(...)):
    """Alte Welt ablegen oder (forever) endgültig löschen."""
    return {"ok": True, "done": _call(chats.restart, wid, body.get("forever") is True)}


@pc.post("/worlds/{wid}/note")
def chat_note(wid: str):
    _call(chats.dismiss_note, wid)
    return {"ok": True}


# ------------------------------------------------------------------ Testwelt (nur PC)
@pc.get("/all")
def chat_all():
    """Wie die Übersicht, dazu die Testwelten."""
    return _call(chats.overview, True)


@pc.post("/lab")
def lab_create():
    return _call(lab.create)


@pc.delete("/lab/{wid}")
def lab_delete(wid: str):
    return {"ok": True, "done": _call(lab.delete, wid)}


@pc.get("/lab/{k}/again/{mid}")
def lab_answers(k: str, mid: int):
    return _call(lab.answers, k, mid)


@pc.post("/lab/{k}/again/{mid}")
def lab_again(k: str, mid: int):
    """Diese eigene Nachricht noch einmal beantworten lassen. Fertig ist es, wenn GET „fertig“ meldet."""
    _call(lab.again, k, mid)
    return {"ok": True}


@pc.delete("/lab/{k}/again")
def lab_stop(k: str):
    lab.stop(k)
    return {"ok": True}


# ------------------------------------------------------------------ Welten: benutzen, sichern, mitnehmen, einlesen (nur PC)
@pc.get("/worlds")
def world_list():
    return {"worlds": _call(export.worlds)}


@pc.post("/worlds/{wid}/use")
def world_use(wid: str):
    _call(export.use, wid)
    return {"ok": True}


@pc.delete("/worlds/{wid}")
def world_delete(wid: str):
    return {"ok": True, "done": _call(export.delete, wid)}


@pc.get("/worlds/{wid}/backups")
def world_backups(wid: str):
    return {"backups": _call(export.backups, wid)}


@pc.post("/worlds/{wid}/backup")
def world_backup(wid: str):
    return {"backups": _call(export.backup, wid)}


@pc.post("/worlds/{wid}/restore")
def world_restore(wid: str, body: dict = Body(...)):
    _call(export.restore, wid, str(body.get("name", "")))
    return {"ok": True}


@pc.post("/worlds/{wid}/export")
def world_export(wid: str):
    return _call(export.save, wid)


@pc.post("/c/{k}/export")
def chat_export(k: str):
    return _call(export.save_text, k)


@pc.post("/import")
async def world_import(request: Request, adult: bool = False):
    """ZIP einer Welt als Rohdaten. Sie landet in der Ablage, benutzt wird sie erst mit /use."""
    from starlette.concurrency import run_in_threadpool
    if chats.blocked:
        raise HTTPException(409, chats.blocked)
    file = await run_in_threadpool(_call, export.incoming)
    size, buf = 0, bytearray()
    try:
        with open(file, "xb") as f:
            async for part in request.stream():
                size += len(part)
                if size > export.MAX_ZIP:
                    raise HTTPException(400, "Die Datei ist zu groß.")
                buf += part
                if len(buf) >= 4 << 20:
                    await run_in_threadpool(f.write, bytes(buf))
                    buf.clear()
            f.write(bytes(buf))
        return await run_in_threadpool(_call, export.take, file, adult)
    except OSError as e:
        raise HTTPException(409, "Die Datei konnte nicht gespeichert werden. Ist das Laufwerk voll?") from e
    finally:
        file.unlink(missing_ok=True)


# ------------------------------------------------------------------ eigene Figuren (nur PC). kind = alltag oder rollenspiel
@pc.post("/figures/{kind}/draft")
def figure_draft(kind: str, body: dict = Body(...)):
    """Aus einer Beschreibung (idea) ein ausgefülltes Formular machen. Fertig ist es unter /figures/work/{id}."""
    return {"id": _call(maker.draft, kind, body.get("idea", ""), body.get("style"))}


@pc.post("/figures/{kind}/file")
def figure_file(kind: str, body: dict = Body(...)):
    """Formular für die Datei zum Weitergeben (out): ohne den Namen des Nutzers. Ohne out: eingelesen, mit dem eigenen Namen."""
    return {"form": _call(maker.for_file, kind, body.get("form"), body.get("out") is True)}


@pc.post("/figures/{kind}/export")
def figure_export(kind: str, body: dict = Body(...)):
    """Das Formular als Datei in den Downloads-Ordner."""
    return _call(export.save_figure, kind, body.get("form"))


@pc.get("/figures/looks")
def figure_looks():
    """Die Auswahl für das Aussehen: Haare, Augen, Körperbau und so weiter."""
    return shape.options()


@pc.get("/figures/work/{key}")
def figure_work(key: str):
    return _call(maker.state, key)


@pc.delete("/figures/work/{key}")
def figure_stop(key: str):
    _call(maker.cancel, key)
    return {"ok": True}


@pc.post("/figures/{kind}/preview")
def figure_preview(kind: str, body: dict = Body(...)):
    """Ein Bild aus dem noch nicht gespeicherten Formular malen. Fertig ist es unter /figures/preview/{id}, und nur dort: Gespeichert wird es nicht."""
    return {"id": _call(preview.start, kind, body.get("form"))}


@pc.get("/figures/preview/{key}")
def figure_preview_state(key: str):
    return _call(preview.state, key)


@pc.delete("/figures/preview/{key}")
def figure_preview_stop(key: str):
    _call(preview.cancel, key)
    return {"ok": True}


@pc.get("/figures/{kind}/{ref}")
def figure_form(kind: str, ref: str):
    return _call(maker.get, kind, ref)


@pc.post("/figures/{kind}")
def figure_save(kind: str, body: dict = Body(...)):
    """Neue Figur (form) oder Änderung (dazu id). Der Prüfer liest erst mit, fertig ist es unter /figures/work/{id}."""
    pid = body.get("id")
    return {"id": _call(maker.save, kind, body.get("form"), pid if isinstance(pid, int) and not isinstance(pid, bool) else None)}


@pc.delete("/figures/{kind}/{pid}")
def figure_remove(kind: str, pid: int):
    return {"ok": True, "done": _call(maker.remove, kind, pid)}


# ------------------------------------------------------------------ Einblick in eine Alltagsfigur (nur PC). Lesen ändert nichts
@pc.get("/c/{k}/insight")
def insight_view(k: str, person: int | None = None):
    return _call(insight.view, k, person)


@pc.get("/c/{k}/insight/card/{ref}")
def insight_card(k: str, ref: str, person: int | None = None):
    """Eine einzelne verdeckte Karte. In insight_view steht nur, dass es sie gibt."""
    return _call(insight.card, k, ref, person)


@pc.post("/c/{k}/insight/diary")
def insight_diary(k: str, body: dict = Body(...)):
    """Tagebucheintrag schreiben lassen. Fertig ist er unter /insight/work/{id}."""
    return {"id": _call(insight.diary, k, _number(body, "person"))}


@pc.post("/c/{k}/insight/change")
def insight_change(k: str, body: dict = Body(...)):
    """Eingreifen. Beim Berichtigen liest erst der Prüfer mit, dann kommt eine Kennung für /insight/work/{id} zurück."""
    ref = None if body.get("what") == "streit" else _number(body, "id")
    return {"ok": True, "work": _call(insight.change, k, str(body.get("what", "")), ref, body.get("text", ""), _number(body, "person"))}


@pc.get("/insight/work/{key}")
def insight_work(key: str):
    return _call(insight.state, key)


@pc.delete("/insight/work/{key}")
def insight_stop(key: str):
    _call(insight.cancel, key)
    return {"ok": True}


# ------------------------------------------------------------------ in Ruhe prüfen (nur PC)
@pc.post("/c/{k}/reflect")
def reflect_start(k: str, body: dict = Body(...)):
    """Markierte Nachrichten (ids) unparteiisch ansehen lassen. Fertig ist es unter /reflect/{id}."""
    ids = body.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise HTTPException(400, "Nummern fehlen")
    return {"id": _call(reflect.start, k, ids)}


@pc.get("/reflect/{key}")
def reflect_state(key: str):
    return _call(reflect.state, key)


@pc.delete("/reflect/{key}")
def reflect_stop(key: str):
    """Abbrechen oder schließen: Das Ergebnis wird vergessen."""
    _call(reflect.cancel, key)
    return {"ok": True}


@pc.post("/reflect/{key}/wish")
def reflect_wish(key: str):
    """„So hätte ich es mir gewünscht“: als Hinweis zum Ton merken."""
    _call(reflect.wish, key)
    return {"ok": True}


@pc.get("/c/{k}/tone")
def tone_list(k: str):
    return _call(reflect.listed, k)


@pc.delete("/c/{k}/tone/{tid}")
def tone_forget(k: str, tid: int):
    _call(reflect.forget, k, tid)
    return {"ok": True}


# ------------------------------------------------------------------ Update-Center → Chat
@pc.get("/packages")
def package_status():
    return packages.status()


@pc.post("/packages/{pid}/download")
def package_download(pid: str):
    _call(packages.download, pid)
    return {"ok": True}


@pc.post("/packages/{pid}/cancel")
def package_cancel(pid: str):
    packages.cancel(pid)
    return {"ok": True}


@pc.delete("/packages/zips")
def package_zips():
    packages.delete_zips()
    return {"ok": True}


@pc.delete("/packages/{pid}")
def package_delete(pid: str):
    """Laufzeit oder Modell löschen. Ist es geladen, geht es vorher von der Karte."""
    from ..engine import ENGINE
    from .llm import LLM
    if pid not in packages.PACKAGES:
        raise HTTPException(404)
    if not ENGINE._gpu.acquire(timeout=3):
        raise HTTPException(409, "Die Grafikkarte ist gerade beschäftigt. Bitte gleich noch einmal versuchen.")
    try:
        if LLM.alive() and (pid == "runtime" or LLM.model == pid):
            LLM.stop()
        _call(packages.delete, pid)
    finally:
        ENGINE._gpu.release()
    return {"ok": True}
