"""Eigene LoRAs trainieren (SDXL / WAI / NoobAI) – direkt im Programm.

Datensätze liegen in models/training/<name>/ (Bilder + gleichnamige .txt mit Tags + dataset.json).
Das Training läuft als Auftrag in der Warteschlange der Engine (die GPU gehört dann nur dem Training) und
nutzt das bereits geladene Modell: LoRA-Schichten in die UNet-Transformer, Latents und Texte werden
vorab berechnet, Gradient Checkpointing + fp16 halten den Grafikspeicher bei ~11–13 GB.
Ergebnis: models/loras/<name>.safetensors im Kohya-Format (läuft auch in ComfyUI/Forge) mit Tag-Statistik,
damit Trigger und Aussehen automatisch erkannt werden.
"""
from __future__ import annotations

import base64
import io
import json
import math
import random
import re
import shutil
import time
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps

from .config import LORA_DIR, MODELS_DIR, OUTPUT_DIR

TRAIN_DIR = MODELS_DIR / "training"
TRAIN_DIR.mkdir(parents=True, exist_ok=True)
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
ADAPTER = "wai_train"
TARGETS = ["to_q", "to_k", "to_v", "to_out.0", "proj_in", "proj_out", "ff.net.0.proj", "ff.net.2"]


# ---------------------------------------------------------------- Datensätze
def slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", (name or "").strip()).strip("_")[:60]
    if not s:
        raise ValueError("Bitte einen Namen angeben.")
    return s


def _dir(name: str) -> Path:
    d = TRAIN_DIR / slug(name)
    if TRAIN_DIR.resolve() not in d.resolve().parents:
        raise ValueError("Ungültiger Name")
    return d


def _info_file(d: Path) -> Path:
    return d / "dataset.json"


def load_set(name: str) -> dict:
    d = _dir(name)
    if not d.is_dir():
        raise FileNotFoundError(f"Datensatz „{name}“ gibt es nicht.")
    try:
        info = json.loads(_info_file(d).read_text(encoding="utf-8"))
    except Exception:
        info = {}
    imgs = []
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in IMG_EXT:
            cap = p.with_suffix(".txt")
            imgs.append({"file": p.name, "caption": cap.read_text(encoding="utf-8").strip() if cap.exists() else "",
                         "url": f"/train-img/{d.name}/{p.name}?v={int(p.stat().st_mtime)}",
                         "w": None, "h": None})
    info.setdefault("trigger", d.name)
    info.setdefault("kind", "charakter")
    out = {"name": d.name, **info, "images": imgs}
    lora = LORA_DIR / f"{d.name}.safetensors"
    out["trained"] = lora.exists()
    return out


def list_sets() -> list[dict]:
    out = []
    for d in sorted(TRAIN_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if d.is_dir():
            n = sum(1 for p in d.iterdir() if p.suffix.lower() in IMG_EXT)
            first = next((p.name for p in sorted(d.iterdir()) if p.suffix.lower() in IMG_EXT), None)
            out.append({"name": d.name, "images": n, "thumb": f"/train-img/{d.name}/{first}" if first else None,
                        "trained": (LORA_DIR / f"{d.name}.safetensors").exists()})
    return out


def save_set(name: str, trigger: str = "", kind: str = "charakter", settings: dict | None = None) -> dict:
    d = _dir(name)
    d.mkdir(parents=True, exist_ok=True)
    try:
        info = json.loads(_info_file(d).read_text(encoding="utf-8"))
    except Exception:
        info = {}
    info.update(trigger=(trigger or info.get("trigger") or d.name).strip(), kind=kind or info.get("kind", "charakter"))
    if settings:
        info["settings"] = settings
    _info_file(d).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return load_set(d.name)


def delete_set(name: str):
    d = _dir(name)
    if d.is_dir():
        shutil.rmtree(d)


def _open_source(src: str) -> Image.Image:
    if src.startswith("/outputs/"):
        p = (OUTPUT_DIR / src.split("/outputs/", 1)[1].split("?")[0]).resolve()
        if OUTPUT_DIR.resolve() not in p.parents:
            raise ValueError("Ungültiger Pfad")
        img = Image.open(p)
    else:
        data = src.split(",", 1)[1] if "," in src[:100] else src
        img = Image.open(io.BytesIO(base64.b64decode(data)))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        return bg
    return img.convert("RGB")


def _auto_caption(img: Image.Image) -> str:
    try:
        from .tagger import tag_image
        r = tag_image(img, 0.35)
        return r["prompt"]
    except Exception as e:  # noqa: BLE001
        print("Auto-Tagging fehlgeschlagen:", e)
        return ""


def add_images(name: str, sources: list[str], caption: bool = True) -> dict:
    d = _dir(name)
    if not d.is_dir():
        save_set(name)
    n = 0
    for src in sources:
        img = _open_source(src)
        img.thumbnail((1536, 1536), Image.LANCZOS)
        stem = f"{int(time.time() * 1000) % 10**10:010d}_{n}"
        img.save(d / f"{stem}.png")
        if caption:
            (d / f"{stem}.txt").write_text(_auto_caption(img), encoding="utf-8")
        n += 1
    return load_set(d.name)


def set_caption(name: str, file: str, caption: str):
    p = _dir(name) / Path(file).name
    if not p.exists():
        raise FileNotFoundError(file)
    p.with_suffix(".txt").write_text(caption.strip(), encoding="utf-8")


def recaption(name: str, file: str | None = None) -> dict:
    d = _dir(name)
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in IMG_EXT and (file is None or p.name == file):
            p.with_suffix(".txt").write_text(_auto_caption(Image.open(p).convert("RGB")), encoding="utf-8")
    return load_set(d.name)


def remove_image(name: str, file: str):
    p = _dir(name) / Path(file).name
    p.unlink(missing_ok=True)
    p.with_suffix(".txt").unlink(missing_ok=True)


def suggest_steps(n_images: int) -> int:
    return int(min(3000, max(800, n_images * 80)) // 50 * 50)


# ---------------------------------------------------------------- Training
def _bucket(w: int, h: int, res: int) -> tuple[int, int]:
    """Seitenverhältnis behalten, Fläche ≈ res², Seiten auf 64 gerundet."""
    ar = w / h
    bw = math.sqrt(res * res * ar)
    bh = bw / ar
    bw, bh = int(round(bw / 64) * 64), int(round(bh / 64) * 64)
    return max(512, min(2048, bw)), max(512, min(2048, bh))


def _prep(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img, size, Image.LANCZOS, centering=(0.5, 0.4))


def _tags(caption: str) -> list[str]:
    return [t.strip() for t in caption.replace("\n", ",").split(",") if t.strip()]


def run(engine, job: dict, p: dict):
    """Wird vom Worker-Thread der Engine aufgerufen (Modell ist geladen)."""
    import torch
    import torch.nn.functional as F
    from diffusers import DDPMScheduler
    from peft import LoraConfig
    from peft.utils import get_peft_model_state_dict

    if engine.low_vram:
        raise RuntimeError("Training braucht den normalen Modus – bitte „Wenig Grafikspeicher“ in den Einstellungen ausschalten.")
    if engine.device != "cuda":
        raise RuntimeError("Training braucht eine NVIDIA-Grafikkarte.")
    ds = load_set(p["name"])
    if len(ds["images"]) < 3:
        raise RuntimeError("Mindestens 3 Bilder nötig (besser 15–40).")
    trigger = (p.get("trigger") or ds["trigger"]).strip()
    steps = int(p.get("steps") or suggest_steps(len(ds["images"])))
    rank = int(p.get("rank", 16))
    alpha = float(p.get("alpha", rank))
    lr = float(p.get("lr", 1e-4))
    res = int(p.get("resolution", 1024))
    flip = bool(p.get("flip", ds.get("kind") == "stil"))
    out_name = _free_name(slug(p.get("output") or ds["name"]), ds["name"])

    pipe = engine.pipe
    unet = pipe.unet
    dev, dt = engine.device, engine.dtype

    # ---- Platz schaffen: andere LoRAs, IP-Adapter, ControlNets raus
    job["message"] = "Bereite Training vor …"
    if engine.ip_variant:
        pipe.unload_ip_adapter()
        engine.ip_variant = None
    engine._release_controlnet()
    if engine.loaded_loras:
        pipe.delete_adapters(list(engine.loaded_loras))
        engine.loaded_loras.clear()
    torch.cuda.empty_cache()

    # ---- Daten: Latents vorab berechnen
    d = _dir(ds["name"])
    items = []
    vae = pipe.vae
    vae_dtype = next(vae.parameters()).dtype
    # Normale SDXL-VAEs laufen in fp16 über (NaN) – zum Kodieren kurz auf fp32 (danach immer zurück, auch bei Fehlern)
    orig_vae_dtype = vae_dtype
    try:
        if getattr(vae.config, "force_upcast", False) and vae_dtype == torch.float16:
            vae.to(torch.float32); vae_dtype = torch.float32
        sf = vae.config.scaling_factor
        for k, im in enumerate(ds["images"]):
            if job["cancel"]:
                return
            job["message"] = f"Bilder vorbereiten {k + 1}/{len(ds['images'])}"
            img = Image.open(d / im["file"]).convert("RGB")
            size = _bucket(img.width, img.height, res)
            img = _prep(img, size)
            variants = [img] + ([ImageOps.mirror(img)] if flip else [])
            lats = []
            for v in variants:
                x = torch.from_numpy(__import__("numpy").asarray(v, dtype="float32") / 127.5 - 1).permute(2, 0, 1)[None]
                with torch.no_grad():
                    lat = vae.encode(x.to(dev, vae_dtype)).latent_dist.sample() * sf
                lats.append(lat.to(dt))
            tags = _tags(im["caption"])
            tags = [t for t in tags if t.lower() != trigger.lower()]
            items.append({"lat": lats, "tags": tags, "size": size})
    finally:
        vae.to(orig_vae_dtype)
    tag_freq = Counter(t for it in items for t in it["tags"])

    def encode(tags: list[str]):
        rest = tags[:]
        random.shuffle(rest)
        cap = ", ".join([trigger] + rest)
        with torch.no_grad():
            pe, _, pooled, _ = pipe.encode_prompt(prompt=cap, device=dev, num_images_per_prompt=1,
                                                  do_classifier_free_guidance=False)
        return pe, pooled

    # ---- Rausch-Plan wie beim Generieren (V-Pred bei NoobAI V-Pred)
    sched = DDPMScheduler.from_config({k: v for k, v in engine.base_sched_config.items()
                                       if k not in ("timestep_spacing",)})
    vpred = sched.config.prediction_type == "v_prediction"
    ac = sched.alphas_cumprod.to(dev)
    snr = ac / (1 - ac).clamp(min=1e-8)

    job["total"] = steps
    job["step"] = 0
    ema = None
    # Zwischenstände: alle 25 % der Schritte (mindestens 500 Schritte Abstand) als <name>_step<N>
    every = max(500, steps // 4)
    model_base = "Illustrious" if engine.family != "noobai" else "NoobAI"

    def save_as(name: str, done: int, note: str) -> Path:
        sd = get_peft_model_state_dict(unet, adapter_name=ADAPTER)
        path = _save_kohya(sd, name, rank, alpha, trigger, tag_freq, len(items), engine.ckpt_name, done, res)
        try:  # kleine Kennzeichnung, damit die Datei als eigenes Training dieses Datensatzes erkannt wird
            from . import lora_info
            lora_info.save_meta(path, {"modelName": name, "baseModel": model_base, "activation": {
                "trigger": [trigger] if trigger else [], "kind": ds.get("kind", "charakter"), "sources": ["Eigenes Training"]},
                "own_training": {"dataset": ds["name"], "steps": done, "of": steps, "note": note, "rank": rank,
                                 "images": len(items), "checkpoint": engine.ckpt_name,
                                 "date": time.strftime("%Y-%m-%d %H:%M")}})
        except Exception as e:  # noqa: BLE001
            print("Training: Infos zum Zwischenstand nicht gespeichert:", e)
        return path

    try:
        # ---- LoRA anlegen (im try, damit der Adapter bei jedem Fehler wieder entfernt wird)
        unet.requires_grad_(False)
        cfg = LoraConfig(r=rank, lora_alpha=alpha, init_lora_weights="gaussian", target_modules=TARGETS)
        unet.add_adapter(cfg, adapter_name=ADAPTER)
        unet.set_adapter(ADAPTER) if hasattr(unet, "set_adapter") else None
        params = [q for q in unet.parameters() if q.requires_grad]
        for q in params:
            q.data = q.data.float()
        n_params = sum(q.numel() for q in params)
        opt = torch.optim.AdamW(params, lr=lr, betas=(0.9, 0.999), weight_decay=1e-2)
        warm = max(1, int(steps * 0.05))
        lr_at = lambda s: lr * (s / warm if s < warm else 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm))))  # noqa: E731
        scaler = torch.amp.GradScaler("cuda")
        unet.enable_gradient_checkpointing()
        unet.train()
        t0 = time.time()
        for step in range(steps):
            if job["cancel"]:
                break
            it = random.choice(items)
            lat = random.choice(it["lat"])
            pe, pooled = encode(it["tags"])
            h, w = it["size"][1], it["size"][0]
            ids = torch.tensor([[h, w, 0, 0, h, w]], device=dev, dtype=dt)
            noise = torch.randn_like(lat)
            if not vpred:
                noise = noise + 0.0357 * torch.randn(lat.shape[0], lat.shape[1], 1, 1, device=dev, dtype=lat.dtype)
            t = torch.randint(0, sched.config.num_train_timesteps, (1,), device=dev)
            noisy = sched.add_noise(lat, noise, t)
            target = sched.get_velocity(lat, noise, t) if vpred else noise
            for g in opt.param_groups:
                g["lr"] = lr_at(step)
            with torch.autocast("cuda", dtype=torch.float16):
                pred = unet(noisy, t, encoder_hidden_states=pe,
                            added_cond_kwargs={"text_embeds": pooled, "time_ids": ids}).sample
            loss = F.mse_loss(pred.float(), target.float(), reduction="mean")
            s = snr[t]
            wgt = (torch.clamp(s, max=5.0) / (s + 1)) if vpred else (torch.clamp(s, max=5.0) / s.clamp(min=1e-8))
            loss = loss * wgt.mean()
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            scaler.step(opt)
            scaler.update()
            lv = float(loss.detach())
            ema = lv if ema is None else ema * 0.98 + lv * 0.02
            job["step"] = step + 1
            if step % 5 == 0 or step == steps - 1:
                el = time.time() - t0
                left = el / (step + 1) * (steps - step - 1)
                job["message"] = (f"Training {step + 1}/{steps} · Loss {ema:.4f} · noch ~{int(left // 60)}:{int(left % 60):02d} min"
                                  f" · {n_params / 1e6:.0f} Mio. Parameter")
                job["loss"] = round(ema, 5)
            if (step + 1) % every == 0 and step + 1 < steps:
                try:
                    save_as(f"{out_name}_step{step + 1}", step + 1, "Zwischenstand")
                except Exception as e:  # noqa: BLE001 – Training läuft weiter
                    print("Training: Zwischenstand nicht gespeichert:", e)
                    job["warning"] = f"Zwischenstand nach {step + 1} Schritten nicht gespeichert: {e}"
        if job["cancel"]:
            # Abgebrochen: bisherigen Stand behalten statt verwerfen (lohnt erst nach ein paar Schritten)
            if job["step"] >= min(100, steps):
                job["message"] = "Abgebrochen – speichere Zwischenstand …"
                try:
                    path = save_as(f"{out_name}_abgebrochen", job["step"], "abgebrochen")
                    job["images"].append({"lora": path.name, "partial": True, "steps": job["step"]})
                except Exception as e:  # noqa: BLE001
                    print("Training: Zwischenstand beim Abbruch nicht gespeichert:", e)
            return
        # ---- Speichern (Kohya-Format)
        job["message"] = "Speichere LoRA …"
        sd = get_peft_model_state_dict(unet, adapter_name=ADAPTER)
        path = _save_kohya(sd, out_name, rank, alpha, trigger, tag_freq, len(items), engine.ckpt_name, steps, res)
    finally:
        unet.train(False)
        try:
            unet.disable_gradient_checkpointing()
        except Exception:
            pass
        try:
            unet.delete_adapters(ADAPTER)
        except Exception:
            try:
                from peft.tuners.tuners_utils import BaseTunerLayer
                for m in unet.modules():
                    if isinstance(m, BaseTunerLayer):
                        m.delete_adapter(ADAPTER)
            except Exception:
                pass
        for q in unet.parameters():
            q.requires_grad_(False)
        torch.cuda.empty_cache()

    # ---- Aktivierung (Trigger, Aussehen) + Vorschaubild – die LoRA ist gespeichert, Fehler hier nur als Hinweis
    job["images"].append({"lora": path.name})
    act = {}
    try:
        from . import lora_info
        meta = lora_info.analyze(path, refresh=True, online=False)
        act = meta.get("activation") or {}
        if trigger and trigger not in act.get("trigger", []):
            act["trigger"] = [trigger] + [t for t in act.get("trigger", []) if t != trigger]
        act["kind"] = ds.get("kind", "charakter")
        act["sources"] = ["Eigenes Training"]
        meta["activation"] = act
        meta.update(modelName=out_name, baseModel=model_base,
                    own_training={"dataset": ds["name"], "steps": steps, "rank": rank, "images": len(items),
                                  "checkpoint": engine.ckpt_name, "date": time.strftime("%Y-%m-%d %H:%M")})
        lora_info.save_meta(path, meta)
    except Exception as e:  # noqa: BLE001
        print("Analyse nach Training fehlgeschlagen:", e)
        job["warning"] = f"LoRA gespeichert, aber Trigger/Aussehen konnten nicht ausgewertet werden: {e}"
        act = {"trigger": [trigger] if trigger else [], "kind": ds.get("kind", "charakter"), "sources": ["Eigenes Training"]}
        try:
            from . import lora_info
            lora_info.save_meta(path, {"modelName": out_name, "baseModel": model_base, "activation": act,
                                       "own_training": {"dataset": ds["name"], "steps": steps, "rank": rank,
                                                        "images": len(items), "checkpoint": engine.ckpt_name,
                                                        "date": time.strftime("%Y-%m-%d %H:%M")}})
        except Exception:  # noqa: BLE001
            pass
    try:
        job["message"] = "Erzeuge Vorschaubild …"
        _preview(engine, job, path, trigger, act.get("core", [])[:12])
    except Exception as e:  # noqa: BLE001
        print("Vorschau nach Training fehlgeschlagen:", e)
    job["message"] = f"Fertig: {path.name}"


def _free_name(name: str, dataset: str) -> str:
    """Gibt es schon eine LoRA mit diesem Namen, die nicht aus diesem Datensatz stammt, eine Nummer anhängen
    (statt sie still zu überschreiben). Ein erneutes Training desselben Datensatzes ersetzt seine LoRA."""
    def foreign(n: str) -> bool:
        p = LORA_DIR / f"{n}.safetensors"
        if not p.exists():
            return False
        try:
            from . import lora_info
            return (lora_info.load_meta(p).get("own_training") or {}).get("dataset") != dataset
        except Exception:  # noqa: BLE001
            return True
    out, n = name, 2
    while foreign(out):
        out, n = f"{name}_{n}", n + 1
    return out


def _save_kohya(sd: dict, name: str, rank: int, alpha: float, trigger: str, freq: Counter, n_img: int,
                ckpt: str | None, steps: int, res: int) -> Path:
    """peft-Gewichte → Kohya-Schlüssel (lora_unet_down_blocks_…lora_down/up + alpha)."""
    import torch
    from safetensors.torch import save_file
    out = {}
    for k, v in sd.items():
        base = k.replace(".lora_A.weight", "").replace(".lora_B.weight", "")
        if base.startswith("base_model.model."):
            base = base[len("base_model.model."):]
        kk = "lora_unet_" + base.replace(".", "_")
        if k.endswith("lora_A.weight"):
            out[kk + ".lora_down.weight"] = v.to(torch.float16).contiguous()
            out[kk + ".alpha"] = torch.tensor(float(alpha), dtype=torch.float16)
        elif k.endswith("lora_B.weight"):
            out[kk + ".lora_up.weight"] = v.to(torch.float16).contiguous()
    meta = {
        "ss_base_model_version": "sdxl_base_v1-0", "ss_network_module": "networks.lora",
        "ss_network_dim": str(rank), "ss_network_alpha": str(alpha), "ss_output_name": name,
        "ss_sd_model_name": ckpt or "", "ss_num_train_images": str(n_img), "ss_max_train_steps": str(steps),
        "ss_resolution": f"({res}, {res})", "ss_training_comment": "WAI Studio",
        "ss_tag_frequency": json.dumps({f"1_{trigger}": {trigger: n_img, **dict(freq)}}, ensure_ascii=False),
        "modelspec.title": name, "modelspec.architecture": "stable-diffusion-xl-v1-base/lora",
    }
    path = LORA_DIR / f"{name}.safetensors"
    tmp = path.with_suffix(".tmp")
    save_file(out, str(tmp), metadata=meta)
    tmp.replace(path)
    return path


def _preview(engine, job, path: Path, trigger: str, core: list[str]):
    import torch
    engine._apply_loras([{"name": path.name, "weight": 1.0}])  # lädt die neue Datei wie jede andere LoRA (prüft das Format)
    prompt = ", ".join(["masterpiece, best quality, amazing quality", trigger, "solo", *core, "upper body, looking at viewer, simple background"])
    neg = "bad quality, worst quality, worst detail, sketch, censor, lowres, bad anatomy, bad hands"
    pipe = engine.pipe
    pipe.scheduler = engine._scheduler("Euler a")
    img = pipe(**engine._embed(prompt, neg), width=832, height=1216, num_inference_steps=24, guidance_scale=6,
               generator=torch.Generator("cpu").manual_seed(1234)).images[0]
    from . import lora_info
    im = img.copy()
    im.thumbnail((640, 860))
    im.save(lora_info.preview_path(path), quality=90)
    m = lora_info.load_meta(path)
    m["preview_generated"] = True
    lora_info.save_meta(path, m)
    job["preview"] = None
