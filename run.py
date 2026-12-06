"""Startet WAI Studio. Optionen: --port 7860  --window (eigenes Fenster via pywebview)  --no-browser"""
import sys
from pathlib import Path

LOG = Path(__file__).resolve().parent / "logs" / "wai.log"
if sys.stdout is None or sys.stderr is None:
    # Gestartet mit pythonw.exe (ohne Konsole): Ausgaben und Fehler in logs/wai.log statt ins Leere
    # (Fortschrittsbalken einiger Pakete stürzen sonst ab, wenn sie auf eine fehlende Konsole schreiben)
    LOG.parent.mkdir(exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 5_000_000:
        LOG.replace(LOG.with_suffix(".old.log"))
    sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)

import argparse
import os
import threading
import time
import webbrowser

import uvicorn


def main():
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
    if args.window:
        threading.Thread(target=server.run, daemon=True).start()
        time.sleep(2)
        webview.create_window("WAI Studio", url, width=1500, height=950)
        webview.start()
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
