"""Benachrichtigung (Meldung + Ton), wenn Bilder, Videos, Training oder Downloads fertig sind.

Aufträge direkt hintereinander (Endlos, „Vorschau für alle“, Comic-Seiten) werden zu EINER Meldung zusammengefasst:
gemeldet wird erst, wenn ein paar Sekunden lang nichts Neues mehr kommt."""
from __future__ import annotations

import io
import math
import os
import struct
import subprocess
import sys
import threading
import time
import wave

from .config import ROOT, load_config

DEFAULTS = {"on": True, "popup": True, "sound": "ping", "volume": 60, "background_only": True, "min_seconds": 20,
            "images": True, "video": True, "train": True, "download": True, "errors": True, "chat": True}
SOUNDS = ("off", "ping", "glocke", "melodie")
QUIET = 4.0  # so lange muss Ruhe sein, bevor eine Reihe als fertig gilt
TITLE = "WAI Studio"


def settings(cfg: dict | None = None) -> dict:
    n = (cfg or load_config()).get("notify")
    return clean({**DEFAULTS, **(n if isinstance(n, dict) else {})})


def clean(n: dict) -> dict:
    """Nur bekannte Werte im erlaubten Bereich."""
    out = {}
    for k, d in DEFAULTS.items():
        v = n.get(k, d)
        if isinstance(d, bool):
            out[k] = v if isinstance(v, bool) else d
        elif k == "sound":
            out[k] = v if v in SOUNDS else d
        else:
            try:
                out[k] = max(0, min(100 if k == "volume" else 3600, int(v)))
            except (TypeError, ValueError, OverflowError):
                out[k] = d
    return out


# ------------------------------------------------------------------ Sammeln
class _Group:
    def __init__(self, busy):
        self._busy = busy  # läuft oder wartet noch etwas?
        self._lock = threading.Lock()
        self._items: list[tuple[str, int, str]] = []  # (Art, Anzahl, Text)
        self._start = self._end = 0.0
        self._watching = False

    def add(self, kind: str, count: int, text: str, started: float):
        with self._lock:
            if not self._items:
                self._start = started
            self._items.append((kind, count, text))
            self._end = time.time()
            if self._watching:
                return
            self._watching = True
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while True:
            time.sleep(0.5)
            try:
                busy = self._busy()
            except Exception:  # noqa: BLE001
                busy = False
            with self._lock:
                if busy or time.time() - self._end < QUIET:
                    continue
                items, secs = self._items, self._end - self._start
                self._items, self._watching = [], False
            break
        try:
            _report(items, secs)
        except Exception as e:  # noqa: BLE001
            print("Benachrichtigung:", e)


def _jobs_busy() -> bool:
    from .engine import ENGINE, is_chat
    with ENGINE._lock:
        return any(j.get("status") == "läuft" or (j.get("status") == "wartet" and not j.get("cancel"))
                   for j in ENGINE.jobs.values() if not is_chat(j))


def _downloads_busy() -> bool:
    from . import downloads, video
    from .chat import packages
    return downloads.active() or packages.active() or any(d.get("status") in ("startet", "lädt") for d in list(video._dl.values()))


_jobs, _loads = _Group(_jobs_busy), _Group(_downloads_busy)


def job_done(job: dict, started: float):
    """Vom Arbeits-Thread der Engine nach jedem Auftrag. Abgebrochenes und reines Modell-Laden zählt nicht."""
    p = job.get("params") or {}
    mode = p.get("mode")
    if mode in ("load", "chat"):  # der Chat meldet sich selbst
        return
    if p.get("_remote"):  # vom Handy gestartet: dort melden, am PC wartet niemand darauf
        from . import mobile
        return mobile.job_finished(job, started)
    kind = mode if mode in ("video", "train") else "preview" if p.get("lora_preview") else "images"
    if job.get("status") == "fehler":
        _jobs.add("error", 1, str(job.get("error") or "Unbekannter Fehler"), started)
    elif job.get("status") == "fertig":
        _jobs.add(kind, len(job.get("images") or []) or 1, str(p.get("name") or ""), started)


def download_done(name: str, started: float, error: str | None = None):
    _loads.add("error" if error else "download", 1, f"{name}: {error}" if error else name, started)


# ------------------------------------------------------------------ Melden
def _duration(s: float) -> str:
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


def message(items: list, secs: float, s: dict) -> tuple[str, str] | None:
    """(Titel, Text) – oder None, wenn nach den Einstellungen nichts zu melden ist."""
    on = {"images": s["images"], "preview": s["images"], "video": s["video"], "train": s["train"],
          "download": s["download"], "error": s["errors"]}
    n: dict[str, int] = {}
    for kind, count, _ in items:
        if on.get(kind):
            n[kind] = n.get(kind, 0) + count
    if not n or not s["on"] or (secs < s["min_seconds"] and "error" not in n):
        return None
    names = {"images": ("Bild", "Bilder"), "preview": ("Vorschaubild", "Vorschaubilder"), "video": ("Video", "Videos"),
             "train": ("LoRA-Training", "LoRA-Trainings"), "download": ("Download", "Downloads")}
    done = [f"{c} {names[k][c != 1]}" if c != 1 or k != "train" else names[k][0] for k, c in n.items() if k != "error"]
    text = [", ".join(done) + f" in {_duration(secs)}"] if done else []
    if n.keys() & {"download", "train"} and len(items) == 1 and items[0][2]:
        text.append(items[0][2])
    if "error" in n:
        first = next(t for k, _, t in items if k == "error").strip().splitlines()[0]
        text.append(f"{n['error']} Fehler: {first[:160]}")
    return ("Fertig" if "error" not in n else "Fertig, mit Fehlern" if done else "Fehlgeschlagen", "\n".join(text))


def _report(items: list, secs: float):
    s = settings()
    m = message(items, secs, s)
    if m and not (s["background_only"] and in_front()):
        show(*m, s)
    m = message(items, secs, {**s, "on": True})  # fürs Handy zählen „Wofür“ und „Ab welcher Dauer“, nicht der Schalter am PC
    if m:
        from . import mobile
        mobile.pc_finished(*m)


def chat(names: list[str], group: bool = False):
    """Neue Nachricht im Charakter-Chat: nur, wer schreibt, nie was."""
    who = " und ".join(names) if len(names) < 3 else f"{names[0]} und {len(names) - 1} andere"
    s = settings()
    if s["on"] and s["chat"] and not (s["background_only"] and in_front()):
        show(f"{who} {'hat' if len(names) == 1 else 'haben'} {'in der Gruppe' if group else 'dir'} geschrieben", "WAI Studio → Chat", s)


def show(title: str, text: str, s: dict):
    if s["popup"]:
        popup(title, text)
    if s["sound"] != "off" and s["volume"]:
        play(s["sound"], s["volume"])


def in_front() -> bool:
    """Ist WAI Studio (eigenes Fenster oder Browser-Tab) gerade das vorderste Fenster?"""
    if sys.platform != "win32":
        return False
    import ctypes
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    buf = ctypes.create_unicode_buffer(300)
    u.GetWindowTextW(u.GetForegroundWindow(), buf, 300)
    return buf.value.startswith(TITLE)


# Titel und Text kommen über Umgebungsvariablen, nie in den Befehl selbst (Fehlertexte und Dateinamen sind fremder Text)
_PS = """
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:WAI_N_TITLE))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:WAI_N_TEXT))
$a = $x.CreateElement('audio'); $a.SetAttribute('silent', 'true'); [void]$x.DocumentElement.AppendChild($a)
$n = New-Object Windows.UI.Notifications.ToastNotification $x
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('WAIStudio.App').Show($n)
"""


def _register_app():
    """Name und Symbol für die Windows-Meldung (sonst zeigt Windows sie gar nicht an) – nur für diesen Benutzer."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AppUserModelId\WAIStudio.App") as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, TITLE)
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(ROOT / "web" / "icon.png"))


def popup(title: str, text: str) -> str | None:
    """Meldung des Betriebssystems. Rückgabe: Fehlertext oder None."""
    env = {**os.environ, "WAI_N_TITLE": title, "WAI_N_TEXT": text}
    try:
        if sys.platform == "win32":
            import base64
            _register_app()
            cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                   base64.b64encode(_PS.encode("utf-16-le")).decode()]
        elif sys.platform == "darwin":
            cmd = ["osascript", "-e", 'display notification (system attribute "WAI_N_TEXT") with title "WAI Studio" '
                                      'subtitle (system attribute "WAI_N_TITLE")']
        else:
            cmd = ["notify-send", "--", f"{TITLE}: {title}", text]
        r = subprocess.run(cmd, env=env, capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        err = r.stderr.decode("utf-8", "replace").strip()[:300] if r.returncode else None
    except Exception as e:  # noqa: BLE001
        err = str(e)
    if err:
        print("Meldung nicht angezeigt:", err)
    return err


# ------------------------------------------------------------------ Ton
_NOTES = {"ping": [(0, 1175, .5)], "glocke": [(0, 659, 1.4), (0, 1318, .9)],
          "melodie": [(0, 784, .35), (.14, 988, .35), (.28, 1318, .7)]}  # (Beginn s, Hz, Ausklang s)


def tone(name: str, volume: int) -> bytes:
    """Kurzer Klang als WAV – berechnet, damit keine Tondateien mitgeliefert werden müssen."""
    rate, notes = 44100, _NOTES[name]
    total = int(rate * max(a + d for a, _, d in notes))
    buf = [0.0] * total
    for a, hz, d in notes:
        first = int(a * rate)
        for i in range(min(int(d * rate), total - first)):
            t = i / rate
            env = min(1, t / .005) * math.exp(-5 * t / d) * min(1, (d - t) / .02)
            buf[first + i] += env * (math.sin(2 * math.pi * hz * t) + .25 * math.sin(4 * math.pi * hz * t))
    peak = max(map(abs, buf)) or 1
    amp = 32767 * .8 * (volume / 100) ** 1.5 / peak  # gehörrichtig: halber Regler ≈ halb so laut
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{total}h", *(int(v * amp) for v in buf)))
    return out.getvalue()


def play(name: str, volume: int):
    try:
        data = tone(name, volume)
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(data, winsound.SND_MEMORY)
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "ton.wav")
            with open(f, "wb") as h:
                h.write(data)
            subprocess.run(["afplay" if sys.platform == "darwin" else "aplay", f], capture_output=True, timeout=15)
    except Exception as e:  # noqa: BLE001
        print("Ton nicht abgespielt:", e)
