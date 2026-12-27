"""NVIDIA-Grafikkarte direkt über den Treiber abfragen (nvml.dll).

Anders als torch.cuda.mem_get_info() legt das keinen CUDA-Kontext an (der belegt dauerhaft mehrere hundert MB
Grafikspeicher) und startet anders als nvidia-smi kein Hilfsprogramm. Bei mehreren Karten ist nicht sicher, welche
PyTorch benutzt – dann None, und der Aufrufer fragt wie bisher PyTorch."""
from __future__ import annotations

import ctypes
import os
import sys
import threading

_lock = threading.Lock()
_state: dict = {"tried": False, "lib": None, "dev": None}


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Util(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _open():
    """Treiber-Bibliothek einmal laden (None = keine NVIDIA-Karte, mehrere Karten oder alter Treiber)."""
    with _lock:
        if _state["tried"]:
            return _state["lib"]
        _state["tried"] = True
        if sys.platform == "darwin":
            return None
        try:
            if os.name == "nt":  # nur aus dem Systemordner, nie aus dem Arbeitsordner
                lib = ctypes.WinDLL(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll"))
            else:
                lib = ctypes.CDLL("libnvidia-ml.so.1")
            if lib.nvmlInit_v2():
                return None
            n, dev = ctypes.c_uint(), ctypes.c_void_p()
            if lib.nvmlDeviceGetCount_v2(ctypes.byref(n)) or n.value != 1:
                return None
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)):
                return None
            _state.update(lib=lib, dev=dev)
        except (OSError, AttributeError):
            return None
        return _state["lib"]


def info() -> dict | None:
    """Name, Speicher in Byte und Auslastung in Prozent."""
    lib = _open()
    if lib is None:
        return None
    mem, util, name = _Mem(), _Util(), ctypes.create_string_buffer(96)
    if lib.nvmlDeviceGetMemoryInfo(_state["dev"], ctypes.byref(mem)):
        return None
    lib.nvmlDeviceGetName(_state["dev"], name, 96)
    load = None if lib.nvmlDeviceGetUtilizationRates(_state["dev"], ctypes.byref(util)) else int(util.gpu)
    return {"name": name.value.decode("utf-8", "replace"), "total": mem.total, "free": mem.free, "used": mem.used,
            "load": load}
