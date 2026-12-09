"""Startet WAI Studio. Optionen: --port 7860  --window (eigenes Fenster via pywebview)  --no-browser"""
import os
import sys
from pathlib import Path

# PyTorch für Windows hat eine eigene Speicherverwaltung (mimalloc) eingebaut, die freigegebenen Arbeitsspeicher
# sonst für später behält: nach dem Laden eines Modells blieben so mehrere GB belegt, obwohl die Gewichte längst auf
# der Grafikkarte liegen. So gibt sie ihn sofort an Windows zurück. Muss vor dem ersten „import torch“ gesetzt sein.
os.environ.setdefault("MIMALLOC_PURGE_DECOMMITS", "1")
os.environ.setdefault("MIMALLOC_PURGE_DELAY", "0")
os.environ.setdefault("MIMALLOC_RESET_DECOMMITS", "1")  # gleiche Einstellung unter dem Namen älterer Versionen

from app import console

# Ausgaben und Fehler immer auch nach logs/wai.log. Mit pythonw.exe (ohne Konsole) gingen sie sonst ins Leere,
# und Fortschrittsbalken einiger Pakete stürzen ab, wenn sie auf eine fehlende Konsole schreiben.
LOG = Path(__file__).resolve().parent / "logs" / "wai.log"
console.setup(LOG)
NO_CONSOLE = sys.__stdout__ is None  # mit pythonw gestartet

import argparse
import threading
import time
import webbrowser

# transformers druckt bei jedem LoRA-Laden riesige "LOAD REPORT"-Tabellen und Ladebalken – nur Fehler ins Protokoll
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("DIFFUSERS_VERBOSITY", "error")

import uvicorn


ICON = Path(__file__).resolve().parent / "web" / "icon.ico"


def _app_id():
    """Eigene App-Kennung für Windows: Die Taskleiste zeigt dann das WAI-Icon statt des Python-Icons
    und gruppiert das Fenster nicht mit anderen Python-Programmen."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WAIStudio.App")
        except Exception:  # noqa: BLE001
            pass


TITLE = "WAI Studio"
_mutex = None  # Handle bleibt bis Programmende offen – Windows gibt die Sperre frei, wenn der Prozess endet


def _msg(text: str, retry: bool = False) -> bool:
    """Windows-Meldung (auch ohne Konsole sichtbar). Mit retry: Wiederholen/Abbrechen → True bei Wiederholen."""
    print(text.replace("\n\n", " "))
    if sys.platform != "win32":
        return False
    import ctypes
    flags = (0x05 | 0x30 if retry else 0x40) | 0x10000 | 0x40000  # Wiederholen/Abbrechen + Warnung bzw. Info, vorne
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags) == 4


def _pid_file(port: int) -> Path:
    return LOG.parent / f"instance-{port}.pid"


def _find_window(port: int):
    """Fenster der laufenden Instanz (über deren Prozessnummer – nicht irgendein Fenster mit gleichem Titel)."""
    if sys.platform != "win32":
        return None
    try:
        pid = int(_pid_file(port).read_text())
    except Exception:  # noqa: BLE001
        return None
    import ctypes
    import ctypes.wintypes as wt
    u = ctypes.windll.user32
    found = []

    def cb(h, _):
        p = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            t, c = ctypes.create_unicode_buffer(100), ctypes.create_unicode_buffer(50)
            u.GetWindowTextW(h, t, 100)
            u.GetClassNameW(h, c, 50)
            if t.value == TITLE and c.value != "#32770":  # keine Meldungsfenster
                found.append(h)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(cb), 0)
    return found[0] if found else None


def _to_front(hwnd):
    import ctypes
    u = ctypes.windll.user32
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)  # SW_RESTORE
    u.SetForegroundWindow(hwnd)


def _responds(url: str) -> bool:
    import urllib.request
    try:
        urllib.request.urlopen(url + "/api/config", timeout=1.5)
        return True
    except Exception:  # noqa: BLE001
        return False


def _single_instance(port: int, url: str, window: bool, browser: bool = True) -> bool:
    """Nur eine Instanz pro Port. Läuft schon eine: Meldung und deren Fenster nach vorne holen.
    Wird die alte gerade noch beendet (oder startet gerade), kurz auf sie warten."""
    global _mutex
    if sys.platform != "win32":
        return True
    import ctypes
    k = ctypes.windll.kernel32
    k.CreateMutexW.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _mutex = k.CreateMutexW(None, True, f"Local\\WAIStudio.{port}")
    if k.GetLastError() != 183:  # ERROR_ALREADY_EXISTS – sonst gehört die Sperre jetzt uns
        return _claim(port)
    deadline = time.time() + 15
    while time.time() < deadline:
        if _find_window(port) or _responds(url):  # andere Instanz läuft fertig gestartet
            break
        if k.WaitForSingleObject(_mutex, 500) in (0, 0x80):  # alte Instanz hat sich beendet → Sperre übernommen
            return _claim(port)
    hwnd = _find_window(port)
    _msg("WAI Studio läuft bereits.\n\n"
         + ("Das vorhandene Fenster wird nach vorne geholt." if hwnd else
            "Es ist noch geöffnet oder startet gerade. Bitte das vorhandene Fenster benutzen."))
    if hwnd:
        _to_front(hwnd)
    elif not window and browser and _responds(url):
        webbrowser.open(url)
    return False


def _claim(port: int) -> bool:
    try:
        _pid_file(port).write_text(str(os.getpid()))
    except Exception:  # noqa: BLE001
        pass
    return True


def _port_free(host: str, port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _wait_port(host: str, port: int) -> bool:
    """Port noch belegt (z. B. direkt nach dem Schließen neu gestartet): ein paar Sekunden warten, dann fragen."""
    while True:
        for _ in range(20):
            if _port_free(host, port):
                return True
            time.sleep(0.5)
        if not _msg(f"Port {port} ist noch belegt.\n\n"
                    "WAI Studio wird vermutlich gerade noch beendet, oder ein anderes Programm benutzt den Port.\n"
                    "Bitte kurz warten und dann „Wiederholen“ klicken.", retry=True):
            return False


RESTART_CODE = 3  # Server beendet sich mit diesem Code → das Fenster startet ihn neu (Update-Center „Neu starten“)

LOADING = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#0f1117;color:#8b92a8;font:15px "Segoe UI",sans-serif}
body{display:grid;place-items:center}div{text-align:center}b{display:block;color:#e6e8ef;font-size:22px;margin-bottom:8px}
i{display:inline-block;width:28px;height:28px;border:3px solid #2a2f40;border-top-color:#7c6cff;border-radius:50%;
animation:r .8s linear infinite;margin-top:16px}@keyframes r{to{transform:rotate(360deg)}}</style></head>
<body><div><b>WAI Studio</b>startet …<br><i></i></div></body></html>"""


def _watch_parent():
    """Server-Prozess: endet sofort, wenn das Fenster (Elternprozess) weg ist – nie ein unsichtbarer Rest-Prozess."""
    pid = int(os.environ.get("WAI_PARENT_PID") or 0)
    if not pid or sys.platform != "win32":
        return
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not h:
        os._exit(0)

    def wait():
        k.WaitForSingleObject(h, 0xFFFFFFFF)
        os._exit(0)
    threading.Thread(target=wait, daemon=True).start()


def _show_console_if_set():
    if NO_CONSOLE:  # Einstellung „Konsole anzeigen (zur Fehlersuche)“
        try:
            from app.config import load_config
            if load_config().get("show_console"):
                console.show(True)
        except Exception as e:  # noqa: BLE001
            print("Konsole konnte nicht geöffnet werden:", e)


def _serve(args, url: str):
    """Nur der Webserver (eigener Prozess unter dem Fenster, oder direkt im Browser-Modus)."""
    if not _wait_port(args.host, args.port):
        print(f"Abbruch: Port {args.port} belegt")
        return
    print(f"\n  WAI Studio läuft auf {url}\n  (Fenster schließen bzw. Strg+C zum Beenden)\n")
    _show_console_if_set()
    uvicorn.Server(uvicorn.Config("app.server:app", host=args.host, port=args.port, log_level="warning")).run()


class WindowApi:
    """Aus der Seite aufrufbar (window.pywebview.api …) – Dinge, die nur das Fenster kann."""
    # Nur Methoden ohne „_“ sieht die Seite. Das Fenster-Objekt selbst muss privat bleiben, sonst durchsucht
    # pywebview es rekursiv (Endlosschleife über win.native …).
    def __init__(self):
        self._win = None
        self._fs = False

    def fullscreen(self, on):
        on = bool(on)
        if self._win and on != self._fs:
            self._win.toggle_fullscreen()
            self._fs = on
        return True


def _window(args, url: str, webview):
    """App-Fenster mit Server als Kindprozess. „Neu starten“ tauscht nur den Server aus – das Fenster bleibt offen
    und lädt die Seite neu. Fenster zu → Server wird mit beendet."""
    import subprocess
    hidden = Path(sys.executable).name.lower() == "pythonw.exe"
    env = {**os.environ, "WAI_PARENT_PID": str(os.getpid()), "WAI_HOST": "1"}
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", "--port", str(args.port), "--host", args.host]
    state = {"proc": None, "closing": False}

    def spawn():
        state["proc"] = subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent), env=env,
                                         creationflags=subprocess.CREATE_NO_WINDOW if hidden else 0)

    api = WindowApi()
    win = webview.create_window(TITLE, html=LOADING, width=1500, height=950, js_api=api, background_color="#0f1117")
    api._win = win

    def supervise():
        try:
            _supervise()
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()

    def _supervise():
        while not state["closing"]:
            spawn()
            ready = False
            while state["proc"].poll() is None and not state["closing"]:  # warten, bis der Server antwortet
                if _responds(url):
                    ready = True
                    win.load_url(url)
                    break
                time.sleep(0.4)
            rc = state["proc"].wait()
            print(f"Server beendet (Code {rc}, bereit war: {ready})")
            if state["closing"]:
                return
            if rc == RESTART_CODE:
                print(f"Server-Neustart ({time.strftime('%H:%M:%S')})")
                api._fs = False
                win.load_html(LOADING)
                continue
            if not ready:  # Start abgebrochen (Port belegt → Abbrechen, Startfehler → eigene Meldung im Log)
                win.destroy()
                return
            if not _msg(f"Der WAI-Server wurde unerwartet beendet (Code {rc}).\n\nDetails stehen in {LOG}.\n"
                        "Neu starten?", retry=True):
                win.destroy()
                return
            win.load_html(LOADING)

    threading.Thread(target=supervise, daemon=True).start()
    webview.start(icon=str(ICON))
    state["closing"] = True
    print(f"Fenster geschlossen – beende WAI Studio ({time.strftime('%H:%M:%S')})")
    sys.stdout.flush()
    p = state["proc"]
    if p and p.poll() is None:  # Server und dessen Python-Prozess (venv-Starter → echter Interpreter) beenden
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    os._exit(0)


def main():
    _app_id()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--window", action="store_true", help="In eigenem App-Fenster öffnen (pywebview)")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)  # intern: Server unter dem Fenster
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}"
    if args.child:
        if sys.platform == "win32":
            # Kein Windows-Fehlerfenster bei einem Absturz: der Server endet sofort, das WAI-Fenster meldet es
            # und bietet den Neustart an (sonst hängt alles, bis man das Fehlerfenster wegklickt)
            import ctypes
            ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)  # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX
        _watch_parent()
        return _serve(args, url)
    if not _single_instance(args.port, url, args.window, not args.no_browser):
        return
    if args.window:
        try:
            import webview
            return _window(args, url, webview)
        except ImportError:
            print("pywebview nicht installiert – öffne stattdessen den Browser.")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    _serve(args, url)

def _fatal(e: BaseException):
    """Ohne Konsole sähe man einen Startfehler nicht – dann als Windows-Meldung zeigen."""
    import traceback
    traceback.print_exc()
    if sys.platform == "win32" and Path(sys.executable).name.lower() == "pythonw.exe":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"WAI Studio konnte nicht starten:\n\n{e}\n\nDetails: {LOG}\n"
                                         "Zum Nachsehen: start_mit_konsole.bat", "WAI Studio", 0x10)


if __name__ == "__main__":
    print(f"\n===== Start {time.strftime('%d.%m.%Y %H:%M:%S')} =====")
    try:
        main()
    except Exception as e:  # noqa: BLE001
        _fatal(e)
        sys.exit(1)
