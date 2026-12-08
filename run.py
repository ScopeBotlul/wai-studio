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


def main():
    _app_id()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--window", action="store_true", help="In eigenem App-Fenster öffnen (pywebview)")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}"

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
