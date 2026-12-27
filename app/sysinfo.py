"""Arbeitsspeicher-Anzeige: RAM und „Commit“ (RAM + Auslagerungsdatei) sowie die größten Verbraucher."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from .config import MODELS_DIR

NOWIN = 0x08000000  # CREATE_NO_WINDOW


def memory() -> dict | None:
    """Werte in GB. warn = knapp (große Modelle laden könnte mit Fehler 1455 scheitern bzw. alles wird langsam)."""
    if sys.platform == "darwin":
        return _memory_mac()
    if os.name != "nt":
        return None
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong),
                        ("ap", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                        ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ave", ctypes.c_ulonglong)]
        m = MS()
        m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    except Exception:  # noqa: BLE001
        return None
    g = 1024 ** 3  # wie im Task-Manager
    d = {"total": round(m.tp / g, 1), "used": round((m.tp - m.ap) / g, 1), "free": round(m.ap / g, 1),
         "commit_total": round(m.tpf / g, 1), "commit_free": round(m.apf / g, 1)}
    d["warn"] = d["commit_free"] < 10 or d["free"] < 2.5
    return d


_mac_cache: list = [0.0, None]


def _memory_mac() -> dict | None:
    """Mac: gesamt ohne Hilfsprogramm (sysconf), „frei“ = freie + wieder verwendbare Seiten aus vm_stat (wie
    „Speicherdruck“ grob). Eine Auslagerungsdatei mit fester Grenze gibt es dort nicht – daher keine commit-Werte.
    Höchstens alle 10 s neu: jeder Start eines Hilfsprogramms schreibt auf neueren macOS-Versionen eine
    „MallocStackLogging“-Zeile ins Terminal."""
    import time
    if time.time() - _mac_cache[0] < 10 and _mac_cache[1] is not None:
        return dict(_mac_cache[1])
    try:
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        total = 0
    try:
        if not total:
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout)
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    page = int((re.search(r"page size of (\d+)", vm) or [0, 16384])[1])
    pages = {k.strip().lower(): int(v) for k, v in re.findall(r"^([^:]+):\s+(\d+)\.", vm, re.M)}
    free = sum(pages.get(k, 0) for k in ("pages free", "pages inactive", "pages speculative", "pages purgeable")) * page
    g = 1024 ** 3
    d = {"total": round(total / g, 1), "used": round((total - free) / g, 1), "free": round(free / g, 1)}
    d["warn"] = d["free"] < 2.5
    _mac_cache[:] = [time.time(), d]
    return dict(d)


def _top_mac(n: int) -> list[dict]:
    try:
        out = subprocess.run(["ps", "-axo", "pid=,rss=,comm=,args="], capture_output=True, text=True,
                             errors="replace", timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    me, agg = os.getpid(), {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 3:
            continue
        pid, rss, comm = int(parts[0]), int(parts[1]) * 1024, os.path.basename(parts[2])
        args = (parts[3] if len(parts) > 3 else "").lower()
        if rss < 150 * 1024 ** 2:
            continue
        name = comm
        if pid == me:
            name = "WAI Studio (dieses Fenster)"
        elif "python" in comm.lower() and "run.py" in args:
            name = "WAI Studio"
        a = agg.setdefault(name, {"name": name, "gb": 0.0, "count": 0})
        a["gb"] += rss / 1024 ** 3
        a["count"] += 1
    res = sorted(agg.values(), key=lambda a: -a["gb"])[:n]
    for a in res:
        a["gb"] = round(a["gb"], 1)
    return res


def top_processes(n: int = 12) -> list[dict]:
    """Größte Verbraucher nach belegtem Speicher (privat), gleichnamige Prozesse zusammengefasst."""
    if sys.platform == "darwin":
        return _top_mac(n)
    if os.name != "nt":
        return []
    # Win32_Process statt Get-Process: liefert die Befehlszeile, damit „python“ als WAI Studio / ComfyUI erkennbar wird
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.PrivatePageCount -gt 150MB } | "
          "Select-Object @{n='Id';e={$_.ProcessId}}, @{n='ProcessName';e={$_.Name -replace '\\.exe$',''}}, "
          "@{n='PrivateMemorySize64';e={$_.PrivatePageCount}}, CommandLine | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             errors="replace", timeout=30, creationflags=NOWIN).stdout
        rows = json.loads(out or "[]")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if isinstance(rows, dict):
        rows = [rows]
    me = os.getpid()
    agg: dict[str, dict] = {}
    for r in rows:
        name = r.get("ProcessName") or "?"
        cmd = (r.get("CommandLine") or "").lower()
        if r.get("Id") == me:
            name = "WAI Studio (dieses Fenster)"
        elif name.startswith("python") and "run.py" in cmd and "--child" in cmd:
            name = "WAI Studio (anderes Fenster)"
        elif name.startswith("python") and "comfyui" in cmd:
            name = "ComfyUI"
        elif name == "llama-server" and str(MODELS_DIR / "llm").lower() in cmd:
            name = "WAI Studio (Sprachmodell)"
        a = agg.setdefault(name, {"name": name, "gb": 0.0, "count": 0})
        a["gb"] += (r.get("PrivateMemorySize64") or 0) / 1024 ** 3
        a["count"] += 1
    res = sorted(agg.values(), key=lambda a: -a["gb"])[:n]
    for a in res:
        a["gb"] = round(a["gb"], 1)
    return res
