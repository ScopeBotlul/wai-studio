"""Hilfsmodelle (Freistellen, Szene-Erkennung, Objekte entfernen): Download-Zustand und Verwaltung fürs Update-Center.

Jedes Hilfsmodul (cutout, scene, erase) hat einen `Fetcher` für seinen Download und stellt bereit:
INFO (id, name, desc, size_mb), installed(), ensure_files(fetcher), FETCH, delete_files() und _lock/_session bzw. _model.
"""
from __future__ import annotations

import shutil
import threading
import urllib.request
from pathlib import Path


class Fetcher:
    """Download-Zustand eines Hilfsmodells: Fortschritt, letzter Fehler, Schutz gegen doppeltes Laden."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.lock = threading.Lock()  # nur ein Download gleichzeitig (Hintergrund oder beim ersten Aufruf)
        self.active = False
        self.bytes = 0  # bei eigenen Downloads (urllib) mitgezählt
        self.error: str | None = None

    def downloaded_mb(self) -> float:
        if not self.active:
            return 0.0
        mb = self.bytes / 1e6
        cache = self.folder / ".cache"  # huggingface_hub lädt in .incomplete-Dateien unter local_dir/.cache
        if cache.exists():
            for f in cache.rglob("*.incomplete"):
                try:
                    mb += f.stat().st_size / 1e6
                except OSError:
                    pass
        return round(mb, 1)

    def run(self, fn) -> None:
        """fn(self) lädt fehlende Dateien (muss vorhandene überspringen). Fehler werden gemerkt und weitergereicht."""
        with self.lock:
            self.active, self.bytes, self.error = True, 0, None
            try:
                fn(self)
            except Exception as e:
                self.error = str(e)
                raise
            finally:
                self.active, self.bytes = False, 0

    def start(self, fn) -> None:
        """Download im Hintergrund starten (nichts tun, wenn schon einer läuft)."""
        with _state_lock:
            if self.active:
                return
            self.active, self.error = True, None

        def bg():
            try:
                self.run(fn)
            except Exception:
                pass  # steht in self.error

        threading.Thread(target=bg, daemon=True, name=f"download-{self.folder.name}").start()


_state_lock = threading.Lock()


def fetch_url(urls: list[str], dest: Path, fetcher: Fetcher, min_bytes: int = 100_000) -> None:
    """Datei von der ersten funktionierenden Adresse nach dest laden (über .part-Datei, mit Fortschritt)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    start, last = fetcher.bytes, None
    for url in urls:
        fetcher.bytes = start
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WAI-Studio"})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    fetcher.bytes += len(chunk)
            if tmp.stat().st_size < min_bytes:
                raise RuntimeError("Datei unvollständig")
            tmp.replace(dest)
            return
        except Exception as e:
            last = e
            tmp.unlink(missing_ok=True)
    fetcher.bytes = start
    raise RuntimeError(f"{dest.name} konnte nicht heruntergeladen werden: {last}")


def fetch_hf(repo: str, file: str, folder: Path, fetcher: Fetcher) -> Path:
    """Datei aus einem Hugging-Face-Repo nach folder/file laden – direkt mit Fortschritt (neuere huggingface_hub-
    Versionen zeigen keinen messbaren Zwischenstand), notfalls über hf_hub_download."""
    dest = folder / file
    try:
        from huggingface_hub import hf_hub_url
        fetch_url([hf_hub_url(repo, file)], dest, fetcher)
    except Exception:
        from huggingface_hub import hf_hub_download
        hf_hub_download(repo, file, local_dir=folder)
    return dest


def remove_files(paths: list[Path], folder: Path) -> None:
    """Heruntergeladene Dateien und den huggingface-Zwischenordner löschen (andere Dateien im Ordner bleiben)."""
    for p in paths:
        p.unlink(missing_ok=True)
        p.with_name(p.name + ".part").unlink(missing_ok=True)
    shutil.rmtree(folder / ".cache", ignore_errors=True)
    try:
        folder.rmdir()  # nur wenn leer
    except OSError:
        pass


# ------------------------------------------------------------------ Verwaltung (Update-Center)
IDS = ("cutout", "scene", "erase", "upscale")


def _module(hid: str):
    if hid == "cutout":
        from . import cutout as m
    elif hid == "scene":
        from . import scene as m
    elif hid == "erase":
        from . import erase as m
    elif hid == "upscale":
        from . import upscaler as m
    else:
        raise KeyError(hid)
    return m


def entry(hid: str) -> dict:
    m = _module(hid)
    f = m.FETCH
    return {**m.INFO, "installed": m.installed(), "downloading": f.active, "downloaded_mb": f.downloaded_mb(),
            "error": f.error}


def list_all() -> list[dict]:
    return [entry(h) for h in IDS]


def download(hid: str) -> dict:
    m = _module(hid)
    if not m.installed():
        m.FETCH.start(m.ensure_files)
    return entry(hid)


def delete(hid: str) -> dict:
    """Dateien löschen; ValueError (deutsch), wenn das Modell gerade lädt oder rechnet."""
    m = _module(hid)
    if m.FETCH.active:
        raise ValueError(f"{m.INFO['name']} wird gerade heruntergeladen – bitte warten.")
    if not m._lock.acquire(blocking=False):
        raise ValueError(f"{m.INFO['name']} wird gerade benutzt – bitte kurz warten.")
    m._lock.release()
    m.release()  # Sitzung/Modell aus dem Speicher, damit die Dateien frei sind
    if not m.FETCH.lock.acquire(blocking=False):
        raise ValueError(f"{m.INFO['name']} wird gerade heruntergeladen – bitte warten.")
    try:
        m.delete_files()
    finally:
        m.FETCH.lock.release()
    m.FETCH.error = None
    return entry(hid)
