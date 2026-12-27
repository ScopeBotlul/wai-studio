"""Schnittstelle des Chats. „shared“ bekommt auch das Handy, „pc“ nur der PC."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import packages

shared = APIRouter(prefix="/api/chat")
pc = APIRouter(prefix="/api/chat")


def _call(f, *a):
    try:
        return f(*a)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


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
