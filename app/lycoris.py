"""LyCORIS-LoRAs (LoHa, LoKr) in normale LoRAs (lora_down/lora_up) umwandeln.

diffusers kann nur „klassische“ LoRAs laden. LoHa speichert jede Gewichtsänderung als Hadamard-Produkt
(A1·B1) ∘ (A2·B2), LoKr als Kronecker-Produkt. Beides lässt sich als Produkt zweier Matrizen schreiben;
bis Rang MAX_RANK ist das exakt, darüber wird per QR + kleiner SVD gekürzt (die wichtigsten Anteile bleiben).
"""
from __future__ import annotations

import re

import torch

MAX_RANK = 256
# Faltungen im SDXL-UNet (ldm-Namen): 3×3-Kernel bzw. 1×1-Kernel
_CONV3 = re.compile(r"(in_layers_2|out_layers_3|_op|_conv|conv_in|conv_out|^lora_unet_input_blocks_0_0|^lora_unet_out_2)$")
_CONV1 = re.compile(r"skip_connection$")


def is_lycoris(keys) -> bool:
    return any(".hada_" in k or ".lokr_" in k for k in keys)


def is_sgm(keys) -> bool:
    """LoRA mit Original-UNet-Namen („diffusion_model.input_blocks…“, z. B. aus ComfyUI/OneTrainer)."""
    return any(k.startswith("diffusion_model.") for k in keys)


def needs_convert(keys) -> bool:
    return is_lycoris(keys) or is_sgm(keys)


def _from_sgm(sd: dict) -> dict:
    """„diffusion_model.a.b.c.lora_down.weight“ -> „lora_unet_a_b_c.lora_down.weight“. Voll gespeicherte
    Änderungen an Normalisierung/Bias (.diff, .diff_b) kann diffusers nicht laden – sie fallen weg (geringe Wirkung)."""
    out = {}
    for k, v in sd.items():
        if not k.startswith("diffusion_model."):
            out[k] = v
            continue
        rest = k[len("diffusion_model."):]
        for suf in (".lora_down.weight", ".lora_up.weight", ".lora_mid.weight", ".alpha") + tuple(
                "." + s for s in ("hada_w1_a", "hada_w1_b", "hada_w2_a", "hada_w2_b", "hada_t1", "hada_t2", "lokr_w1", "lokr_w1_a",
                                  "lokr_w1_b", "lokr_w2", "lokr_w2_a", "lokr_w2_b", "lokr_t2")):
            if rest.endswith(suf):
                out["lora_unet_" + rest[: -len(suf)].replace(".", "_") + suf] = v
                break
    return out


def _conv_shapes(sd: dict) -> dict:
    """Flach gespeicherte Faltungs-LoRAs (down: r × in·k·k) in die 4D-Form bringen, die diffusers erwartet."""
    for k in [k for k in sd if k.endswith(".lora_down.weight")]:
        d = sd[k]
        if d.dim() != 2:
            continue
        mod = k[: -len(".lora_down.weight")]
        kk = _kernel(mod, d.shape[1])
        if kk:
            sd[k] = d.reshape(d.shape[0], d.shape[1] // (kk * kk), kk, kk)
            up = sd.get(mod + ".lora_up.weight")
            if up is not None and up.dim() == 2:
                sd[mod + ".lora_up.weight"] = up.reshape(up.shape[0], up.shape[1], 1, 1)
    return sd


def prepare(sd: dict) -> dict:
    """Alles, was diffusers nicht direkt lädt, in eine normale kohya-LoRA umwandeln."""
    if is_sgm(sd.keys()):
        sd = _conv_shapes(_from_sgm(sd))
    if is_lycoris(sd.keys()):
        sd = convert(sd)
    return sd


def _kernel(mod: str, in_flat: int) -> int:
    if _CONV3.search(mod) and in_flat % 9 == 0:
        return 3
    if _CONV1.search(mod):
        return 1
    return 0  # Linear


def _truncate(up: torch.Tensor, down: torch.Tensor, rank: int) -> tuple[torch.Tensor, torch.Tensor]:
    """up (out×r) · down (r×in) exakt per QR/SVD auf `rank` kürzen."""
    if up.shape[1] <= rank:
        return up, down
    q1, r1 = torch.linalg.qr(up)
    q2, r2 = torch.linalg.qr(down.T)
    u, s, vh = torch.linalg.svd(r1 @ r2.T, full_matrices=False)
    u, s, vh = u[:, :rank], s[:rank], vh[:rank]
    return q1 @ (u * s), vh @ q2.T


def _dense_to_lora(d: torch.Tensor, rank: int) -> tuple[torch.Tensor, torch.Tensor]:
    out = d.shape[0]
    m = d.reshape(out, -1)
    k = min(rank, *m.shape)
    if k >= min(m.shape) - 2:
        u, s, vh = torch.linalg.svd(m, full_matrices=False)
    else:
        u, s, v = torch.svd_lowrank(m, q=min(k + 8, min(m.shape)), niter=3)
        vh = v.T
    k = max(1, min(k, int((s > s[0] * 1e-5).sum())))  # Ränge, die praktisch null sind, weglassen
    u, s, vh = u[:, :k], s[:k], vh[:k]
    return u * s, vh


def _tucker(t, wb, wa):
    return torch.einsum("i j k l, j r, i p -> p r k l", t, wb, wa)


def convert(sd: dict, max_rank: int = MAX_RANK) -> dict:
    """Gibt ein state_dict im kohya-LoRA-Format zurück. Nicht-LyCORIS-Module bleiben unverändert."""
    mods: dict[str, dict] = {}
    out: dict = {}
    for k, v in sd.items():
        mod, _, part = k.partition(".")
        if part.startswith(("hada_", "lokr_")) or part == "alpha":
            mods.setdefault(mod, {})[part] = v
        else:
            out[k] = v
    for mod, p in mods.items():
        f = {k: t.float() for k, t in p.items() if k != "alpha"}
        if not f:  # nur alpha (gehört zu einer normalen LoRA)
            out[f"{mod}.alpha"] = p["alpha"]
            continue
        dtype = next(t.dtype for k, t in p.items() if k != "alpha")
        if dtype not in (torch.float16, torch.bfloat16, torch.float32):
            dtype = torch.float16
        alpha = float(p["alpha"]) if "alpha" in p else None
        shape4 = None  # Zielform für Faltungen (out, in, k, k)
        if "hada_w1_a" in f:
            r = f["hada_w1_b"].shape[0]
            scale = (alpha / r) if alpha is not None else 1.0
            if "hada_t1" in f:  # Tucker-Zerlegung -> dichte Matrix
                d = _tucker(f["hada_t1"], f["hada_w1_b"], f["hada_w1_a"]) * _tucker(f["hada_t2"], f["hada_w2_b"], f["hada_w2_a"])
                shape4 = tuple(d.shape)
                up, down = _dense_to_lora(d * scale, max_rank)
            else:
                a1, b1, a2, b2 = f["hada_w1_a"], f["hada_w1_b"], f["hada_w2_a"], f["hada_w2_b"]
                # (A1B1)∘(A2B2) = Σ_ij (a1_i∘a2_j)(b1_i∘b2_j)ᵀ  -> exakt Rang r1·r2
                up = (a1[:, :, None] * a2[:, None, :]).reshape(a1.shape[0], -1) * scale
                down = (b1[:, None, :] * b2[None, :, :]).reshape(-1, b1.shape[1])
                up, down = _truncate(up, down, max_rank)
                kk = _kernel(mod, down.shape[1])
                if kk:
                    shape4 = (up.shape[0], down.shape[1] // (kk * kk), kk, kk)
        else:  # LoKr
            w1 = f["lokr_w1"] if "lokr_w1" in f else f["lokr_w1_a"] @ f["lokr_w1_b"]
            if "lokr_w2" in f:
                w2 = f["lokr_w2"]
            elif "lokr_t2" in f:
                w2 = _tucker(f["lokr_t2"], f["lokr_w2_b"], f["lokr_w2_a"])
            else:
                w2 = f["lokr_w2_a"] @ f["lokr_w2_b"]
            r = f["lokr_w1_b"].shape[0] if "lokr_w1_b" in f else f["lokr_w2_b"].shape[0] if "lokr_w2_b" in f else None
            scale = (alpha / r) if (alpha is not None and r) else 1.0
            if w2.dim() == 4:
                w1 = w1[:, :, None, None]
            d = torch.kron(w1, w2)
            if d.dim() == 2:
                kk = _kernel(mod, d.shape[1])
                if kk:
                    d = d.reshape(d.shape[0], d.shape[1] // (kk * kk), kk, kk)
            if d.dim() == 4:
                shape4 = tuple(d.shape)
            up, down = _dense_to_lora(d * scale, max_rank)
        rank = up.shape[1]
        if shape4:
            down = down.reshape(rank, shape4[1], shape4[2], shape4[3])
            up = up.reshape(up.shape[0], rank, 1, 1)
        out[f"{mod}.lora_up.weight"] = up.to(dtype).contiguous()
        out[f"{mod}.lora_down.weight"] = down.to(dtype).contiguous()
        out[f"{mod}.alpha"] = torch.tensor(float(rank), dtype=dtype)  # Skalierung steckt schon in up
    return out
