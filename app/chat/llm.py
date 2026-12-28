"""Sprachmodell als eigener Prozess (llama-server): starten, fragen, beenden. Nur auf diesem PC erreichbar.

Regel: Gestartet und beendet wird das Modell nur vom Arbeits-Thread der Engine oder von jemandem, der ENGINE._gpu hält.
So liegen Sprachmodell und Bild-Modell nie gleichzeitig auf der Grafikkarte."""
from __future__ import annotations

import atexit
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import nvml
from ..config import ROOT, load_config, save_config
from . import packages

CTX = 12288
IDLE = 600          # so lange ohne Anfrage bleibt das Modell auf der Karte
IDLE_GAME = 20      # läuft ein Spiel im Vollbild, geht es fast sofort wieder herunter
RESERVE = 500       # MiB, die auf der Grafikkarte frei bleiben sollen
RAM_RESERVE = 1500  # MiB, die im Arbeitsspeicher frei bleiben sollen
LOG = ROOT / "logs" / "llama.log"

# need: MiB Grafikspeicher bei 12k und 8k Kontext. moe: Gemma 4 26B lässt sich aufteilen – je Schicht rund 400 MiB
# Experten kann der Prozessor übernehmen, der Rest (Kontext, Puffer) braucht rund 1700 MiB.
SPECS = {
    "gemma26": {"moe": 30, "layer": 400, "rest": 1700},
    "painted": {"need": {12288: 11900, 8192: 11560}},
}


class NoRoom(RuntimeError):
    """Gerade ist nicht genug Speicher frei (z. B. läuft ein Spiel)."""


class Died(RuntimeError):
    """Das Sprachmodell ist abgestürzt. Der nächste Versuch startet es neu."""


class Interrupted(RuntimeError):
    """Die Anfrage wurde von außen abgebrochen."""


# ------------------------------------------------------------------ Text ist nie ein Befehl
_CONTROL = re.compile(r"<\|[^<>|\s]{0,40}\|?>|<[a-z_]{1,40}\|>|</?(?:s|bos|eos|pad|unk|mask|start_of_turn|end_of_turn|"
                      r"start_of_image|end_of_image|image_soft_token|unused\d+)>|\[(?:multimodal|@BOS@|/?INST|/?SYSTEM_PROMPT|"
                      r"/?AVAILABLE_TOOLS|/?TOOL_RESULTS|TOOL_CALLS|TOOL_CONTENT|CALL_ID|ARGS|/?THINK|/?MODEL_SETTINGS|IMG|IMG_BREAK|IMG_END|"
                      r"AUDIO|BEGIN_AUDIO|PREFIX|MIDDLE|SUFFIX)\]|<SPECIAL_\d+>", re.I)


def plain(text: str) -> str:
    """Steuerzeichen der Modelle aus fremdem Text entfernen (Nachrichten, Karten, Importe …)."""
    prev = None
    while prev != text:  # „<|tu<|x|>rn>“ ergäbe nach einem Durchgang wieder ein Steuerzeichen
        prev, text = text, _CONTROL.sub("", text)
    return text


# ------------------------------------------------------------------ Speicher
def _mib(n: float) -> int:
    return int(n / 2 ** 20)


def vram_free() -> int:
    """Freier Grafikspeicher in MiB."""
    g = nvml.info()
    if g:
        return _mib(g["free"])
    try:
        import torch
        return _mib(torch.cuda.mem_get_info()[0])
    except Exception:  # noqa: BLE001
        return 0


def vram_room() -> int:
    """Wie viel frei wäre, wenn das eigene Bild-Modell ginge (es muss ohnehin vorher herunter)."""
    own = 0
    torch = sys.modules.get("torch")
    try:
        if torch is not None and torch.cuda.is_initialized():
            own = _mib(torch.cuda.memory_reserved())
    except Exception:  # noqa: BLE001
        own = 0
    return vram_free() + own


def ram_free() -> int:
    from .. import sysinfo
    m = sysinfo.memory()
    return int(m["free"] * 1024) if m else 1 << 20


def plan(mid: str, free: int, ram: int) -> dict:
    """Startwerte für diesen freien Speicher – oder NoRoom mit verständlichem Text."""
    s = SPECS[mid]
    size = _mib(packages.PACKAGES[mid]["files"][0][2])
    if "moe" in s:
        cpu = max(0, -int(-(size + s["rest"] + RESERVE - free) // s["layer"]))
        if cpu > s["moe"]:
            raise NoRoom(f"Auf der Grafikkarte sind nur {free / 1024:.1f} GB frei.")
        if cpu * s["layer"] + RAM_RESERVE > ram:
            raise NoRoom(f"Es ist zu wenig Speicher frei (Grafikkarte {free / 1024:.1f} GB, Arbeitsspeicher {ram / 1024:.1f} GB).")
        return {"ctx": CTX, "cpu": cpu}
    for ctx, need in sorted(s["need"].items(), reverse=True):
        if free >= need:
            return {"ctx": ctx, "cpu": 0}
    raise NoRoom(f"Auf der Grafikkarte sind {free / 1024:.1f} GB frei, gebraucht werden {min(s['need'].values()) / 1024:.1f} GB.")


# ------------------------------------------------------------------ Kindprozess stirbt mit dem Programm
_job = None


def _tie(proc: subprocess.Popen):
    """Eigener Windows-Job: Stürzt WAI Studio ab, beendet Windows das Sprachmodell mit."""
    global _job
    if os.name != "nt":
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        if _job is None:
            class Basic(ctypes.Structure):
                _fields_ = [("user_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wt.DWORD),
                            ("ws_min", ctypes.c_size_t), ("ws_max", ctypes.c_size_t), ("procs", wt.DWORD),
                            ("affinity", ctypes.c_size_t), ("prio", wt.DWORD), ("sched", wt.DWORD)]

            class Ext(ctypes.Structure):
                _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]
            k.CreateJobObjectW.restype = ctypes.c_void_p
            k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
            h, info = k.CreateJobObjectW(None, None), Ext()
            info.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE
            if not h or not k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _job = h
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if not k.AssignProcessToJobObject(_job, int(proc._handle)):
            print("[Chat] Sprachmodell ließ sich nicht an das Programm binden:", ctypes.get_last_error())
    except Exception as e:  # noqa: BLE001
        print("[Chat] Job-Objekt nicht verfügbar:", e)


# ------------------------------------------------------------------ Prozess
class Server:
    def __init__(self):
        self.model: str | None = None
        self.ctx = CTX
        self.cpu_layers = 0
        self.load_s = 0.0
        self.used = 0.0            # Zeitpunkt der letzten Anfrage
        self.stats: dict = {}      # Zahlen der letzten Antwort
        self.loading = False       # wird gerade gestartet, das dauert je nach Laufwerk bis zu einer Minute
        self._p: subprocess.Popen | None = None
        self._port, self._key = 0, ""
        self._state = threading.RLock()     # Start und Ende
        self._conn_lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._abort = threading.Event()
        self._watching = False

    def alive(self) -> bool:
        p = self._p
        return p is not None and p.poll() is None

    def pid(self) -> int | None:
        p = self._p
        return p.pid if p is not None and p.poll() is None else None

    # -------------------------------------------- starten und beenden
    def ensure(self, mid: str, cancelled=None):
        """Modell bereitstellen. Der Aufrufer hat das Bild-Modell schon von der Karte genommen."""
        with self._state:
            if self.alive() and self.model == mid:
                self.used = time.monotonic()
                return
            self.stop()
            if not packages.installed("runtime") or not packages.installed(mid):
                raise RuntimeError("Das Sprachmodell ist noch nicht installiert (Update-Center → Chat).")
            p = plan(mid, vram_free(), ram_free())
            for attempt in range(3):
                try:
                    self.loading = True
                    self._start(mid, p, cancelled)
                    break
                except MemoryError:  # knapper als gedacht: mehr auf den Prozessor bzw. kleinerer Kontext
                    self.stop()
                    s = SPECS[mid]
                    if attempt == 2 or ("moe" not in s and p["ctx"] <= min(s["need"])) or ("moe" in s and p["cpu"] >= s["moe"]):
                        raise NoRoom("Der Speicher der Grafikkarte reicht gerade nicht für das Sprachmodell.") from None
                    p = {"ctx": p["ctx"], "cpu": min(s["moe"], p["cpu"] + 4)} if "moe" in s else {"ctx": min(s["need"]), "cpu": 0}
                finally:
                    self.loading = False
            self.used = time.monotonic()
            if load_config().get("last_llm") != mid:  # Die Anzeige oben nennt das zuletzt benutzte Modell
                save_config({"last_llm": mid})
            if not self._watching:
                self._watching = True
                threading.Thread(target=self._watch, daemon=True).start()

    def _start(self, mid: str, p: dict, cancelled):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self._port = s.getsockname()[1]
        self._key = secrets.token_hex(24)
        exe, model = packages.runtime_exe(), packages.path(mid)
        cmd = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(self._port), "-np", "1", "-c", str(p["ctx"]),
               "-ngl", "99", "--fit", "off", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-ub", "512", "-lm", "dio",
               "--cache-ram", "0", "--no-ui", "--offline", "-lv", "2"]
        if p["cpu"]:
            cmd += ["-ncmoe", str(p["cpu"]), "-t", str(max(2, min(8, (os.cpu_count() or 8) // 2)))]
        env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_")}
        LOG.parent.mkdir(exist_ok=True)
        t0 = time.monotonic()
        with open(LOG, "wb") as log:
            try:
                self._p = subprocess.Popen(cmd, env={**env, "LLAMA_API_KEY": self._key}, stdin=subprocess.DEVNULL, stdout=log,
                                           stderr=subprocess.STDOUT, cwd=exe.parent,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as e:
                raise RuntimeError(packages.start_error(None, e)) from e
        _tie(self._p)
        while True:
            if self._p.poll() is not None:
                code, self._p = self._p.returncode, None
                if re.search(rb"out of memory|unable to allocate|failed to allocate|ErrorOutOfDeviceMemory", LOG.read_bytes(), re.I):
                    raise MemoryError
                raise RuntimeError(packages.start_error(code))
            if cancelled and cancelled():
                self.stop()
                raise Interrupted
            if self._answers(model):
                break
            if time.monotonic() - t0 > 240:
                self.stop()
                raise RuntimeError("Das Sprachmodell braucht zu lange zum Starten.")
            time.sleep(0.1)
        self.model, self.ctx, self.cpu_layers, self.load_s = mid, p["ctx"], p["cpu"], time.monotonic() - t0

    def _answers(self, model: Path) -> bool:
        """Bereit, und zwar wirklich unser Prozess: Er kennt den Schlüssel und nennt unsere Modelldatei."""
        try:
            c = http.client.HTTPConnection("127.0.0.1", self._port, timeout=3)
            try:
                c.request("GET", "/health")
                if c.getresponse().status != 200:
                    return False
            finally:
                c.close()
            return Path(self._post("/props", None, 5).get("model_path", "")).name == model.name
        except (OSError, ValueError, RuntimeError, http.client.HTTPException):
            return False

    def stop(self):
        """Modell von der Karte nehmen und warten, bis der Speicher wirklich frei ist."""
        with self._state:
            p, self._p, self.model = self._p, None, None
            if p is None or p.poll() is not None:
                return
            before = vram_free()
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(10)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 5 and vram_free() < before + 1000:  # der Treiber räumt kurz nach dem Ende auf
                time.sleep(0.05)

    def kill(self):
        """Beim Beenden des Programms: ohne Warten."""
        p = self._p
        if p is not None and p.poll() is None:
            p.terminate()

    def interrupt(self):
        """Laufende Anfrage abbrechen (aus einem anderen Thread)."""
        self._abort.set()
        with self._conn_lock:
            c = self._conn
            if c is not None and c.sock is not None:
                try:
                    c.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    # -------------------------------------------- von selbst herunter
    def _watch(self):
        from .. import notify
        from ..engine import ENGINE
        busy = 0
        while True:
            time.sleep(5)
            if not self.alive():
                busy = 0
                continue
            idle = time.monotonic() - self.used
            limit = IDLE
            if fullscreen() and not notify.in_front():
                limit = IDLE_GAME
            g = nvml.info()
            busy = busy + 1 if idle > 15 and g and (_mib(g["free"]) < 250 or (g["load"] or 0) >= 85) else 0
            if (idle > limit or busy >= 3) and ENGINE._gpu.acquire(blocking=False):  # sonst rechnet gerade jemand
                try:
                    if time.monotonic() - self.used > min(limit, 15):
                        self.stop()
                        busy = 0
                finally:
                    ENGINE._gpu.release()

    # -------------------------------------------- fragen
    def _post(self, url: str, body: dict | None, timeout: float) -> dict:
        c = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        try:
            h = {"Authorization": "Bearer " + self._key, "Content-Type": "application/json"}
            c.request("GET" if body is None else "POST", url, None if body is None else json.dumps(body).encode(), h)
            r = c.getresponse()
            data = r.read()
            if r.status != 200:
                raise RuntimeError(f"Sprachmodell: Fehler {r.status}")
            return json.loads(data)
        finally:
            c.close()

    def prompt(self, messages: list[dict]) -> str:
        """Nachrichten in die Schreibweise des geladenen Modells bringen. Der Text darin wird vorher entschärft."""
        ms = [{"role": m["role"], "content": plain(m["content"])} for m in messages]
        try:
            return self._post("/apply-template", {"messages": ms, "chat_template_kwargs": {"enable_thinking": False}}, 60)["prompt"]
        except (OSError, http.client.HTTPException) as e:
            self.stop()
            raise Died("Das Sprachmodell hat sich unerwartet beendet.") from e

    def count(self, text: str) -> int:
        return len(self._post("/tokenize", {"content": text}, 30)["tokens"])

    def complete(self, prompt: str, *, schema: dict | None = None, n: int = 300, temp: float = 0.65, seed: int = -1,
                 stop: list[str] | None = None, timeout: float = 180, **kw) -> str:
        """Fertigen Prompt fortsetzen. interrupt() bricht ab (→ Interrupted)."""
        body = {"prompt": prompt, "n_predict": n, "temperature": temp, "min_p": 0.05, "top_p": 0.95, "seed": seed,
                "stop": stop or [], "cache_prompt": True, "stream": True, **kw}
        if schema:
            body["json_schema"] = schema
        c = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        with self._conn_lock:
            self._conn = c
        self.used = time.monotonic()
        out, end = [], None
        try:
            if self._abort.is_set():
                raise Interrupted
            c.request("POST", "/completion", json.dumps(body).encode(),
                      {"Authorization": "Bearer " + self._key, "Content-Type": "application/json"})
            r = c.getresponse()
            if r.status != 200:
                r.read()
                raise RuntimeError(f"Sprachmodell: Fehler {r.status}")  # ohne Inhalt: im Protokoll steht kein Chat-Text
            while line := r.readline():
                if self._abort.is_set():
                    raise Interrupted
                if not line.startswith(b"data: "):
                    continue
                d = json.loads(line[6:])
                out.append(d.get("content") or "")
                if d.get("stop"):
                    end = d
                    break
            if end is None:
                raise OSError("Verbindung abgerissen")
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            if self._abort.is_set():
                raise Interrupted from None
            self.stop()  # tot oder nicht mehr ansprechbar: weg damit
            raise Died("Das Sprachmodell hat sich unerwartet beendet.") from e
        finally:
            with self._conn_lock:
                self._conn = None
            c.close()
            self.used = time.monotonic()
        t = end.get("timings") or {}
        self.stats = {"read": t.get("prompt_n"), "read_ms": t.get("prompt_ms"), "wrote": t.get("predicted_n"),
                      "wrote_ms": t.get("predicted_ms"), "cut": bool(end.get("truncated")), "limit": end.get("stop_type") == "limit"}
        return "".join(out)

    def ask(self, messages: list[dict], *, prefill: str = "", **kw) -> str:
        return self.complete(self.prompt(messages) + prefill, **kw)

    def ask_json(self, messages: list[dict], schema: dict, **kw) -> dict | None:
        try:
            return json.loads(self.ask(messages, schema=schema, **kw))
        except ValueError:  # an der Längengrenze abgeschnitten
            return None

    def begin(self):
        """Vor jedem Chat-Auftrag: alte Abbruch-Anforderung vergessen."""
        self._abort.clear()

    def info(self) -> dict:
        return {"model": self.model if self.alive() else None, "ctx": self.ctx, "cpu_layers": self.cpu_layers,
                "load_s": round(self.load_s, 1)}


def fullscreen() -> bool:
    """Läuft im Vordergrund etwas im Vollbild (Spiel, Film, Präsentation)?"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        s = ctypes.c_int()
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(s)):
            return False
        return s.value in (2, 3, 4)  # Vollbild-Programm, Direct3D-Vollbild, Präsentation
    except Exception:  # noqa: BLE001
        return False


LLM = Server()
atexit.register(LLM.kill)
