"""Bild-Infos aus A1111 / Forge / reForge („parameters“-Text) in WAI-Einstellungen übersetzen."""
from __future__ import annotations

import re
from pathlib import Path

from .models import _scan, checkpoint_dirs, lora_dirs

_KV = re.compile(r'\s*([\w][\w \-/\.]*?):\s*("(?:\\.|[^\\"])*"|[^,]*)(?:,|$)')
_LORA = re.compile(r"<lora:([^:>]+)(?::([-0-9.]+))?(?::[^>]*)?>", re.I)
_NUM = re.compile(r"-?\d+(\.\d+)?")
# Schlüssel, die nach einem ungequoteten „Lora: a:0.8, b:0.6“ folgen können und nicht zur LoRA-Liste gehören
_KNOWN = {"Steps", "Sampler", "Schedule type", "CFG scale", "Seed", "Size", "Model", "Model hash", "VAE", "VAE hash",
          "Mode", "Denoising strength", "Clip skip", "Version", "Variation seed", "Variation seed strength",
          "Lora hashes", "TI hashes", "Eta", "ENSD", "Hashes"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def split(text: str) -> tuple[str, str, dict]:
    """parameters-Text -> (Prompt, Negativ, {Schlüssel: Wert})."""
    lines = (text or "").strip().splitlines()
    kv: dict[str, str] = {}
    if lines and re.match(r"^\s*Steps:\s*\d", lines[-1]):
        in_lora = False
        for m in _KV.finditer(lines.pop()):
            k, v = m.group(1).strip(), m.group(2).strip()
            quoted = v.startswith('"') and v.endswith('"') and len(v) > 1
            if quoted:
                v = v[1:-1].replace('\\"', '"').replace("\\n", "\n")
            elif in_lora and _NUM.fullmatch(v) and k not in _KNOWN and not k.startswith(("Hires", "ADetailer")):
                kv["Lora"] += f", {k}:{v}"  # weitere LoRA aus „Lora: a:0.8, b:0.6“ (ohne Anführungszeichen)
                continue
            in_lora = k == "Lora" and not quoted
            kv[k] = v
    prompt, neg, in_neg = [], [], False
    for ln in lines:
        if ln.startswith("Negative prompt:"):
            in_neg = True
            ln = ln[len("Negative prompt:"):].strip()
        (neg if in_neg else prompt).append(ln)
    return "\n".join(prompt).strip(), "\n".join(neg).strip(), kv


def _num(v, cast=float, default=None):
    try:
        return cast(float(v)) if cast is int else cast(v)
    except (TypeError, ValueError):
        return default


def _sampler(name: str, schedule: str, known: list[str]) -> tuple[str | None, str | None]:
    name = (name or "").strip()
    if not name:
        return None, None
    sched = (schedule or "").strip().lower()
    base = re.sub(r"\s+karras$", "", name, flags=re.I)
    karras = name.lower().endswith("karras") or sched == "karras"
    tries = [f"{base} Karras", base] if karras else [base, f"{base} Karras"]
    lk = {k.lower(): k for k in known}
    for t in tries:
        if t.lower() in lk:
            note = None if t.lower() == (f"{base} Karras" if karras else base).lower() else \
                f"Sampler „{name}{' / ' + schedule if schedule else ''}“ gibt es hier nicht genau – nutze „{lk[t.lower()]}“."
            return lk[t.lower()], note
    return "Euler a", f"Sampler „{name}“ gibt es hier nicht – nutze „Euler a“."


def _match(name: str, items: dict[str, tuple[Path, bool]]) -> str | None:
    rel = name.replace("\\", "/").strip()
    if rel.lower().endswith(".safetensors"):
        rel = rel[:-len(".safetensors")]
    n = _norm(rel.rsplit("/", 1)[-1])  # „chars/miku_v2“ → Dateiname zählt
    if not n:
        return None
    exact = [key for key in items if _norm(Path(key).stem) == n]
    if exact:  # bei mehreren gleichnamigen: der mit passendem Unterordner
        return next((key for key in exact if _norm(key[:-len(Path(key).suffix)]) == _norm(rel)), exact[0])
    if len(n) < 6:
        return None
    near = [(abs(len(k) - len(n)), key) for key in items  # z. B. „Name_v2“ vs. „Name“: der ähnlichste gewinnt
            if len(k := _norm(Path(key).stem)) >= 6 and (k.startswith(n) or n.startswith(k))]
    return min(near)[1] if near else None


def to_params(text: str, samplers: list[str]) -> dict | None:
    """Übersetzt A1111-Parameter; gibt None zurück, wenn der Text nicht danach aussieht."""
    prompt, neg, kv = split(text)
    if not kv and "<lora:" not in prompt:
        return None
    notes: list[str] = []
    lora_items = _scan(lora_dirs())
    loras, missing, seen = [], [], set()

    def add_lora(name, w):
        hit = _match(name, lora_items)
        stem = hit and _norm(Path(hit).stem)
        if hit and hit not in seen and stem not in seen:  # gleiche LoRA aus <lora:…> und „Lora:“ nur einmal
            seen.update((hit, stem))
            loras.append({"name": hit, "weight": round(_num(w, float, 1.0), 2)})
        elif not hit and name not in missing:
            missing.append(name)

    for m in _LORA.finditer(prompt):
        add_lora(m.group(1), m.group(2) or 1)
    prompt = re.sub(r"\s*,?\s*,", ",", _LORA.sub("", prompt)).strip(" ,\n")
    for part in (kv.get("Lora") or "").split(","):  # WAI-eigenes Format „Name:Gewicht, …“
        if ":" in part:
            n, w = part.rsplit(":", 1)
            add_lora(n.strip(), w)

    out: dict = {"prompt": prompt, "negative": neg, "loras": loras}
    if missing:
        notes.append("LoRA nicht installiert: " + ", ".join(missing))
    if kv.get("Steps"):
        out["steps"] = _num(kv["Steps"], int)
    s, note = _sampler(kv.get("Sampler", ""), kv.get("Schedule type", ""), samplers)
    if s:
        out["sampler"] = s
    if note:
        notes.append(note)
    if kv.get("CFG scale"):
        out["cfg"] = _num(kv["CFG scale"])
    if kv.get("Seed"):
        out["seed"] = _num(kv["Seed"], int)
    m = re.match(r"(\d+)\s*x\s*(\d+)", kv.get("Size", ""))
    if m:
        out["width"], out["height"] = int(m.group(1)), int(m.group(2))
    if kv.get("Hires upscale"):
        out["hires"] = {"scale": _num(kv["Hires upscale"], float, 1.5),
                        "steps": _num(kv.get("Hires steps") or 0, int, 0) or out.get("steps", 15),
                        "denoise": _num(kv.get("Denoising strength"), float, 0.4)}
    else:
        out["hires"] = None
    if kv.get("ADetailer model"):
        out["facefix"] = {"on": True, "strength": _num(kv.get("ADetailer denoising strength"), float, 0.4),
                          "conf": _num(kv.get("ADetailer confidence"), float, 0.3),
                          "padding": _num(kv.get("ADetailer inpaint padding"), int, 32),
                          "blur": _num(kv.get("ADetailer mask blur"), int, 4),
                          "dilate": abs(_num(kv.get("ADetailer dilate erode") or kv.get("ADetailer dilate/erode"), int, 4)),
                          "prompt": kv.get("ADetailer prompt", "")}
        if "face" not in kv["ADetailer model"].lower():
            notes.append(f"ADetailer-Modell „{kv['ADetailer model']}“ – hier gibt es nur den Gesichts-Fix.")
    else:
        out["facefix"] = {"on": False}
    if kv.get("Model"):
        hit = _match(kv["Model"], _scan(checkpoint_dirs()))
        if hit:
            out["checkpoint"] = hit
        else:
            notes.append(f"Modell „{kv['Model']}“ ist nicht installiert – aktuelles Modell bleibt.")
    if kv.get("Clip skip") and kv["Clip skip"] not in ("1", "2"):
        notes.append(f"Clip skip {kv['Clip skip']} wird nicht unterstützt.")
    ver = kv.get("Version") or ""
    src = "Forge" if re.match(r"f\d", ver) or "forge" in ver.lower() else "A1111"
    return {"params": out, "notes": notes, "source": src, "missing_loras": missing, "raw": kv}
