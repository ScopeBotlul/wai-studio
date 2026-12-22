"""Civitai-API: Anmeldung (API-Key), LoRA-Suche mit Kompatibilitätsfilter, Modellinfos."""
from __future__ import annotations

import json
import re

import requests

from .config import COMPATIBLE_BASE_MODELS, OPTIONAL_BASE_MODELS, WAI_MODEL_ID, load_config

LORA_TYPES = ["LORA", "LoCon", "DoRA"]
UA = {"User-Agent": "WAI-Studio/1.0"}


class CivitaiError(Exception):
    pass


def _base(cfg: dict) -> str:
    return (cfg.get("civitai_base_url") or "https://civitai.red").rstrip("/")


def _headers(cfg: dict, key: str | None = None) -> dict:
    h = dict(UA)
    k = key if key is not None else cfg.get("civitai_api_key")
    if k:
        h["Authorization"] = f"Bearer {k}"
    return h


def _get(path: str, params=None, cfg: dict | None = None, key: str | None = None, timeout=25):
    cfg = cfg or load_config()
    url = f"{_base(cfg)}/api/v1/{path.lstrip('/')}"
    try:
        r = requests.get(url, params=params, headers=_headers(cfg, key), timeout=timeout)
    except requests.RequestException as e:
        raise CivitaiError(f"Civitai nicht erreichbar: {e}") from e
    if r.status_code == 401:
        raise CivitaiError("Nicht autorisiert – API-Key ungültig oder abgelaufen.")
    if r.status_code >= 400:
        raise CivitaiError(f"Civitai-Fehler {r.status_code}: {r.text[:200]}")
    try:
        return r.json()
    except ValueError as e:
        raise CivitaiError("Civitai hat keine gültige Antwort geliefert") from e


def verify_key(key: str, base_url: str) -> dict:
    cfg = dict(load_config(), civitai_base_url=base_url)
    data = _get("me", cfg=cfg, key=key)
    return {"username": data.get("username") or data.get("name") or f"User {data.get('id', '?')}",
            "id": data.get("id"), "tier": data.get("tier")}


def thumb(url: str, width: int = 450) -> str:
    if not url:
        return url
    if re.search(r"/width=\d+/", url):
        return re.sub(r"/width=\d+/", f"/width={width}/", url)
    if "/original=true/" in url:
        return url.replace("/original=true/", f"/width={width}/")
    return url


def installed_version_ids() -> set[int]:
    """Civitai-Versionen aller LoRAs – eigener Ordner samt Unterordnern und eingebundene LoRA-Ordner."""
    from .models import lora_dirs
    ids, seen = set(), set()
    for d in lora_dirs():
        try:
            metas = list(d.rglob("*.civitai.json"))
        except OSError:
            continue
        for meta in metas:
            if meta in seen:
                continue
            seen.add(meta)
            try:
                ids.add(int(json.loads(meta.read_text(encoding="utf-8")).get("versionId") or 0))
            except Exception:
                pass
    ids.discard(0)
    return ids


def compatible_bases(include_noobai: bool) -> list[str]:
    return COMPATIBLE_BASE_MODELS + (OPTIONAL_BASE_MODELS if include_noobai else [])


def _norm_image(img: dict) -> dict:
    return {
        "url": thumb(img.get("url", "")),
        "full": thumb(img.get("url", ""), 1024),
        "type": img.get("type", "image"),
        "nsfwLevel": img.get("nsfwLevel", 1),
        "width": img.get("width"),
        "height": img.get("height"),
        "prompt": (img.get("meta") or {}).get("prompt") if isinstance(img.get("meta"), dict) else None,
    }


def normalize_model(m: dict, bases: list[str], installed: set[int], show_nsfw: bool) -> dict | None:
    versions = []
    for v in m.get("modelVersions", []):
        if v.get("baseModel") not in bases:
            continue  # nur WAI-kompatible Versionen anzeigen
        files = [f for f in v.get("files", []) if f.get("name", "").endswith(".safetensors")]
        if not files:
            continue
        f = next((f for f in files if f.get("primary")), files[0])
        # Video-LoRAs (Wan 2.2 14B) bestehen oft aus zwei Dateien (High/Low Noise) in einer Version
        all_files = [{"name": x["name"], "sizeKB": x.get("sizeKB", 0), "downloadUrl": x.get("downloadUrl")}
                     for x in files if x.get("type", "Model") == "Model"]
        imgs = [_norm_image(i) for i in v.get("images", [])]
        if not show_nsfw:
            imgs = [i for i in imgs if (i["nsfwLevel"] or 1) <= 1]
        versions.append({
            "id": v["id"],
            "name": v.get("name"),
            "baseModel": v.get("baseModel"),
            "trainedWords": v.get("trainedWords") or [],
            "file": {"name": f["name"], "sizeKB": f.get("sizeKB", 0),
                     "downloadUrl": f.get("downloadUrl") or v.get("downloadUrl")},
            "files": all_files or [{"name": f["name"], "sizeKB": f.get("sizeKB", 0),
                                    "downloadUrl": f.get("downloadUrl") or v.get("downloadUrl")}],
            "images": imgs,
            "installed": v["id"] in installed,
            "description": v.get("description") or "",
        })
    if not versions:
        return None
    return {
        "id": m["id"],
        "name": m.get("name"),
        "type": m.get("type"),
        "nsfw": bool(m.get("nsfw")),
        "creator": (m.get("creator") or {}).get("username"),
        "tags": m.get("tags", [])[:8],
        "stats": {k: (m.get("stats") or {}).get(k, 0) for k in ("downloadCount", "thumbsUpCount", "rating")},
        "description": m.get("description") or "",
        "versions": versions,
    }


def video_bases(model: str = "") -> list[str]:
    from .video import MODELS
    if model in MODELS:
        return MODELS[model]["civitai_bases"]
    return [b for m in MODELS.values() for b in m["civitai_bases"]]


def search_loras(query: str = "", sort: str = "Most Downloaded", period: str = "AllTime",
                 cursor: str | None = None, limit: int = 24, tag: str = "", username: str = "",
                 video: str = "", nsfw: bool | None = None) -> dict:
    cfg = load_config()
    # video: "" = Bild-LoRAs (WAI/SDXL); "all"/Modell-ID = Video-LoRAs (Wan 2.2)
    bases = video_bases("" if video == "all" else video) if video else compatible_bases(cfg.get("include_noobai", False))
    show_nsfw = bool(cfg.get("show_nsfw")) if nsfw is None else nsfw  # das Handy hat einen eigenen Umschalter
    params: list[tuple[str, str]] = [("limit", str(limit)), ("nsfw", "true" if show_nsfw else "false")]
    if sort == "Relevance" and query:
        pass  # ohne sort/period sortiert Civitai nach Treffergüte. Mit Sortierung findet die Suche manche Begriffe
        # nicht (z. B. „blue archive“ → die beliebtesten LoRAs überhaupt), andere schon.
    else:
        params += [("sort", "Most Downloaded" if sort == "Relevance" else sort), ("period", period)]
    params += [("types", t) for t in LORA_TYPES]
    params += [("baseModels", b) for b in bases]
    if query:
        params.append(("query", query))
    if tag:
        params.append(("tag", tag))
    if username:
        params.append(("username", username))
    if cursor:
        params.append(("cursor", cursor))
    data = _get("models", params=params, cfg=cfg)
    if video:
        from .video import installed_version_ids as video_installed
        installed = video_installed()
    else:
        installed = installed_version_ids()
    items = [n for n in (normalize_model(m, bases, installed, show_nsfw) for m in data.get("items", [])) if n]
    return {"items": items, "nextCursor": (data.get("metadata") or {}).get("nextCursor"),
            "bases": bases, "blur": bool(cfg.get("blur_nsfw", True))}


def get_model(model_id: int) -> dict:
    return _get(f"models/{model_id}")


NOOBAI_MODEL_ID = 833294
FAMILY_MODELS = {"wai": WAI_MODEL_ID, "noobai": NOOBAI_MODEL_ID}


def wai_versions() -> list[dict]:
    return model_versions("wai")


def model_versions(family: str = "wai") -> list[dict]:
    m = get_model(FAMILY_MODELS[family])
    out = []
    for v in m.get("modelVersions", []):
        files = [f for f in v.get("files", []) if f.get("type") == "Model" and f["name"].endswith(".safetensors")]
        if not files:
            continue
        f = next((f for f in files if f.get("primary")), files[0])
        out.append({
            "id": v["id"], "name": v.get("name"), "baseModel": v.get("baseModel"),
            "published": v.get("publishedAt") or v.get("createdAt"),
            "file": f["name"], "sizeKB": f.get("sizeKB", 0),
            "autov1": ((f.get("hashes") or {}).get("AutoV1") or "").upper(),
            "sha256": ((f.get("hashes") or {}).get("SHA256") or "").upper(),
            "branch": ("vpred" if re.search(r"v-?pred", v.get("name") or "", re.I) else "eps") if family == "noobai" else "main",
            "downloadUrl": f.get("downloadUrl") or v.get("downloadUrl"),
            "image": thumb(next((i["url"] for i in v.get("images", []) if (i.get("nsfwLevel") or 1) <= 1), ""), 300),
        })
    return out
