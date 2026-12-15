"""Bild-Info: alles, was in einer Bilddatei steckt – für den Tab „Bild-Info“ (und als Ergänzung beim Import).

- Datei: Format, Größe, Farbmodus, Dateigröße
- alle Text-Metadaten (PNG-Textblöcke, EXIF-Benutzerkommentar von JPEG/WebP aus A1111/Forge)
- ComfyUI (Textblock „prompt“) und NovelAI („Comment“) in dieselbe Form wie WAI-Parameter übersetzt
"""
from __future__ import annotations

import json

TEXT_MAX = 60000  # so viel Text pro Metadaten-Eintrag wird mitgeschickt (ComfyUI-Workflows können riesig sein)
_SKIP = {"icc_profile", "exif", "xmp", "dpi", "gamma", "transparency", "chromaticity", "srgb", "aspect", "duration",
         "loop", "background", "progression", "progressive", "jfif", "jfif_version", "jfif_unit", "jfif_density",
         "adobe", "adobe_transform", "photoshop", "interlace", "compression"}


def user_comment(img) -> str:
    """EXIF-Benutzerkommentar (dort speichern A1111/Forge die Parameter bei JPEG und WebP)."""
    try:
        ex = img.getexif()
        raw = ex.get_ifd(0x8769).get(0x9286) or ex.get(0x9286)
    except Exception:  # noqa: BLE001 – kaputtes EXIF
        return ""
    if not raw:
        return ""
    if isinstance(raw, str):
        return raw.strip("\x00 ").strip()
    head, body = raw[:8], raw[8:]
    if head.startswith(b"UNICODE"):
        # piexif schreibt UTF-16 BE; manche Programme LE – an den Nullbytes erkennen
        enc = "utf-16-le" if len(body) > 1 and body[0] != 0 and body[1] == 0 else "utf-16-be"
        txt = body.decode(enc, "replace")
    elif head.startswith(b"ASCII"):
        txt = body.decode("latin-1", "replace")
    else:
        txt = raw.decode("utf-8", "replace")
    return txt.strip("\x00 ").strip()


def _texts(img, info: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in info.items():
        if str(k).lower() in _SKIP:
            continue
        if isinstance(v, bytes):
            try:
                v = v.decode("utf-8")
            except UnicodeDecodeError:
                continue
        if isinstance(v, str) and v.strip():
            out[str(k)] = v if len(v) <= TEXT_MAX else v[:TEXT_MAX] + " …"
    uc = user_comment(img)
    if uc and "parameters" not in out:
        out["EXIF Benutzerkommentar"] = uc[:TEXT_MAX]
    try:
        ex = img.getexif()
        for tag, name in ((0x0131, "EXIF Software"), (0x010E, "EXIF Beschreibung"), (0x013B, "EXIF Urheber"),
                          (0x0132, "EXIF Datum")):
            v = ex.get(tag)
            if isinstance(v, bytes):
                v = v.decode("utf-8", "replace")
            if isinstance(v, str) and v.strip("\x00 ").strip():
                out.setdefault(name, v.strip("\x00 ").strip())
    except Exception:  # noqa: BLE001
        pass
    return out


# ---------------------------------------------------------------- ComfyUI
def _node_text(nodes: dict, ref, depth: int = 0) -> str:
    """Text hinter einem Eingang verfolgen (CLIPTextEncode, Verkettungen, einfache Text-Knoten)."""
    if depth > 12:
        return ""
    if isinstance(ref, str):
        return ref
    if not (isinstance(ref, list) and ref and str(ref[0]) in nodes):
        return ""
    n = nodes[str(ref[0])]
    inp = n.get("inputs") or {}
    for key in ("text", "text_g", "prompt", "string", "value", "text_positive", "positive", "conditioning",
                "conditioning_1", "conditioning_to", "clip_text"):
        if key in inp:
            t = _node_text(nodes, inp[key], depth + 1)
            if t:
                if "text_l" in inp and key == "text_g":
                    tl = _node_text(nodes, inp["text_l"], depth + 1)
                    if tl and tl != t:
                        t = f"{t}\n{tl}"
                return t
    return ""


def _follow(nodes: dict, ref, want: tuple[str, ...], depth: int = 0):
    """Vom Eingang rückwärts zum ersten Knoten, dessen Klasse eines der Stichwörter enthält."""
    if depth > 30 or not (isinstance(ref, list) and ref and str(ref[0]) in nodes):
        return None
    n = nodes[str(ref[0])]
    ct = str(n.get("class_type", "")).lower()
    if any(w in ct for w in want):
        return n
    for key in ("model", "samples", "latent_image", "latent", "positive", "conditioning", "clip", "image", "images"):
        v = (n.get("inputs") or {}).get(key)
        hit = _follow(nodes, v, want, depth + 1)
        if hit:
            return hit
    return None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def comfy(prompt_json: str) -> dict | None:
    try:
        nodes = json.loads(prompt_json)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(nodes, dict):
        return None
    nodes = {str(k): v for k, v in nodes.items() if isinstance(v, dict)}
    samplers = [n for n in nodes.values() if "sampler" in str(n.get("class_type", "")).lower()
                and isinstance(n.get("inputs"), dict) and ("positive" in n["inputs"] or "seed" in n["inputs"]
                                                          or "noise_seed" in n["inputs"])]
    out: dict = {"prompt": "", "negative": "", "loras": []}
    if samplers:
        s = samplers[0]["inputs"]
        out["prompt"] = _node_text(nodes, s.get("positive")).strip()
        out["negative"] = _node_text(nodes, s.get("negative")).strip()
        for k, src in (("seed", "seed"), ("seed", "noise_seed"), ("steps", "steps"), ("cfg", "cfg")):
            if out.get(k) is None and _num(s.get(src)) is not None:
                out[k] = s[src]
        if isinstance(s.get("sampler_name"), str):
            out["sampler"] = s["sampler_name"] + (f" ({s['scheduler']})" if isinstance(s.get("scheduler"), str) else "")
        lat = _follow(nodes, s.get("latent_image"), ("emptylatent", "latent"))
        if lat:
            w, h = _num((lat.get("inputs") or {}).get("width")), _num((lat.get("inputs") or {}).get("height"))
            if w and h:
                out["width"], out["height"] = int(w), int(h)
    for n in nodes.values():
        ct, inp = str(n.get("class_type", "")), n.get("inputs") or {}
        if "checkpointloader" in ct.lower() and isinstance(inp.get("ckpt_name"), str):
            out.setdefault("checkpoint", inp["ckpt_name"])
        if "lora" in ct.lower() and isinstance(inp.get("lora_name"), str):
            out["loras"].append({"name": inp["lora_name"], "weight": _num(inp.get("strength_model")) or 1.0})
    if not (out["prompt"] or out.get("checkpoint") or out["loras"]):
        return None
    return out


# ---------------------------------------------------------------- NovelAI
def novelai(texts: dict) -> dict | None:
    if "novelai" not in (texts.get("Software", "") + texts.get("Source", "")).lower():
        return None
    try:
        c = json.loads(texts.get("Comment") or "{}")
    except Exception:  # noqa: BLE001
        c = {}
    out = {"prompt": c.get("prompt") or texts.get("Description", ""), "negative": c.get("uc", ""), "loras": []}
    for k, src in (("seed", "seed"), ("steps", "steps"), ("cfg", "scale"), ("width", "width"), ("height", "height")):
        if _num(c.get(src)) is not None:
            out[k] = c[src]
    if isinstance(c.get("sampler"), str):
        out["sampler"] = c["sampler"]
    return out


def describe(img, info: dict, size_bytes: int) -> dict:
    """Datei-Angaben, Metadaten-Texte und erkannte Fremdformate."""
    texts = _texts(img, info)
    meta = {"format": img.format or "", "width": img.width, "height": img.height, "mode": img.mode,
            "bytes": size_bytes, "frames": getattr(img, "n_frames", 1), "texts": texts}
    out = {"meta": meta}
    if "prompt" in texts and texts["prompt"].lstrip().startswith("{"):
        c = comfy(texts["prompt"])
        if c:
            out["comfy"] = c
    nai = novelai(texts)
    if nai:
        out["novelai"] = nai
    return out
