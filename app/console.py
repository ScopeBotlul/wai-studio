"""Konsole zur Fehlersuche: WAI Studio startet ohne Konsolenfenster; in den Einstellungen lässt sich eine
Konsole ein- und ausblenden (ohne Neustart). Alle Ausgaben gehen immer auch nach logs/wai.log."""
from __future__ import annotations

import ctypes
import io
import logging
import os
import shutil
import sys
from pathlib import Path

_LOG: Path | None = None
_tee: "Tee | None" = None
MAX_START = 5_000_000   # beim Programmstart: größeres Protokoll → wai.old.log
MAX_RUN = 20_000_000    # während des Laufs: dann kopieren nach wai.old.log und Datei leeren


class Tee(io.TextIOBase):
    """Schreibt in mehrere Ziele (Logdatei + ggf. Konsole); ein fehlerhaftes Ziel stört die anderen nicht.
    In die Logdatei kommen von Zeilen mit „\\r“ (Fortschrittsbalken) nur der letzte Stand."""

    def __init__(self, log, *streams):
        super().__init__()
        self.log = log
        self.streams = [s for s in streams if s is not None]
        self._pend = ""  # angefangene Fortschrittszeile (wird erst beim Zeilenende geschrieben)
        self._n = 0

    @staticmethod
    def _last(line: str) -> str:
        parts = [p for p in line.split("\r") if p.strip()]
        return parts[-1] if parts else ""

    def _to_log(self, s: str):
        lines = (self._pend + s).split("\n")
        rest = lines.pop()
        text = "".join(self._last(ln) + "\n" for ln in lines)
        if "\r" in rest:
            self._pend = "\r" + self._last(rest)
        else:
            text += rest
            self._pend = ""
        if text:
            self.log.write(text)
            self.log.flush()
            self._n += 1
            if self._n >= 500 and text.endswith("\n"):  # nur ab und zu und an einer Zeilengrenze nachsehen
                self._n = 0
                self._rotate()

    def _rotate(self):
        """Protokoll zu groß: nach wai.old.log kopieren und leeren. Umbenennen ginge nicht, solange auch der andere
        WAI-Prozess (Fenster bzw. Server) die Datei offen hat – Kopieren und Kürzen schon."""
        try:
            if os.fstat(self.log.fileno()).st_size > MAX_RUN and _LOG is not None:
                shutil.copyfile(_LOG, _LOG.with_suffix(".old.log"))
                self.log.truncate(0)
                self.log.write("… Protokoll zu groß, ältere Zeilen in wai.old.log\n")
                self.log.flush()
        except Exception:  # noqa: BLE001
            pass

    def write(self, s):
        try:
            self._to_log(s)
        except Exception:  # noqa: BLE001
            pass
        for st in list(self.streams):
            try:
                st.write(s)
                st.flush()
            except Exception:  # noqa: BLE001
                pass
        return len(s)

    def flush(self):
        for st in [self.log, *self.streams]:
            try:
                st.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"


class _NoReset(logging.Filter):
    """asyncio unter Windows meldet jede vom Browser abgebrochene Verbindung (WinError 10054) mit langem
    Traceback – harmlos, nur Lärm im Protokoll."""

    def filter(self, r):
        e = r.exc_info[1] if r.exc_info else None
        return not (isinstance(e, ConnectionResetError) or "10054" in str(r.msg))


def setup(log: Path):
    """Leitet stdout/stderr in Logdatei (+ vorhandene Konsole) um. Vor allen anderen Importen aufrufen."""
    global _LOG, _tee
    _LOG = log
    log.parent.mkdir(exist_ok=True)
    # Nur der erste Prozess räumt auf: Der Server (--child) startet, während das Fenster die Datei offen hat –
    # dort ginge das Umbenennen nicht (WinError 32) und der Server würde gar nicht erst starten.
    if "--child" not in sys.argv:
        try:
            if log.exists() and log.stat().st_size > MAX_START:
                log.replace(log.with_suffix(".old.log"))
        except OSError:
            pass
    f = open(log, "a", encoding="utf-8", buffering=1)
    _tee = Tee(f, sys.__stdout__ if sys.__stdout__ is not None else None)
    sys.stdout = sys.stderr = _tee
    logging.getLogger("asyncio").addFilter(_NoReset())
    # Bei einem harten Absturz (Zugriffsverletzung in torch o. Ä.) die Python-Aufrufe aller Threads ins Protokoll,
    # sonst sieht man nur „Server beendet (Code 3221225477)“ ohne Hinweis, wobei es passiert ist.
    # Nur im Server: Im Fenster-Prozess meldet Windows harmlose, abgefangene Ausnahmen der Fenster-Technik
    # (z. B. 0x8001010d), die sonst als „Windows fatal exception“ im Protokoll stünden.
    if "--child" in sys.argv or "--window" not in sys.argv:
        try:
            import faulthandler
            faulthandler.enable(file=f, all_threads=True)
        except Exception:  # noqa: BLE001
            pass


def tail(n: int = 15) -> list[str]:
    """Letzte Zeilen des Protokolls (für Fehlermeldungen)."""
    try:
        with open(_LOG, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 20000))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except Exception:  # noqa: BLE001
        return []


def _k32():
    k = ctypes.windll.kernel32
    k.GetConsoleWindow.restype = ctypes.c_void_p
    return k


def visible() -> bool:
    if sys.platform != "win32":
        return False
    hwnd = _k32().GetConsoleWindow()
    return bool(hwnd) and bool(ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(hwnd)))


def show(on: bool) -> bool:
    """Konsole ein-/ausblenden. Gibt zurück, ob sie jetzt sichtbar ist."""
    if sys.platform != "win32":
        return False
    k32, u32 = _k32(), ctypes.windll.user32
    hwnd = k32.GetConsoleWindow()
    if not hwnd:
        if not on:
            return False
        k32.AllocConsole()
        k32.SetConsoleOutputCP(65001)
        k32.SetConsoleCtrlHandler(None, True)  # Strg+C in der Konsole beendet das Programm nicht
        k32.SetConsoleTitleW("WAI Studio – Konsole (zur Fehlersuche)")
        hwnd = k32.GetConsoleWindow()
        # Schließen-Kreuz der Konsole entfernen: Es würde das ganze Programm beenden.
        u32.GetSystemMenu.restype = ctypes.c_void_p
        menu = u32.GetSystemMenu(ctypes.c_void_p(hwnd), False)
        if menu:
            u32.DeleteMenu(ctypes.c_void_p(menu), 0xF060, 0)  # SC_CLOSE
        con = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        if _LOG and _LOG.exists():  # damit man sieht, was vorher passiert ist
            con.write("… letzte Zeilen aus " + str(_LOG) + ":\n" + "\n".join(tail(40)) + "\n" + "─" * 60 + "\n")
        if _tee is not None:
            _tee.streams.append(con)
    u32.ShowWindow(ctypes.c_void_p(hwnd), 5 if on else 0)  # SW_SHOW / SW_HIDE
    return on
