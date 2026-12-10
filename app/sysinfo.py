"""Arbeitsspeicher-Anzeige: RAM und „Commit“ (RAM + Auslagerungsdatei) sowie die größten Verbraucher."""
from __future__ import annotations

import json
import os
import subprocess

NOWIN = 0x08000000  # CREATE_NO_WINDOW


def memory() -> dict | None:
    """Werte in GB. warn = knapp (große Modelle laden könnte mit Fehler 1455 scheitern bzw. alles wird langsam)."""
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


def top_processes(n: int = 12) -> list[dict]:
    """Größte Verbraucher nach belegtem Speicher (privat), gleichnamige Prozesse zusammengefasst."""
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
        a = agg.setdefault(name, {"name": name, "gb": 0.0, "count": 0})
        a["gb"] += (r.get("PrivateMemorySize64") or 0) / 1024 ** 3
        a["count"] += 1
    res = sorted(agg.values(), key=lambda a: -a["gb"])[:n]
    for a in res:
        a["gb"] = round(a["gb"], 1)
    return res
