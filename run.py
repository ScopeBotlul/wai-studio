"""Startet WAI Studio. Optionen: --port 7860  --window (eigenes Fenster via pywebview)  --no-browser"""
import sys
from pathlib import Path

from app import console

# Ausgaben und Fehler immer auch nach logs/wai.log. Mit pythonw.exe (ohne Konsole) gingen sie sonst ins Leere,
# und Fortschrittsbalken einiger Pakete stürzen ab, wenn sie auf eine fehlende Konsole schreiben.
LOG = Path(__file__).resolve().parent / "logs" / "wai.log"
console.setup(LOG)
NO_CONSOLE = sys.__stdout__ is None  # mit pythonw gestartet

import argparse
import os
import threading
import time
import webbrowser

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


def main():
    _app_id()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--window", action="store_true", help="In eigenem App-Fenster öffnen (pywebview)")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}"
    if not _single_instance(args.port, url, args.window, not args.no_browser):
        return
    if not _wait_port(args.host, args.port):
        print(f"Abbruch: Port {args.port} belegt")
        return

    config = uvicorn.Config("app.server:app", host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(config)

    if args.window:
        try:
            import webview
        except ImportError:
            print("pywebview nicht installiert – öffne stattdessen den Browser.")
            args.window = False

    print(f"\n  WAI Studio läuft auf {url}\n  (Fenster schließen bzw. Strg+C zum Beenden)\n")
    if NO_CONSOLE:  # Einstellung „Konsole anzeigen (zur Fehlersuche)“
        try:
            from app.config import load_config
            if load_config().get("show_console"):
                console.show(True)
        except Exception as e:  # noqa: BLE001
            print("Konsole konnte nicht geöffnet werden:", e)
    if args.window:
        threading.Thread(target=server.run, daemon=True).start()
        time.sleep(2)
        webview.create_window("WAI Studio", url, width=1500, height=950)
        webview.start(icon=str(ICON))
        # Fenster zu → Programm sofort ganz beenden (Webserver, Generierung, Grafikspeicher). Ein normales
        # Python-Ende kann an GPU-Bibliotheken hängen bleiben – ohne Konsole liefe dann unsichtbar ein Prozess weiter.
        print(f"Fenster geschlossen – beende WAI Studio ({time.strftime('%H:%M:%S')})")
        sys.stdout.flush()
        os._exit(0)
    else:
        if not args.no_browser:
            threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        server.run()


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
