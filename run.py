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

ROOT = Path(__file__).resolve().parent
# Ausgaben und Fehler immer auch nach logs/wai.log. Mit pythonw.exe (ohne Konsole) gingen sie sonst ins Leere,
# und Fortschrittsbalken einiger Pakete stürzen ab, wenn sie auf eine fehlende Konsole schreiben.
LOG = ROOT / "logs" / "wai.log"
NO_CONSOLE = sys.__stdout__ is None  # mit pythonw gestartet
try:
    from app import console
    console.setup(LOG)
except Exception as _e:  # noqa: BLE001 – ohne Protokoll weiter; ohne Konsole wenigstens Bescheid geben
    console = None
    print("Protokoll nicht verfügbar:", _e)
    if NO_CONSOLE and sys.platform == "win32" and "--child" not in sys.argv:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"Das Protokoll ({LOG}) ließ sich nicht öffnen:\n\n{_e}\n\n"
                                         "WAI Studio startet trotzdem.", "WAI Studio", 0x30)

import argparse
import threading
import time
import webbrowser

# transformers druckt bei jedem LoRA-Laden riesige "LOAD REPORT"-Tabellen und Ladebalken – nur Fehler ins Protokoll
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("DIFFUSERS_VERBOSITY", "error")


ICON = ROOT / "web" / "icon.ico"
EXE = ROOT / "WAI Studio.exe"


def _app_id():
    """Eigene App-Kennung für Windows: Die Taskleiste zeigt dann das WAI-Icon statt des Python-Icons
    und legt das Fenster auf das angeheftete WAI Studio (statt zu anderen Python-Programmen)."""
    if sys.platform == "win32":
        try:
            from app import taskbar
            taskbar.set_process(EXE)
        except Exception as e:  # noqa: BLE001
            print("Kennung für die Taskleiste nicht gesetzt:", e)


TITLE = "WAI Studio"
_mutex = None  # Handle bleibt bis Programmende offen – Windows gibt die Sperre frei, wenn der Prozess endet


def _msg(text: str, retry: bool = False, yesno: bool = False) -> bool:
    """Windows-Meldung (auch ohne Konsole sichtbar). Mit retry: Wiederholen/Abbrechen → True bei Wiederholen,
    mit yesno: Ja/Nein → True bei Ja."""
    print(text.replace("\n\n", " "))
    if sys.platform == "darwin":
        return _msg_mac(text, retry, yesno)
    if sys.platform != "win32":
        return False
    import ctypes
    btn = 0x05 | 0x30 if retry else 0x04 | 0x30 if yesno else 0x40  # Wiederholen/Abbrechen, Ja/Nein, nur OK
    r = ctypes.windll.user32.MessageBoxW(None, text, TITLE, btn | 0x10000 | 0x40000)  # vorne
    return r == 4 or r == 6  # IDRETRY / IDYES


def _msg_mac(text: str, retry: bool, yesno: bool) -> bool:
    """Mac: Meldung über AppleScript (auch ohne Terminal sichtbar)."""
    import subprocess
    q = lambda t: '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    btns, ok = (("Abbrechen", "Wiederholen"), "Wiederholen") if retry else (("Nein", "Ja"), "Ja") if yesno else (("OK",), "OK")
    script = (f"display dialog {q(text)} with title {q(TITLE)} buttons {{{', '.join(map(q, btns))}}} "
              f"default button {q(ok)} with icon {'caution' if retry or yesno else 'note'}")
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3600)
        return (retry or yesno) and f"button returned:{ok}" in r.stdout
    except Exception:  # noqa: BLE001
        return False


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
        if _responds(url):  # Mac/Linux: ohne Sperre – eine laufende Instanz antwortet schon
            _msg("WAI Studio läuft bereits.\n\nBitte das vorhandene Fenster benutzen.")
            if not window and browser:
                webbrowser.open(url)
            return False
        return _claim(port)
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
    if not hwnd and _wake(port):  # lag neben der Uhr: einfach wieder zeigen
        return False
    _msg("WAI Studio läuft bereits.\n\n"
         + ("Das vorhandene Fenster wird nach vorne geholt." if hwnd else
            "Es ist noch geöffnet oder startet gerade. Bitte das vorhandene Fenster benutzen."))
    if hwnd:
        _to_front(hwnd)
    elif not window and browser and _responds(url):
        webbrowser.open(url)
    return False


def _wake(port: int) -> bool:
    """Versteckt neben der Uhr laufendes WAI Studio wieder zeigen."""
    try:
        from app.tray import wake
        if not wake(port):
            return False
    except Exception as e:  # noqa: BLE001
        print("Fenster zeigen:", e)
        return False
    for _ in range(50):
        hwnd = _find_window(port)
        if hwnd:
            _to_front(hwnd)
            return True
        time.sleep(0.1)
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


# Server beendet sich mit diesem Code → das Fenster startet ihn neu (Update-Center „Neu starten“). Nicht 3: den
# Code liefert auch ein Absturz über abort() der C-Laufzeit. Der Server erfährt ihn über WAI_RESTART_CODE.
RESTART_CODE = 75

LOADING = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#0f1117;color:#8b92a8;font:15px "Segoe UI",sans-serif}
body{display:grid;place-items:center}div{text-align:center}b{display:block;color:#e6e8ef;font-size:22px;margin-bottom:8px}
i{display:inline-block;width:28px;height:28px;border:3px solid #2a2f40;border-top-color:#7c6cff;border-radius:50%;
animation:r .8s linear infinite;margin-top:16px}@keyframes r{to{transform:rotate(360deg)}}</style></head>
<body><div><b>WAI Studio</b>startet …<br><i></i></div></body></html>"""


def _watch_parent():
    """Server-Prozess: endet sofort, wenn das Fenster (Elternprozess) weg ist – nie ein unsichtbarer Rest-Prozess."""
    pid = int(os.environ.get("WAI_PARENT_PID") or 0)
    if not pid:
        return
    if sys.platform != "win32":  # Mac/Linux: Elternprozess weg → wir hängen dann an einem anderen
        def poll():
            while os.getppid() == pid:
                time.sleep(1)
            os._exit(0)
        threading.Thread(target=poll, daemon=True).start()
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
    if NO_CONSOLE and console:  # Einstellung „Konsole anzeigen (zur Fehlersuche)“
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
    import uvicorn
    uvicorn.Server(uvicorn.Config("app.server:app", host=args.host, port=args.port, log_level="warning")).run()


class WindowApi:
    """Aus der Seite aufrufbar (window.pywebview.api …) – Dinge, die nur das Fenster kann."""
    # Nur Methoden ohne „_“ sieht die Seite. Das Fenster-Objekt selbst muss privat bleiben, sonst durchsucht
    # pywebview es rekursiv (Endlosschleife über win.native …).
    def __init__(self):
        self._win = None
        self._tray = None
        self._fs = False

    def fullscreen(self, on):
        on = bool(on)
        if self._win and on != self._fs:
            self._win.toggle_fullscreen()
            self._fs = on
        return True

    def close_answer(self, keep):
        """Antwort auf „WAI Studio schließen?“ (SET.askClose in web/app.js)"""
        if self._tray:
            self._tray.answer(keep is True)
        return True


def _job_new():
    """Windows-Job, der beim Schließen seines Handles alle Prozesse darin beendet – auch wenn das Fenster abstürzt.
    So bleiben weder Server noch dessen pip-Läufe verwaist zurück. Ausbrechen (CREATE_BREAKAWAY_FROM_JOB) ist
    erlaubt – das braucht das Tausch-Skript des Python-Wechsels."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt
        k = ctypes.windll.kernel32
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.DWORD]

        class Basic(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
            _fields_ = [("user_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wt.DWORD),
                        ("ws_min", ctypes.c_size_t), ("ws_max", ctypes.c_size_t), ("procs", wt.DWORD),
                        ("affinity", ctypes.c_size_t), ("prio", wt.DWORD), ("sched", wt.DWORD)]

        class Ext(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]
        h = k.CreateJobObjectW(None, None)
        info = Ext()
        info.basic.flags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
        if h and k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):  # Extended-Info
            return h
        _job_close(h)
    except Exception as e:  # noqa: BLE001
        print("Job-Objekt nicht verfügbar:", e)
    return None


def _job_add(job, proc):
    """Angehalten gestarteten Prozess in den Job legen und loslaufen lassen (vorher, damit auch der echte
    Interpreter, den der venv-Starter sofort startet, im Job landet)."""
    import ctypes
    k = ctypes.windll.kernel32
    try:
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if not k.AssignProcessToJobObject(job, int(proc._handle)):
            print("Server ließ sich nicht dem Job zuordnen (Fehler", k.GetLastError(), ")")
    finally:
        ctypes.windll.ntdll.NtResumeProcess(ctypes.c_void_p(int(proc._handle)))


def _job_close(job):
    if job:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(job))


def _busy(url: str) -> str | None:
    """Läuft im Server gerade eine Installation? (nur lesende Abfragen, kurz – beim Schließen des Fensters)"""
    import json
    import urllib.request
    for path, what in (("/api/updates/app/state", "ein Programm-Update"), ("/api/updates/pip", "eine Paket-Installation")):
        try:
            with urllib.request.urlopen(url + path, timeout=1) as r:
                if json.loads(r.read()).get("running"):
                    return what
        except Exception:  # noqa: BLE001
            pass
    return None


def _tail(n: int = 12) -> str:
    try:
        with open(LOG, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 8000))
            lines = f.read().decode("utf-8", "replace").splitlines()[-n:]
        return "\n".join(ln if len(ln) <= 160 else ln[:157] + "…" for ln in lines)
    except Exception:  # noqa: BLE001
        return ""


def _version(d: Path) -> str:
    import json
    try:
        return json.loads((d / "version.json").read_text(encoding="utf-8-sig"))["version"]
    except Exception:  # noqa: BLE001
        return "?"


def _last_backup() -> Path | None:
    """Neueste Sicherung aus einem Programm-Update (backup/<Version>_<Zeit>), falls sie eine andere Version ist."""
    try:
        bs = [p for p in (ROOT / "backup").iterdir()
              if p.is_dir() and not p.name.startswith(".") and (p / "app" / "server.py").is_file()]
    except OSError:
        return None
    b = max(bs, key=lambda p: p.stat().st_mtime) if bs else None
    return b if b and _version(b) != _version(ROOT) else None


def _restore(b: Path):
    """Sicherung zurückspielen (wie selfupdate._restore, aber ohne app-Import – gerade app/ könnte kaputt sein).
    Dateien, die erst das Update in app/ und web/ angelegt hat, kommen weg."""
    import shutil
    files = {p.relative_to(b).as_posix(): p for p in b.rglob("*")
             if p.is_file() and "__pycache__" not in p.parts and p.relative_to(b).parts[0] != "logs"}
    for d in ("app", "web"):
        for p in (ROOT / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and p.relative_to(ROOT).as_posix() not in files:
                p.unlink()
    for rel, p in files.items():
        (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, ROOT / rel)


def _start_failed(rc: int) -> bool:
    """Server ist vor dem ersten Antworten beendet: Meldung mit den letzten Protokollzeilen.
    Gibt es eine Sicherung von einem Programm-Update, deren Wiederherstellung anbieten. True → neu versuchen."""
    text = (f"WAI Studio konnte nicht starten (Code {rc}).\n\nLetzte Zeilen aus {LOG}:\n\n{_tail()}\n\n")
    if (ROOT / ".venv-old").is_dir():
        text += ("Die vorherige Python-Umgebung liegt noch in .venv-old. Zum Zurückwechseln WAI Studio schließen, "
                 ".venv löschen und .venv-old in .venv umbenennen.\n\n")
    b = _last_backup()
    if not b:
        return _msg(text + "Erneut versuchen?", retry=True)
    when = time.strftime("%d.%m.%Y %H:%M", time.localtime(b.stat().st_mtime))
    if not _msg(text + f"Vom letzten Programm-Update gibt es eine Sicherung (Version {_version(b)}, {when}).\n"
                       "Diesen Stand wiederherstellen und neu starten?", yesno=True):
        return False
    try:
        _restore(b)
        print(f"Sicherung backup/{b.name} wiederhergestellt")
        return True
    except Exception as e:  # noqa: BLE001
        _msg(f"Wiederherstellen fehlgeschlagen:\n\n{e}\n\nDie Sicherung liegt in {b}.")
        return False


def _drop_old_venv():
    """Nach einem Python-Wechsel: alte Umgebung erst löschen, wenn die neue einmal richtig gestartet ist."""
    old = ROOT / ".venv-old"
    if old.is_dir() and Path(sys.prefix).resolve() == (ROOT / ".venv").resolve():
        import shutil
        print("Neue Python-Umgebung läuft – lösche .venv-old")
        threading.Thread(target=shutil.rmtree, args=(old,), kwargs={"ignore_errors": True}, daemon=True).start()


def _window(args, url: str, webview):
    """App-Fenster mit Server als Kindprozess. „Neu starten“ tauscht nur den Server aus – das Fenster bleibt offen
    und lädt die Seite neu. Fenster zu → Server wird mit beendet."""
    import subprocess
    hidden = Path(sys.executable).name.lower() == "pythonw.exe"
    env = {**os.environ, "WAI_PARENT_PID": str(os.getpid()), "WAI_HOST": "1", "WAI_RESTART_CODE": str(RESTART_CODE)}
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", "--port", str(args.port), "--host", args.host]
    state = {"proc": None, "job": None, "closing": False, "ready": False}

    def spawn():
        job = _job_new()
        flags = (subprocess.CREATE_NO_WINDOW if hidden else 0) | (0x4 if job else 0)  # CREATE_SUSPENDED
        state["proc"] = subprocess.Popen(cmd, cwd=str(ROOT), env=env, creationflags=flags)
        state["job"] = job
        if job:
            _job_add(job, state["proc"])

    api = WindowApi()
    opts = dict(html=LOADING, width=1500, height=950, js_api=api, background_color="#0f1117")
    try:  # draggable=True: sonst blockiert pywebview das Ziehen von Bildern (Galerie → Album, Bild → Prompt)
        win = webview.create_window(TITLE, draggable=True, **opts)
    except TypeError:  # sehr alte pywebview-Version ohne den Schalter
        win = webview.create_window(TITLE, **opts)
    api._win = win

    def on_closing():
        if state["closing"] or not state["ready"]:
            return True
        what = _busy(url)
        if what and not _msg(f"Gerade läuft {what}.\n\nBeim Schließen wird sie abgebrochen, das kann die Installation "
                             "beschädigen. Trotzdem schließen?", yesno=True):
            return False
        return True
    tray = None
    if sys.platform == "win32":
        try:
            from app import taskbar
            win.events.shown += lambda: taskbar.attach(win, EXE, ICON, TITLE)
        except Exception as e:  # noqa: BLE001
            print("Taskleisten-Angaben nicht gesetzt:", e)
        # Schließen kann das Fenster auch neben die Uhr legen
        # Versteckte Seiten bremst Edge nach 5 Minuten auf einen Takt pro Minute – „Endlos“ und Warteschlangen stünden fast still
        k = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
        os.environ[k] = f"{os.environ.get(k, '')} --disable-background-timer-throttling".strip()
        try:
            from app.tray import Tray
            tray = api._tray = Tray(win, ICON, TITLE, url, args.port, lambda: state["ready"], on_closing)
            win.events.shown += tray.attach
            env["WAI_TRAY"] = "1"
        except Exception as e:  # noqa: BLE001
            print("Symbol neben der Uhr nicht verfügbar:", e)
            tray = None
    if not tray:
        try:
            win.events.closing += on_closing
        except Exception:  # noqa: BLE001 – sehr alte pywebview-Version
            pass

    def leave():
        if tray:
            tray.leaving = True
        win.destroy()

    def supervise():
        try:
            _supervise()
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()

    def _supervise():
        first = True
        while not state["closing"]:
            spawn()
            ready = state["ready"] = False
            while state["proc"].poll() is None and not state["closing"]:  # warten, bis der Server antwortet
                if _responds(url):
                    ready = state["ready"] = True
                    win.load_url(url)
                    if first:
                        first = False
                        _drop_old_venv()
                    break
                time.sleep(0.4)
            rc = state["proc"].wait()
            state["ready"] = False
            _job_close(state["job"])  # beendet, was der alte Server noch laufen hatte (z. B. ein pip)
            state["job"] = None
            print(f"Server beendet (Code {rc}, bereit war: {ready})")
            if state["closing"]:
                return
            if rc == RESTART_CODE:
                print(f"Server-Neustart ({time.strftime('%H:%M:%S')})")
                api._fs = False
                win.load_html(LOADING)
                continue
            if not ready:
                # Code 0: Start bewusst abgebrochen (Port belegt → Abbrechen). Sonst Startfehler → Meldung
                if rc != 0 and _start_failed(rc):
                    continue
                leave()
                return
            if not _msg(f"Der WAI-Server wurde unerwartet beendet (Code {rc}).\n\nDetails stehen in {LOG}.\n"
                        "Neu starten?", retry=True):
                leave()
                return
            win.load_html(LOADING)

    threading.Thread(target=supervise, daemon=True).start()
    # private_mode=False: sonst löscht das Fenster beim Schließen alles Gemerkte (localStorage: Hires-Fix, Sortierung,
    # Favoriten-Filter, Übersetzer-Kürzel …). Eigener Speicherordner im Programmordner.
    store = ROOT / "data" / "webview"
    try:
        store.mkdir(parents=True, exist_ok=True)
        webview.start(icon=str(ICON), private_mode=False, storage_path=str(store))
    except TypeError:  # sehr alte pywebview-Version ohne diese Schalter
        webview.start(icon=str(ICON))
    state["closing"] = True
    print(f"Fenster geschlossen – beende WAI Studio ({time.strftime('%H:%M:%S')})")
    sys.stdout.flush()
    p = state["proc"]
    if p and p.poll() is None:  # Server und dessen Python-Prozess (venv-Starter → echter Interpreter) beenden
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
    os._exit(0)


def _drop_old_launchers():
    """Seit 1.5.55 macht start.bat alles (Installation, Konsole) – die alten Startdateien kommen weg.
    Nur, wenn es die bekannten WAI-Dateien sind und das neue start.bat da ist."""
    if sys.platform != "win32":
        return
    try:
        if "WAI_START_V2" not in (ROOT / "start.bat").read_text(encoding="utf-8", errors="replace"):
            return
        for name, mark in (("install.bat", "WAI Studio Installation"), ("start_mit_konsole.bat", "start.bat")):
            p = ROOT / name
            if p.is_file() and mark in p.read_text(encoding="utf-8", errors="replace"):
                p.unlink()
                print(f"Alte Startdatei entfernt: {name}")
    except Exception as e:  # noqa: BLE001
        print("Alte Startdateien nicht entfernt:", e)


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
    _drop_old_launchers()
    if args.window:
        try:
            import webview
            return _window(args, url, webview)
        except ImportError:
            print("pywebview nicht installiert – öffne stattdessen den Browser.")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    def drop_when_ready():
        for _ in range(300):
            time.sleep(1)
            if _responds(url):
                return _drop_old_venv()
    if (ROOT / ".venv-old").is_dir():
        threading.Thread(target=drop_when_ready, daemon=True).start()
    _serve(args, url)

def _fatal(e: BaseException):
    """Ohne Konsole sähe man einen Startfehler nicht – dann als Windows-Meldung zeigen."""
    import traceback
    traceback.print_exc()
    if "--child" in sys.argv and os.environ.get("WAI_RESTART_CODE"):
        return  # Server unter dem (neuen) Fenster: das meldet den Fehler selbst, mit Protokollzeilen und Sicherung
    if sys.platform == "win32" and Path(sys.executable).name.lower() == "pythonw.exe":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"WAI Studio konnte nicht starten:\n\n{e}\n\nDetails: {LOG}\n"
                                         "Zum Nachsehen: start.bat konsole", "WAI Studio", 0x10)


if __name__ == "__main__":
    print(f"\n===== Start {time.strftime('%d.%m.%Y %H:%M:%S')} =====")
    try:
        main()
    except Exception as e:  # noqa: BLE001
        _fatal(e)
        sys.exit(1)
