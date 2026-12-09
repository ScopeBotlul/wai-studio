"""Konsole zur Fehlersuche: WAI Studio startet ohne Konsolenfenster; in den Einstellungen lässt sich eine
Konsole ein- und ausblenden (ohne Neustart). Alle Ausgaben gehen immer auch nach logs/wai.log."""
from __future__ import annotations

import ctypes
import io
import sys
from pathlib import Path

_LOG: Path | None = None
_tee: "Tee | None" = None


class Tee(io.TextIOBase):
    """Schreibt in mehrere Ziele (Logdatei + ggf. Konsole); ein fehlerhaftes Ziel stört die anderen nicht."""

    def __init__(self, *streams):
        super().__init__()
        self.streams = [s for s in streams if s is not None]

    def write(self, s):
        for st in list(self.streams):
            try:
                st.write(s)
                st.flush()
            except Exception:  # noqa: BLE001
                pass
        return len(s)

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"


def setup(log: Path):
    """Leitet stdout/stderr in Logdatei (+ vorhandene Konsole) um. Vor allen anderen Importen aufrufen."""
    global _LOG, _tee
    _LOG = log
    log.parent.mkdir(exist_ok=True)
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(log.with_suffix(".old.log"))
    f = open(log, "a", encoding="utf-8", buffering=1)
    _tee = Tee(f, sys.__stdout__ if sys.__stdout__ is not None else None)
    sys.stdout = sys.stderr = _tee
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
            tail = _LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            con.write("… letzte Zeilen aus " + str(_LOG) + ":\n" + "\n".join(tail) + "\n" + "─" * 60 + "\n")
        if _tee is not None:
            _tee.streams.append(con)
    u32.ShowWindow(ctypes.c_void_p(hwnd), 5 if on else 0)  # SW_SHOW / SW_HIDE
    return on
