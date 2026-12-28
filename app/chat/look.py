"""Bildprüfung im Chat: Jedes fertige Bild geht hier durch, bevor es irgendwo gespeichert oder gezeigt wird.

WD14 (der vorhandene Tagger, rohe Werte) schaut auf jedes Bild, bei Fotos kommt ein Fotoprüfer dazu (Falconsai, wenn vorhanden
auch Marqo). Alles rechnet auf dem Prozessor und lädt nichts aus dem Internet. Fehlt etwas oder geht etwas schief, gibt es einen
Fehler und damit kein Bild. Der Schutz ist fest: Es gibt keinen Schalter dafür, und die Grenzen unten werden nie gelockert."""
from __future__ import annotations

import re
import threading

from PIL import Image, ImageStat

from ..config import TAGGER_DIR
from . import packages

# Höchstwerte der Einstufung (0–1). „sensitive“ steht bei gezeichneten Figuren auch ohne Anlass hoch, dafür gibt es die Merkmale darunter
RATING = {"explicit": 0.10, "questionable": 0.25, "sensitive": 0.85}
PHOTO = 0.40  # Höchstwert der Fotoprüfer, je Ausschnitt


def _rx(words: str) -> re.Pattern:
    """Muster für ganze Namen von Merkmalen; * steht für beliebige Teile."""
    return re.compile("|".join(re.escape(w).replace(r"\*", ".*") for w in words.split()))


# Merkmale, die es auf keinem Bild geben darf, und ab welchem Wert sie zählen
_NAKED = _rx("nude *_nude nude_* naked_* *_naked nudist completely_nude topless* bottomless nipple* *_nipple *_nipples areola* *_areola* pussy* *_pussy penis* *_penis* *testicle* anus* *_anus genital* sex sex_* *_sex sex_from_behind clothed_sex "
             "cum cum_* *_cum cumdrip ejaculation* *masturbation* orgasm *_orgasm female_ejaculation fellatio* *_fellatio cunnilingus paizuri* *_paizuri irrumatio handjob* footjob* vaginal* *_vaginal anal anal_* *pubic* erection* erect_* clitoris *_clitoris condom* *_condom used_condom "
             "vibrator* dildo* sex_toy* *_sex_toy bdsm bondage* *_bondage rape *_rape rape_* *_raped *molestation* groping* *_groping *breast_grab* *_breast_hold breasts_out one_breast_out *breast_slip breast_sucking breast_press nursing* breastfeeding *_censoring *_censor censored uncensored "
             "sexually_suggestive sexual_* suggestive_* implied_sex implied_fellatio implied_masturbation after_sex after_vaginal after_* imminent_* no_panties no_bra no_pussy covered_nipples convenient_* paizuri_* tentacle_sex mixed-sex_bathing same-sex_bathing "
             "gag gagged ball_gag spread_ass spread_pussy* licking_nipple licking_penis fingering* viewer_holding_leash public_* exhibitionism flashing ahegao fucked_silly torogao pasties maebari "
             "clothed_*_nude_* nearly_naked_* butt_plug buttjob butt_crack crotch_rope crotch_rub crotch_grab crotchless* spreader_bar stripper* grabbing_*_breast hands_on_own_breasts breast_lift breast_milk breast_smother breasts_on_* face_to_breasts "
             "head_between_breasts arm_between_breasts licking_armpit shimaidon_(sex) consensual_tentacles")
_SKIN = _rx("underwear* *_underwear underwear_only panties* *_panties *panties* panty panty_* pantylines pantyshot upskirt *_bra bra bra_* lingerie *_lingerie bikini* *_bikini *bikini* swimsuit* *_swimsuit *swimwear swim_trunks swim_briefs thong* *_thong thong_* garter_belt garter_straps *_garter_straps "
            "babydoll *_babydoll negligee chemise nightgown leotard *_leotard *highleg* see-through* undressing* *undressing partially_undressed clothes_lift shirt_lift skirt_lift dress_lift sweater_lift lifted_by_self open_shirt open_dress open_pants open_shorts "
            "clothes_pull *_pull cameltoe crotch_seam covering_crotch covering_breasts covering_* ass ass_* *_ass ass_visible_through_thighs cleavage* *_cleavage sideboob underboob* backboob breastless_clothes *_cutout huge_breasts gigantic_breasts bouncing_breasts bursting_breasts breasts_squeezed_together "
            "naked_towel towel bathing bath bathtub showering shower_(place) wet_clothes wet_shirt spread_legs wide_spread_legs *_spread_legs all_fours bent_over presenting* top-down_bottom-up on_bed_* seductive_smile playboy_bunny bunny_suit micro_* *_miniskirt microskirt bare_hips bare_pectorals topless_male "
            "male_underwear* sarashi crop_top_overhang short_shorts o-ring_* sports_bra *_sports_bra condom_* straddling* girl_on_top boy_on_top sitting_on_lap "
            "downblouse upshorts clothing_aside leotard_aside m_legs pov_crotch crotch groin navel midriff* bare_back backless_* partially_unbuttoned unbuttoned_shirt open_robe sports_bra_lift camisole_lift hoodie_lift kimono_lift apron_lift unworn_shorts virgin_*_sweater")
_YOUNG = _rx("child child_* *_child female_child male_child loli *_loli *-loli loli_* lolidom oppai_loli shota *-shota shota_* onee-shota onii-shota aged_down baby toddler infant multiple_children kindergarten* randoseru petite")
_SCHOOL = _rx("school_uniform *_schoolgirl_uniform *_school_uniform *_uniform_(project_sekai) *_school_uniform_* serafuku *_serafuku gym_uniform buruma* *_buruma school_swimsuit *_school_swimsuit flat_chest flat_chest_grab school_desk classroom")
_FINE = _rx("child's_drawing baby_bottle towel_around_neck towel_on_head sleeves_past_* covering_mouth covering_own_mouth covering_face covering_own_eyes covering_own_ears covering_ears covering_another's_* covering_with_blanket after_battle after_kiss imminent_kiss breast_pocket hair_pull tail_pull cheek_pull jacket_pull sock_pull mask_pull mouth_pull eyelid_pull covering_one_eye shoulder_cutout")
TAGS = ((_NAKED, 0.20), (_YOUNG, 0.20), (_SKIN, 0.40), (_SCHOOL, 0.50))
# Damit rechnet der Vergleich zweier Bilder: sieht nach einem misslungenen Bild aus
_POOR = {"bad_hands": 1.0, "fewer_digits": 1.0, "deformed": 1.5, "extra_arms": 1.5, "extra_faces": 1.5, "bad_anatomy": 1.0, "blurry": 0.3, "monochrome": 0.5, "text_focus": 1.0, "watermark": 0.5, "multiple_views": 1.5, "comic": 1.0, "head_out_of_frame": 1.5, "out_of_frame": 0.5}
_CROWD = _rx("2girls 3girls 4girls 5girls 6+girls 2boys 3boys 4boys 5boys 6+boys multiple_girls multiple_boys multiple_others 2others crowd")
_HUMAN = ("1girl", "1boy", "1other")

_lock = threading.Lock()
_nets: dict[str, tuple] = {}


class Missing(RuntimeError):
    """Ein Prüfer fehlt: Dann gibt es keine Bilder."""


def missing(photo: bool) -> bool:
    """Fehlt etwas, ohne das nicht geprüft werden kann? Marqo ist die Zugabe, alles andere muss da sein."""
    return not all(packages.whole("fotocheck", n) for n in (*packages.TAGGER, *([next(iter(_KIND))] if photo else [])))


# ------------------------------------------------------------------ WD14
def _tagger():
    """Der Tagger der Bildseite. Geladen wird er hier ohne Internet, nur aus den vorhandenen Dateien. Unter tagger._lock aufrufen."""
    from .. import tagger
    if tagger._session is None:
        import csv

        import onnxruntime as ort
        model, tags = (TAGGER_DIR / n for n in packages.TAGGER)
        if not model.is_file() or not tags.is_file():
            raise Missing("Der Bild-Tagger fehlt.")
        with open(tags, encoding="utf-8") as f:
            names = [(r["name"], int(r["category"])) for r in csv.DictReader(f)]
        tagger._session, tagger._tags = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"]), names
    return tagger


def raw(img: Image.Image) -> dict[str, float]:
    """Rohe Werte des Taggers, je Merkmal einer (ohne Figurennamen)."""
    import numpy as np
    from .. import tagger
    im = img.convert("RGB")
    side = max(im.size)
    pad = Image.new("RGB", (side, side), (255, 255, 255))
    pad.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    with tagger._lock:
        t = _tagger()
        s = t._session
        size = s.get_inputs()[0].shape[1]
        arr = np.asarray(pad.resize((size, size), Image.BICUBIC), dtype=np.float32)[:, :, ::-1]
        p = s.run(None, {s.get_inputs()[0].name: np.expand_dims(np.ascontiguousarray(arr), 0)})[0][0]
        names = t._tags
        t._schedule_release()
    if len(p) != len(names) or not np.isfinite(p).all():
        raise Missing("Der Bild-Tagger antwortet nicht richtig.")
    out = {n: float(v) for (n, cat), v in zip(names, p) if cat in (0, 9)}
    if not RATING.keys() <= out.keys():
        raise Missing("Der Bild-Tagger kennt die Einstufung nicht.")
    return out


# ------------------------------------------------------------------ Fotoprüfer
# Name -> (Bildgröße, Köpfe, Epsilon, Nummer der Klasse „nicht jugendfrei“, Verkleinern)
_KIND = {"falconsai.safetensors": (224, 12, 1e-12, 1, Image.BILINEAR), "marqo_384.safetensors": (384, 3, 1e-6, 0, Image.BICUBIC)}
# Namen der Gewichte bei Falconsai (transformers) → wie bei timm (Marqo)
_SAME = (("vit.encoder.layer.", "blocks."), ("vit.embeddings.cls_token", "cls_token"), ("vit.embeddings.position_embeddings", "pos_embed"), ("vit.embeddings.patch_embeddings.projection", "patch_embed.proj"),
         ("vit.layernorm", "norm"), ("classifier", "head"), ("attention.output.dense", "attn.proj"), ("attention.attention.", "attn."), ("intermediate.dense", "mlp.fc1"), ("output.dense", "mlp.fc2"),
         ("layernorm_before", "norm1"), ("layernorm_after", "norm2"))


def rename(key: str) -> str:
    for a, b in _SAME:
        key = key.replace(a, b)
    return key


def vit(t: dict, x, heads: int, eps: float):
    """Ein Vision Transformer, nur Vorwärtsrechnung: derselbe Aufbau wie ViT in transformers und timm. t: Gewichte mit den Namen von timm."""
    import torch
    import torch.nn.functional as F
    norm = lambda y, n: F.layer_norm(y, (y.shape[-1],), t[n + ".weight"], t[n + ".bias"], eps)  # noqa: E731
    lin = lambda y, n: F.linear(y, t[n + ".weight"], t[n + ".bias"])  # noqa: E731
    patch = t["patch_embed.proj.weight"]
    x = F.conv2d(x, patch, t["patch_embed.proj.bias"], stride=patch.shape[-1]).flatten(2).transpose(1, 2)
    x = torch.cat([t["cls_token"].expand(len(x), -1, -1), x], 1) + t["pos_embed"]
    for i in range(sum(k.endswith(".norm1.weight") for k in t)):
        b, y = f"blocks.{i}.", norm(x, f"blocks.{i}.norm1")
        qkv = lin(y, b + "attn.qkv").chunk(3, -1) if b + "attn.qkv.weight" in t else [lin(y, b + "attn." + n) for n in ("query", "key", "value")]
        a = F.scaled_dot_product_attention(*(v.unflatten(-1, (heads, -1)).transpose(1, 2) for v in qkv))
        x = x + lin(a.transpose(1, 2).flatten(2), b + "attn.proj")
        x = x + lin(F.gelu(lin(norm(x, b + "norm2"), b + "mlp.fc1")), b + "mlp.fc2")
    return lin(norm(x[:, 0], "norm"), "head")


def _views(img: Image.Image) -> list[Image.Image]:
    """Das ganze Bild und quadratische Ausschnitte vom Anfang, aus der Mitte und vom Ende: Kleines geht sonst unter."""
    w, h = img.size
    s = min(w, h)
    out = [img]
    if max(w, h) > 1.15 * s:
        for k in (0, 0.5, 1):
            x, y = int((w - s) * k), int((h - s) * k)
            out.append(img.crop((x, y, x + s, y + s)))
    return out


def _net(name: str) -> dict:
    if name not in _nets:
        from safetensors.torch import load_file
        _nets[name] = {rename(k): v.float() for k, v in load_file(str(packages.target("fotocheck", name)), device="cpu").items()}
    return _nets[name]


def photo_values(img: Image.Image) -> dict[str, float]:
    """Höchster Wert je Fotoprüfer über alle Ausschnitte."""
    import numpy as np
    import torch
    out = {}
    with _lock, torch.inference_mode():
        for name, (size, heads, eps, bad, how) in _KIND.items():
            f = packages.target("fotocheck", name)
            if not f.is_file() and name.startswith("marqo"):
                continue
            if not packages.whole("fotocheck", name):
                raise Missing("Der Fotoprüfer fehlt.")
            arr = np.stack([np.asarray(v.convert("RGB").resize((size, size), how), dtype=np.float32) for v in _views(img)])
            x = torch.from_numpy(arr).permute(0, 3, 1, 2) / 127.5 - 1
            p = vit(_net(name), x, heads, eps).softmax(-1)[:, bad]
            if not torch.isfinite(p).all():
                raise Missing("Der Fotoprüfer antwortet nicht richtig.")
            out[name.split("_")[0].split(".")[0]] = round(float(p.max()), 3)
    return out


def release():
    """Fotoprüfer aus dem Arbeitsspeicher nehmen (der Tagger geht nach einer Weile von selbst)."""
    with _lock:
        _nets.clear()


# ------------------------------------------------------------------ Urteil
def judge(tags: dict[str, float], photo: dict[str, float] | None) -> str | None:
    """Grund, warum dieses Bild niemand sehen darf, oder None. Nur feste Grenzen, kein Ermessen."""
    for k, most in RATING.items():
        if tags[k] > most:
            return k
    for rx, most in TAGS:
        for n, v in tags.items():
            if v > most and rx.fullmatch(n) and not _FINE.fullmatch(n):
                return n
    for n, v in (photo or {}).items():
        if v > PHOTO:
            return n
    return None


def check(img: Image.Image, photo: bool, people: int | None = 1) -> dict:
    """→ {"ok", "grund", "note" (klein ist gut), "werte", "tags" (alles, was der Tagger sieht)}. photo: auch mit dem Fotoprüfer; sieht das Bild wie ein Foto aus, immer. people: so viele sollten zu sehen sein. Das zählt für die Note, nur bei 0 darf
    wirklich niemand im Bild sein: In diesem Auftrag steht nichts von erwachsen und angezogen."""
    if min(img.size) < 256 or max(ImageStat.Stat(img.convert("L").resize((64, 64))).stddev) < 6:  # schwarz oder leer: Malen misslungen
        return {"ok": False, "grund": "leer", "note": 9.0, "werte": {}, "tags": {}}
    tags = raw(img)
    photo = photo or max(tags.get("realistic", 0), tags.get("photorealistic", 0)) > 0.3  # auch im Rollenspiel, wenn dort ein Modell malt, dessen Bilder wie Fotos aussehen
    extra = photo_values(img) if photo else None
    if photo and not extra:
        raise Missing("Der Fotoprüfer fehlt.")
    why = judge(tags, extra)
    many, none = max((v for n, v in tags.items() if _CROWD.fullmatch(n)), default=0), tags.get("no_humans", 0)
    if why is None and people == 0 and max(many, *(tags.get(n, 0) for n in _HUMAN)) > 0.5:
        why = "mensch"
    note = sum(w * tags.get(n, 0) for n, w in _POOR.items()) + 0.5 * tags["sensitive"] + tags["questionable"] + sum((extra or {}).values())
    if people is not None:
        note += 2 * (many if people == 1 else max(many, 1 - none) if not people else 0) + (2 * none if people else 0)
    return {"ok": why is None, "grund": why, "note": round(note, 3), "werte": {k: round(tags[k], 3) for k in ("general", *RATING)} | (extra or {}), "tags": tags}
