"""Grafik-Beschleunigung: NVIDIA-Grafikkarte (CUDA) unter Windows, Apple-Chip (MPS) auf dem Mac.

Unter Windows verhält sich alles wie bisher – die Mac-Zweige greifen nur, wenn keine NVIDIA-Karte da ist und
PyTorch den Apple-Chip meldet."""
from __future__ import annotations

import functools
import subprocess
import sys

IS_MAC = sys.platform == "darwin"


def cuda_ok() -> bool:
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:  # noqa: BLE001
        return False


def mps_ok() -> bool:
    try:
        import torch
        return bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
    except Exception:  # noqa: BLE001
        return False


def empty_cache():
    """Freigegebenen Grafikspeicher zurückgeben (NVIDIA bzw. Apple-Chip)."""
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif mps_ok():
            torch.mps.empty_cache()
    except Exception:  # noqa: BLE001
        pass


@functools.lru_cache(maxsize=1)
def mac_chip() -> str:
    try:
        out = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        return out or "Apple-Chip"
    except Exception:  # noqa: BLE001
        return "Apple-Chip"


def info() -> dict | None:
    """Name und Speicher für die Anzeige oben. Auf dem Mac teilen sich Programm und Modell den Arbeitsspeicher –
    „gesamt“ ist dort der Teil, den macOS dem Grafikteil höchstens gibt."""
    from . import nvml
    n = nvml.info()  # ohne PyTorch: dessen Abfrage belegt selbst dauerhaft Grafikspeicher
    if n and cuda_ok():
        return {"name": n["name"], "vram_used_gb": round(n["used"] / 1e9, 1), "vram_total_gb": round(n["total"] / 1e9, 1)}
    try:
        import torch
    except Exception:  # noqa: BLE001
        return None
    if torch.cuda.is_available():
        free, total = torch.cuda.mem_get_info()
        return {"name": torch.cuda.get_device_name(0),
                "vram_used_gb": round((total - free) / 1e9, 1), "vram_total_gb": round(total / 1e9, 1)}
    if mps_ok():
        try:
            used = torch.mps.driver_allocated_memory()
            total = torch.mps.recommended_max_memory() if hasattr(torch.mps, "recommended_max_memory") else 0
        except Exception:  # noqa: BLE001
            used, total = 0, 0
        return {"name": mac_chip(), "vram_used_gb": round(used / 1e9, 1), "vram_total_gb": round(total / 1e9, 1),
                "shared": True}
    return None
