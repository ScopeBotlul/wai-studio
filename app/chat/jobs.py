"""Chat-Aufträge in der Warteschlange der Engine: Platz auf der Grafikkarte schaffen, Modell laden, Aufgabe ausführen.

Ein Auftrag enthält nur Kennungen, nie Text: Alles andere liest die Aufgabe selbst aus der Datenbank."""
from __future__ import annotations

import time

from ..engine import ENGINE, is_chat
from ..jobqueue import HIGH, LOW, NORMAL
from . import llm

HANDLERS: dict = {}   # Art -> Funktion(job, cancelled); trägt sich beim Laden des jeweiligen Moduls ein
FINISHED: dict = {}   # Art -> Funktion(job), sobald der Auftrag endgültig zu Ende ist (auch bei Abbruch in der Schlange)


WORK = {"video": "das Video", "train": "das Training", "load": "das Laden des Bild-Modells"}  # Arbeit außerhalb des Chats, sonst „das Bild“
OWN = {"foto": "das Bild", "einblick": "der Einblick", "figur": "die neue Figur", "vorschau": "die Vorschau", "ruhe": "die Prüfung in Ruhe", "probe": "der Versuch in der Testwelt", "treffen": "die Erinnerung an das Treffen"}


def ahead(jid: str | None) -> str | None:
    """Worauf dieser Auftrag gerade wartet, als ganzer Satz. None: Er läuft schon oder ist gleich dran (auch hinter der Antwort einer anderen Figur)."""
    with ENGINE._lock:
        j, cur = ENGINE.jobs.get(jid), ENGINE._current
        if not j or j["status"] != "wartet" or cur is None or time.time() - j["created"] < 2:
            return None
        p = cur["params"]
        what = OWN.get(p.get("kind")) if is_chat(cur) else WORK.get(p.get("mode"), "das Bild")
    return what and f"Die Antwort kommt, sobald {what} fertig ist."


def submit(kind: str, *, background: bool = False, prio: int | None = None, **ids) -> str:
    if kind not in HANDLERS:
        raise ValueError(f"Unbekannte Chat-Aufgabe: {kind}")
    return ENGINE.submit({"mode": "chat", "kind": kind, **ids}, (LOW if background else HIGH) if prio is None else prio)


def run(engine, job: dict):
    """Vom Arbeits-Thread der Engine, der dabei ENGINE._gpu hält."""
    global _job
    _job = job
    llm.LLM.begin()

    def cancelled() -> bool:
        return bool(job["cancel"] or job.get("yield"))
    try:
        if cancelled():
            raise llm.Interrupted
        try:
            HANDLERS[job["params"]["kind"]](job, cancelled)
        except llm.Died:  # einmal von vorn: Aufgaben speichern erst ganz am Ende etwas
            print("[Chat] Das Sprachmodell ist abgestürzt und wird neu gestartet.")
            if cancelled():
                raise llm.Interrupted from None
            HANDLERS[job["params"]["kind"]](job, cancelled)
    except llm.Interrupted:
        job["yielded"] = True  # macht einem Bild oder einer Antwort Platz und kommt danach wieder dran


def finished(job: dict):
    f = FINISHED.get((job.get("params") or {}).get("kind"))
    if f:
        f(job)


CHECKS: list = []  # Funktionen(srv, job, cancelled), sobald das Modell da ist. llm.Interrupted: Die Aufgabe beginnt noch einmal von vorn
_job: dict | None = None


def load(mid: str, cancelled=None) -> llm.Server:
    """Sprachmodell für eine Aufgabe. In einer eingelesenen Welt liest zuerst der Prüfer mit (export.vet)."""
    srv = _load(mid, cancelled)
    for f in CHECKS:
        f(srv, _job, cancelled)
    return srv


def _load(mid: str, cancelled=None) -> llm.Server:
    """Sprachmodell bereitstellen. Prüft zuerst, ob es überhaupt passt – sonst bliebe das Bild-Modell umsonst weg."""
    srv = llm.LLM
    if srv.alive() and srv.model == mid:
        srv.ensure(mid)
        return srv
    srv.stop()
    from .. import upscaler, video
    llm.plan(mid, llm.vram_room(), 1 << 30 if video._pipe is not None else llm.ram_free())
    if ENGINE.pipe is not None or ENGINE.depth_estimator is not None or ENGINE.controlnets:
        ENGINE._free()
    video.unload()
    upscaler.release()
    # Das Laden bricht nur ab, wenn die Karte für ein Bild gebraucht wird. Sonst braucht der nächste Auftrag dasselbe Modell
    srv.ensure(mid, cancelled and (lambda: cancelled() and ENGINE.q.qsize(NORMAL) > 0))
    if cancelled and cancelled():
        raise llm.Interrupted
    return srv
