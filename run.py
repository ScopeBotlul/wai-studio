"""Startet WAI Studio. Optionen: --port 7860  --window (eigenes Fenster via pywebview)  --no-browser"""
import argparse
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
    else:
        if not args.no_browser:
            threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        server.run()


if __name__ == "__main__":
    main()
