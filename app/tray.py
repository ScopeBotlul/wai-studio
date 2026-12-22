"""Windows: Beim Schließen läuft WAI Studio auf Wunsch neben der Uhr weiter (Einstellungen → Aussehen → Fenster).

Gehört zum Prozess des Fensters (run.py), nicht zum Server – hier nichts Schweres importieren."""
from __future__ import annotations

import ctypes
import json
import threading
import urllib.request

from . import config

KEY = "close_to_tray"  # None: noch nie gefragt (verhält sich wie aus), sonst True/False
QUESTION = ("Soll WAI Studio beim Schließen im Hintergrund weiterlaufen?\n\n"
            "Ja: Das Fenster verschwindet, WAI Studio bleibt unten rechts neben der Uhr (eventuell hinter dem Pfeil ^). "
            "Bilder, Downloads und der Handy-Zugang laufen weiter.\n\n"
            "Nein: WAI Studio wird beendet.\n\n"
            "Ändern kannst du das jederzeit unter Einstellungen → Aussehen.")


def _save(url: str, on: bool):
    """Über den Server speichern: nur er schreibt in config.json, so geht keine andere Änderung verloren."""
    try:
        req = urllib.request.Request(url + "/api/config", json.dumps({KEY: on}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            if json.loads(r.read()).get(KEY) is on:
                return
    except Exception as e:  # noqa: BLE001
        print("Einstellung über den Server nicht gespeichert:", e)
    config.update(lambda c: c.update({KEY: on}))


def _ask_windows(hwnd: int, title: str) -> bool | None:
    """Ersatz, wenn die Seite hängt: Windows-Meldung. Ja → True, Nein → False, Abbrechen → None"""
    u = ctypes.WinDLL("user32")
    u.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    r = u.MessageBoxW(hwnd, QUESTION, title, 0x3 | 0x20 | 0x100 | 0x10000)  # Ja/Nein/Abbrechen, Vorgabe Nein, vorne
    return {6: True, 7: False}.get(r)


class Tray:
    """Symbol neben der Uhr. Es ist nur da, solange das Fenster versteckt ist."""

    def __init__(self, win, icon, title: str, url: str, port: int, ready, may_quit):
        self._win, self._icon_file, self._title, self._url, self._port = win, str(icon), title, url, port
        self._ready = ready        # antwortet der Server schon?
        self._may_quit = may_quit  # letzte Prüfung vor dem Beenden (läuft eine Installation?)
        self.leaving = False       # wirklich beenden: „Beenden“ am Symbol, oder das Fenster schließt sich selbst
        self._asking = False
        self._icon = None

    # ---------- Alles mit „_ui“ läuft im Thread des Fensters
    def attach(self):
        """Sobald das Fenster da ist: Symbol vorbereiten und das Schließen übernehmen."""
        try:
            from System import Action
            self._win.native.Invoke(Action(self._ui_attach))
        except Exception as e:  # noqa: BLE001 – dann schließt das Fenster wie früher
            print("Symbol neben der Uhr nicht verfügbar:", e)
            self._win.events.closing += self._may_quit
            return
        threading.Thread(target=self._listen, daemon=True).start()

    def _ui_attach(self):
        import System.Windows.Forms as F
        from System.Drawing import Icon
        icon = F.NotifyIcon()
        icon.Icon = Icon(self._icon_file, F.SystemInformation.SmallIconSize)
        icon.Text = self._title
        menu = F.ContextMenuStrip()
        menu.Items.Add(f"{self._title} öffnen").Click += lambda *_: self._ui_show()
        menu.Items.Add("Beenden").Click += lambda *_: self._ui_quit()
        icon.ContextMenuStrip = menu
        icon.MouseClick += lambda _, e: self._ui_show() if e.Button == F.MouseButtons.Left else None
        self._icon = icon
        self._minimized = F.FormWindowState.Minimized
        self._stop_reasons = (F.CloseReason.WindowsShutDown, F.CloseReason.TaskManagerClosing)
        self._win.native.FormClosing += self._ui_closing

    def _ui_closing(self, _, e):
        try:
            if not e.Cancel:
                e.Cancel = not self._ui_may_close(e.CloseReason in self._stop_reasons)
            if not e.Cancel:
                self._icon.Visible = False  # sonst bleibt das Symbol stehen, bis man mit der Maus darüberfährt
        except Exception as x:  # noqa: BLE001 – im Zweifel schließen wie immer
            print("Schließen:", x)

    def _ui_may_close(self, forced: bool) -> bool:
        """forced: Windows fährt herunter oder „Task beenden“ – dann weder fragen noch verstecken."""
        if not forced and not self.leaving:
            keep = config.load_config().get(KEY)
            if keep is None and self._ready():  # offen lassen und fragen, die Antwort kommt über answer()
                if not self._asking:
                    self._asking = True
                    self._ui_show()  # war es minimiert, sähe man die Frage sonst nicht
                    threading.Thread(target=self._ask, daemon=True).start()
                return False
            if keep is True:
                self._icon.Visible = True
                self._win.native.WindowState = self._minimized  # nur versteckt würde die Seite mit voller Bildrate weiterzeichnen
                self._win.native.Hide()
                return False
        self.leaving = self._may_quit()
        return self.leaving

    def _ask(self):
        """Die Frage zeigt die Seite selbst (SET.askClose). Antwortet sie nicht, fragt Windows – sonst käme man bei einer
        hängenden Seite nicht mehr hinaus."""
        from System import Action
        if self._js("SET.askClose()", 2) is True:
            self._asking = False
        else:
            self._win.native.BeginInvoke(Action(self._ui_ask_windows))

    def _js(self, code: str, wait: float):
        out, done = [None], threading.Event()

        def run():
            try:
                out[0] = self._win.evaluate_js(code)
            except Exception as e:  # noqa: BLE001
                print("Seite antwortet nicht:", e)
            done.set()
        threading.Thread(target=run, daemon=True).start()
        done.wait(wait)
        return out[0]

    def _ui_ask_windows(self):
        try:
            keep = _ask_windows(self._win.native.Handle.ToInt64(), self._title)
        finally:
            self._asking = False
        if keep is not None:
            self.answer(keep)
            if keep:  # Schalter nachziehen; eine verspätet doch noch gezeigte Frage der Seite wegnehmen
                threading.Thread(target=self._js, args=("SET.tray(); document.querySelector('#close-ask')?.remove(); 0", 5), daemon=True).start()

    def answer(self, keep: bool):
        """Antwort merken und das Fenster noch einmal schließen – jetzt weiß es, was zu tun ist."""
        from System import Action
        _save(self._url, keep)
        self._win.native.BeginInvoke(Action(self._win.native.Close))

    def _ui_show(self):
        form, u = self._win.native, ctypes.WinDLL("user32")
        hwnd = ctypes.c_void_p(form.Handle.ToInt64())
        form.Show()
        if form.WindowState == self._minimized:
            u.ShowWindow(hwnd, 9)  # SW_RESTORE: so groß wie vorher, auch maximiert
        form.Activate()
        u.SetForegroundWindow(hwnd)
        self._icon.Visible = False

    def _ui_quit(self):
        self.leaving = True
        self._win.native.Close()

    # ---------- Zweiter Start: das versteckte Fenster wieder zeigen
    def _listen(self):
        from System import Action
        k = _kernel()
        h = k.CreateEventW(None, False, False, _event(self._port))
        while h and k.WaitForSingleObject(h, 0xFFFFFFFF) == 0:
            try:
                self._win.native.BeginInvoke(Action(self._ui_show))
            except Exception as e:  # noqa: BLE001
                print("Fenster zeigen:", e)


def _event(port: int) -> str:
    return f"Local\\WAIStudio.{port}.show"


def _kernel():
    k = ctypes.WinDLL("kernel32")
    k.CreateEventW.restype = k.OpenEventW.restype = ctypes.c_void_p
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.SetEvent.argtypes = k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


def wake(port: int) -> bool:
    """Läuft WAI Studio auf diesem Port schon in einem Fenster: Bescheid geben, dass es sich zeigen soll."""
    k = _kernel()
    h = k.OpenEventW(0x2, False, _event(port))  # EVENT_MODIFY_STATE
    if not h:
        return False
    ctypes.WinDLL("user32").AllowSetForegroundWindow(0xFFFFFFFF)  # das andere Fenster darf nach vorne
    ok = bool(k.SetEvent(h))
    k.CloseHandle(h)
    return ok
