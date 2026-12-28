"""Downloads für den Chat (Update-Center → „Chat“): Laufzeit (llama.cpp), Sprachmodelle, Fotomodell und Bildprüfung.

Jede Datei hat feste Größe und SHA-256. Geladen wird in <Ziel>.part (fortsetzbar), geprüft und erst dann umbenannt."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

from .. import nvml
from ..config import MODELS_DIR, TAGGER_DIR

DIR = MODELS_DIR / "llm"
RUNTIME = DIR / "runtime"
BUILD = "b13368"
EXE = "llama-server.exe"
_GH = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/"
_HF = "https://huggingface.co/{}/resolve/main/{}?download=true"
FOTO = MODELS_DIR / "foto"
TAGGER = ("model.onnx", "selected_tags.csv")  # liegen im Ordner des Bild-Taggers, die Bildseite benutzt sie mit
# Das Modell für Fotos: Datei, Prüfsumme und Einstellungen stehen nur hier. Die andere Möglichkeit wäre Juggernaut XL v9: RunDiffusion/Juggernaut-XL-v9, Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors,
# lokal Juggernaut-XL_v9.safetensors, 7105348188 Bytes, c9e3e68f89b8e38689e1097d4be4573cf308de4e3fd044c64ca697bdb4aa8bca, CreativeML OpenRAIL-M, 30 Schritte, cfg 5.0
PHOTO = {"name": "RealVisXL V5.0", "by": "SG161222", "license": "OpenRAIL++", "repo": "SG161222/RealVisXL_V5.0", "source": "RealVisXL_V5.0_fp16.safetensors",
         "file": "RealVisXL_V5.0_fp16.safetensors", "size": 6938065488, "sha": "6a35a7855770ae9820a3c931d4964c3817b6d9e3c6f9c4dabb5b3a94e5643b80", "steps": 30, "cfg": 4.5}

PACKAGES = {
    "runtime": {
        "name": "Programm für Sprachmodelle", "need": True, "part": "chat", "disk": 1_550_000_000,
        "desc": "Lässt das Sprachmodell auf deiner Grafikkarte laufen (llama.cpp). Arbeitet nur auf diesem PC, ohne Internet.",
        "files": [
            (_GH + f"llama-{BUILD}-bin-win-cuda-12.4-x64.zip", f"llama-{BUILD}-bin-win-cuda-12.4-x64.zip", 389543210,
             "3295675782a69300436556f588fc56c3bd09200c6c9a259aca1114c0bcd56654"),
            (_GH + "cudart-llama-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip", 391443627,
             "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"),
        ],
    },
    "gemma26": {
        "name": "Sprachmodell", "short": "Gemma 4 26B", "need": True, "part": "chat", "license": "Apache 2.0", "by": "Google / Unsloth",
        "desc": "Damit denken und schreiben alle Figuren (Gemma 4 26B). Was nicht auf die Grafikkarte passt, rechnet der Prozessor mit.",
        "files": [
            (_HF.format("unsloth/gemma-4-26B-A4B-it-GGUF", "gemma-4-26B-A4B-it-UD-IQ4_XS.gguf"),
             "gemma-4-26B-A4B-it-UD-IQ4_XS.gguf", 13597177568,
             "babd1e389d386352f71600765d37390f7dc993fbfad6725caccf996ffe34aecf"),
        ],
    },
    "painted": {
        "name": "Sprachmodell für Geschichten", "short": "PaintedFantasy 24B", "need": False, "part": "rollenspiel", "license": "MIT", "by": "zerofata",
        "desc": "Schreibt im Rollenspiel lebendiger (PaintedFantasy 24B). Braucht rund 12 GB freien Grafikspeicher. Ohne dieses Paket übernimmt das Sprachmodell von oben auch die Geschichten.",
        "files": [
            (_HF.format("zerofata/MS3.2-PaintedFantasy-v4.1-24B-GGUF", "MS3.2-PaintedFantasy-v4.1-24B-IQ3_M.gguf"),
             "MS3.2-PaintedFantasy-v4.1-24B-IQ3_M.gguf", 10650950912,
             "ec084feca7b630e17dbdffdcc49cef07474350c0ff708be7a64eb7b2bd4d89ef"),
        ],
    },
    "foto": {
        "name": "Fotomodell", "need": False, "part": "bilder", "license": PHOTO["license"], "by": PHOTO["by"],
        "desc": f"Damit schicken dir die Figuren im Alltag Fotos und bekommen ein Profilbild ({PHOTO['name']}). Braucht rund 8 GB Grafikspeicher und dazu die Bildprüfung.",
        "files": [(_HF.format(PHOTO["repo"], PHOTO["source"]), PHOTO["file"], PHOTO["size"], PHOTO["sha"])],
    },
    "fotocheck": {
        "name": "Bildprüfung", "need": False, "part": "bilder", "license": "Apache 2.0", "by": "Falconsai, Marqo, SmilingWolf",
        "desc": "Prüft jedes Bild im Chat, bevor du es siehst: keine freizügigen Bilder, nur Erwachsene. Läuft nur auf diesem PC. Ohne sie gibt es im Chat keine Bilder. Für Bilder im Rollenspiel genügt sie, dort malt dein Bild-Modell.",
        "files": [
            (_HF.format("Falconsai/nsfw_image_detection", "model.safetensors"), "falconsai.safetensors", 343223968, "97b2ce64ec146884b37f98ee7944ca4891aa72f6827dc0cb10684a1cbecd5830"),
            (_HF.format("Marqo/nsfw-image-detection-384", "model.safetensors"), "marqo_384.safetensors", 22404720, "6bf2e0f64a1d20169736c2836e3a787b12379fdc08ba87f7d94a7a3d58eeefce"),
            (_HF.format("SmilingWolf/wd-vit-tagger-v3", TAGGER[0]), TAGGER[0], 378536310, "35f23693620b668f4d53fd3c62bf65e40af739bc52c7eb0fbc49258b58d065b6"),
            (_HF.format("SmilingWolf/wd-vit-tagger-v3", TAGGER[1]), TAGGER[1], 308468, "298633d94d0031d2081c0893f29c82eab7f0df00b08483ba8f29d1e979441217"),
        ],
    },
}
RESERVE = 1_000_000_000  # so viel bleibt auf dem Laufwerk mindestens frei
_dl: dict[str, dict] = {}
_lock = threading.Lock()


# ------------------------------------------------------------------ Stand
def blocked() -> str | None:
    """Warum der Chat auf diesem Rechner nicht geht (None = geht)."""
    if sys.platform != "win32":
        return "Der Chat läuft bisher nur unter Windows mit einer NVIDIA-Grafikkarte."
    if nvml.info() is None:
        from .. import gpu
        if not gpu.cuda_ok():
            return "Der Chat braucht eine NVIDIA-Grafikkarte."
    return None


def runtime_exe() -> Path:
    return RUNTIME / BUILD / EXE


def path(pid: str) -> Path:
    """Modelldatei eines Sprachmodells (bei anderen Paketen die erste Datei)."""
    return target(pid, PACKAGES[pid]["files"][0][1])


def target(pid: str, name: str) -> Path:
    return (RUNTIME if pid == "runtime" else TAGGER_DIR if name in TAGGER else FOTO if pid in ("foto", "fotocheck") else DIR) / name


def whole(pid: str, name: str) -> bool:
    """Liegt diese Datei vollständig da? (Die Prüfsumme wurde beim Herunterladen verglichen.)"""
    try:
        return target(pid, name).stat().st_size == next(f[2] for f in PACKAGES[pid]["files"] if f[1] == name)
    except OSError:
        return False


def installed(pid: str) -> bool:
    if pid == "runtime":
        return runtime_exe().is_file() and (RUNTIME / BUILD / "ggml-cuda.dll").is_file()
    return all(whole(pid, f[1]) for f in PACKAGES[pid]["files"])


def ready() -> bool:
    return blocked() is None and all(installed(k) for k, p in PACKAGES.items() if p["need"])


def active() -> bool:
    """Läuft gerade ein Download? (Neustart und Update warten darauf)"""
    return any(d["status"] in ("startet", "lädt", "prüft", "entpackt") for d in list(_dl.values()))


def _missing(pid: str) -> int:
    """Bytes, die noch zu laden sind (Teildateien zählen als vorhanden)."""
    n = 0
    for _, name, size, _sha in PACKAGES[pid]["files"]:
        t = target(pid, name)
        if t.is_file() and t.stat().st_size == size:
            continue
        part = t.with_name(name + ".part")
        n += size - (min(size, part.stat().st_size) if part.is_file() else 0)
    return n


def status() -> dict:
    out = []
    for pid, p in PACKAGES.items():
        ok = installed(pid)
        d = _dl.get(pid) or {}
        out.append({"id": pid, "name": p["name"], "desc": p["desc"], "need": p["need"], "part": p["part"], "installed": ok, "disk": 0 if ok else p.get("disk", 0),
                    "license": p.get("license"), "by": p.get("by"), "size": sum(f[2] for f in p["files"]),
                    "missing": 0 if ok else _missing(pid), "download": {k: v for k, v in d.items() if k != "cancel"}})
    return {"blocked": blocked(), "ready": ready(), "packages": out, "zips": sum(z.stat().st_size for z in _zips()),
            "free": shutil.disk_usage(MODELS_DIR).free, "reserve": RESERVE, "drive": Path(MODELS_DIR).resolve().drive}


# ------------------------------------------------------------------ Laden
def download(pid: str):
    if pid not in PACKAGES:
        raise ValueError("Unbekanntes Paket")
    if (why := blocked()):
        raise ValueError(why)
    with _lock:
        if installed(pid) or _dl.get(pid, {}).get("status") in ("startet", "lädt", "prüft", "entpackt"):
            return
        busy = [q for q, d in _dl.items() if d["status"] in ("startet", "lädt", "prüft", "entpackt")]
        need = sum(_missing(q) + PACKAGES[q].get("disk", 0) for q in [pid, *busy]) + RESERVE
        free = shutil.disk_usage(MODELS_DIR).free
        if free < need:
            raise ValueError(f"Zu wenig Platz auf dem Laufwerk: {free / 1e9:.1f} GB frei, gebraucht werden {need / 1e9:.1f} GB"
                             + (" (mit den laufenden Downloads)." if busy else "."))
        _dl[pid] = {"status": "startet", "done": 0, "total": sum(f[2] for f in PACKAGES[pid]["files"]), "speed": 0,
                    "file": "", "error": None, "cancel": False}
    threading.Thread(target=_download, args=(pid,), daemon=True).start()


def cancel(pid: str):
    if pid in _dl:
        _dl[pid]["cancel"] = True


def _sha256(p: Path, st: dict) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while chunk := fh.read(8 << 20):
            if st["cancel"]:
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


def _download(pid: str):
    from .. import notify
    from ..video import _fetch
    st, t0, p = _dl[pid], time.time(), PACKAGES[pid]
    try:
        base = 0
        for url, name, size, sha in p["files"]:
            dest = target(pid, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            st.update(file=name, status="lädt")

            def check(part: Path, _sha=sha, _name=name):
                st.update(status="prüft", speed=0)
                if _sha256(part, st) != _sha:
                    part.unlink(missing_ok=True)
                    raise RuntimeError(f"{_name}: Die Prüfsumme stimmt nicht. Die Datei wurde verworfen, bitte neu laden.")
            if not (dest.is_file() and dest.stat().st_size == size):
                _fetch("", name, dest, size, st, base, url=url, check=check)
            base += size
            st["done"] = base
        if pid == "runtime":
            st.update(status="entpackt", file="")
            _unpack([target(pid, f[1]) for f in p["files"]])
        st.update(status="fertig", speed=0, file="")
        notify.download_done(p["name"], t0)
    except InterruptedError:  # .part bleibt liegen – erneut starten setzt fort
        st.update(status="abgebrochen", speed=0)
    except Exception as e:  # noqa: BLE001
        st.update(status="fehler", error=str(e), speed=0)
        notify.download_done(p["name"], t0, str(e))


def _unpack(zips: list[Path]):
    """Programmdateien in einen neuen Ordner entpacken, kurz ausprobieren und erst dann an seinen Platz rücken.
    Eine ältere Laufzeit bleibt daneben liegen."""
    tmp = RUNTIME / f"{BUILD}.neu"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for z in zips:
        with zipfile.ZipFile(z) as zf:
            for m in zf.infolist():
                name = Path(m.filename.replace("\\", "/")).name  # nur der Dateiname: nichts landet außerhalb des Ordners
                if m.is_dir() or not name or not (name.lower().endswith((".dll", ".exe")) or name.upper().startswith("LICENSE")):
                    continue
                with zf.open(m) as src, open(tmp / name, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
    probe(tmp / EXE)
    final = RUNTIME / BUILD
    if final.exists():
        shutil.rmtree(final)
    os.replace(tmp, final)
    for z in zips:  # selbst geladen, wird nicht mehr gebraucht
        z.unlink(missing_ok=True)


def probe(exe: Path):
    """Startet das Programm überhaupt? Sonst eine verständliche Meldung."""
    try:
        r = subprocess.run([str(exe), "--version"], capture_output=True, timeout=60, cwd=exe.parent,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        raise RuntimeError(start_error(None, e)) from e
    if r.returncode:
        raise RuntimeError(start_error(r.returncode))


def start_error(code: int | None, err: OSError | None = None) -> str:
    c = (code or 0) & 0xFFFFFFFF
    if c in (0xC0000135, 0xC0000139):
        return ("Das Sprachmodell-Programm startet nicht: Es fehlt die „Microsoft Visual C++ Redistributable (x64)“. "
                "Sie ist kostenlos bei Microsoft erhältlich.")
    if err is not None and getattr(err, "winerror", 0) in (4551, 225, 1260):
        return "Windows hat das Sprachmodell-Programm blockiert (Smart App Control oder Virenschutz)."
    if err is not None:
        return f"Das Sprachmodell-Programm ließ sich nicht starten: {err}"
    return f"Das Sprachmodell-Programm hat sich beendet (Code {c:#x})."


# ------------------------------------------------------------------ Aufräumen
def _zips() -> list[Path]:
    """Entpackte Archive der Laufzeit, die nur noch Platz belegen."""
    if not installed("runtime"):
        return []
    return [t for f in PACKAGES["runtime"]["files"] if (t := RUNTIME / f[1]).is_file()]


def delete_zips():
    for z in _zips():
        z.unlink(missing_ok=True)


def delete(pid: str):
    if pid not in PACKAGES:
        raise ValueError("Unbekanntes Paket")
    if _dl.get(pid, {}).get("status") in ("startet", "lädt", "prüft", "entpackt"):
        raise RuntimeError("Das wird gerade heruntergeladen – erst den Download abbrechen.")
    if pid == "runtime":
        shutil.rmtree(RUNTIME / BUILD, ignore_errors=True)
    else:
        for f in PACKAGES[pid]["files"]:
            if f[1] not in TAGGER:  # den braucht auch die Bildseite
                target(pid, f[1]).unlink(missing_ok=True)
    for f in PACKAGES[pid]["files"]:
        t = target(pid, f[1])
        t.with_name(t.name + ".part").unlink(missing_ok=True)
    _dl.pop(pid, None)
