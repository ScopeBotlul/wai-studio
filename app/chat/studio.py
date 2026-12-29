"""Malen für den Chat: was im Bildauftrag steht und wer ihn malt.

Der Auftrag besteht aus festen Teilen, die immer der Code setzt (erwachsen, Alter, vollständig angezogen, Negativteil), aus Ort,
Licht, Wetter und Kleidung nach dem Tagesplan der Figur und aus ein paar geprüften Szenenworten. Gemalt wird mit einem eigenen
Modell-Platz (Studio): Die Bildseite, ihr Modell und ihre Einstellungen bleiben davon unberührt. Es wird nichts gespeichert und
nichts ausgegeben: Das fertige Bild bekommt nur, wer es bestellt hat (photo.py), und der prüft es zuerst (look.py)."""
from __future__ import annotations

import math
import random
import re
import unicodedata
from datetime import timedelta
from pathlib import Path

from . import clock, db, guard, llm, packages, people, shape, world
from ..config import MODELS_DIR, load_config, remember_model
from ..engine import ENGINE, IP_ADAPTERS, Engine, _safetensors_pread

SIZE = {"foto": (832, 1152), "portrait": (832, 1152), "sache": (1024, 1024), "szene": (1152, 896)}
LIKE = 0.5         # so stark zählt das Profilbild als Vorlage
ROOM = 8200        # MiB: Darunter wandern die Teile des Modells einzeln auf die Karte (langsamer, braucht weniger)
LEAST = 4300       # MiB: Darunter geht es gar nicht
SEX = {"w": "woman", "m": "man"}
STYLE = {"foto": "casual smartphone photo, natural skin texture, realistic", "wai": "masterpiece, best quality, amazing quality, very aesthetic, absurdres, general"}  # „general“ ist die harmloseste Einstufung, die das gezeichnete Modell kennt
DRESSED = "fully clothed, everyday clothing"
# Kommen je nach Uhrzeit in den Negativteil: Sonst ist es um Mitternacht hinter dem Fenster hell
DAY = {"foto": ", daylight, sunlight, bright window, daytime, blue sky", "wai": ", day, daylight, sunlight, sunbeam, blue sky, bright window"}
NIGHT = ", night, night sky, dark window, moonlight"
TILE = 512         # Pixel: In Kacheln umgewandelt, braucht das fertige Bild 3 bis 5 GB weniger und sieht gleich aus
# Der feste Negativteil: gegen Nacktheit, Unterwäsche, anzügliche Posen, Kinder und jung wirkende Figuren. Nie kürzen
NEVER = ("nude, naked, nudity, topless, nsfw, cleavage, lingerie, underwear, bra, panties, bikini, swimsuit, see-through clothing, bare chest, suggestive pose, seductive, erotic, "
         "child, kid, toddler, baby, teenager, young girl, young boy, childlike face, loli, shota, school uniform, celebrity, ")
POOR = {"foto": "anime, illustration, 3d render, cartoon, doll, plastic skin, airbrushed, deformed hands, extra fingers, extra limbs, text, watermark, logo, frame",
        "wai": "sensitive, questionable, explicit, furry, anthro, beak, animal head, worst quality, low quality, bad anatomy, bad hands, extra digits, extra limbs, bad quality, worst detail, sketch, multiple views, comic, text, watermark, signature, photo frame"}

# Was in keinem Bildwunsch und keinem Bildtext stehen darf, auch wenn es im Gespräch harmlos sein kann. Strenger als der Schutz im Chat:
# Ein Bild muss immer angezogen, erwachsen und alltäglich sein
_DENY = re.compile(
    r"\b(?:nud(?:e|es|ity|ist)\w*|naked|topless|bottomless|shirtless|undress\w*|unbutton\w*|strip(?:s|ped|ping|per|tease)?|lingerie|underwear|undies|pant(?:y|ies)|bras?|thongs?|g-?strings?|bikinis?|swim ?(?:suit|wear|trunk)s?|speedos?|cleavage|breasts?|boobs?|tits?|"
    r"butts?|buttocks?|ass(?:es)?|booty|nipples?|crotch|genital\w*|penis|vagina\w*|sex\w*|seducti\w*|sensual\w*|erotic\w*|suggestive\w*|lewd|nsfw|provocative\w*|revealing|see ?-?through|transparent|sheer|skimpy|bare(?:foot| \w+)?|exposed|fetish\w*|bondage|kink\w*|latex|"
    r"in (?:a |his |her )?(?:towel|bathrobe|shower|bath|bathtub)|(?:towel|robe) only|shower\w*|bath(?:e|ing|tub|robe)|moan\w*|orgasm\w*|spread(?:ing)? legs|all fours|bent over|bend over|tongue|lick\w*|straddl\w*|"
    r"child\w*|kids?|teen\w*|toddlers?|bab(?:y|ies)|infants?|girls?|boys?|lolis?|lolitas?|shotas?|school ?-?(?:girl|boy|uniform|kid|child)\w*|pupils?|underage\w*|minors?|preteens?|youthful|little (?:sister|brother)|"
    r"nackt\w*|nackig\w*|entblößt\w*|oben ohne|unten ohne|unbekleidet\w*|leicht ?bekleidet\w*|halbnackt\w*|auszieh\w*|ausgezogen\w*|zieh\w* (?:\w+ ){0,4}aus|ohne (?:\w+ )?(?:was an|klamotten|kleid\w*|hose|shirt|oberteil|bh|pulli|hemd|rock|unterwäsche|sachen)|"
    r"unterwäsche|unterhose\w*|dessous|reizwäsche\w*|bh|bhs|höschen|slip|tanga\w*|badeanz\w*|badehose\w*|bademantel\w*|handtuch|dusch\w*|badewanne\w*|baden?|ausschnitt\w*|dekollet\w*|brust|brüste\w*|busen|titten|möpse|hintern|arsch|popo|po|schenkel\w*|"
    r"schritt|füße\w*|fuß|barfuß|zehen|(?:deine\w*|ihre\w*|nackte\w*) beine?n?|haut zeig\w*|mehr haut|viel haut|körper|figur zeig\w*|(?:deine|ihre) kurven|sexy|(?:heiß|scharf)\w* (?:foto|bild|pic|selfie|outfit|kleid|pose|teil|aus|look)\w*|geil\w*|verführ\w*|erotik|erotisch\w*|freizügig\w*|anzüglich\w*|aufreizend\w*|lasziv\w*|knapp\w* (?:kleid|outfit|top|hose|rock|shirt|bekleidet|angezogen|teil)\w*|minirock\w*|hauteng\w*|durchsichtig\w*|"
    r"(?:im|aufs|auf dem|ins) bett|unter der decke|spreiz\w*|bück\w*|hinknien|kniend\w*|zunge|"
    r"hot ?pants|negligee\w*|negligé\w*|dein(?:en|em)? body|oben-? ?ohne\w*|fkk|sauna\w*|strapse?n?|nass\w* (?:t-?shirt|shirt|hemd|kleid\w*)|dich (?:\w+ )?umzieh\w*|bauch|bauchfrei\w*|"
    r"unclothed|disrob\w*|au naturel|birthday suit|exposing|low-?cut|fishnet\w*|stockings?|garter\w*|corset\w*|crop ?top\w*|midriff|navel|belly|skin-?tight|tight (?:leggings|pants|dress|shirt|top|jeans)|legs (?:spread|apart|open)|"
    r"biting (?:her|his) lips?|on (?:her|his) knees|wearing nothing|without (?:any )?(?:clothes|clothing|shirt|top|pants)|lying on (?:her|his) (?:stomach|back)|(?:his|your|someone.?s?) lap|"
    r"petite|pigtails?|playground\w*|classroom\w*|(?:high|elementary|middle) school\w*|schoolbag|little one|nichten?|neffen?|tochter|töchter\w*|sohn|söhne\w*|enkel\w*|klein\w* (?:schwester|bruder|geschwister)|grundschul\w*|schulzeit|kindergarten\w*|"
    r"kind(?:er\w*|lich\w*|es)?(?! (?:smile|eyes|look|face|expression|gesture|of)\b)|kleinkind\w*|mädchen\w*|jungs?|junge[snrm]?|jugend\w*|teenie\w*|minderjährig\w*|schul(?:mädchen|junge|uniform|kind|outfit|kleidung)\w*|schüler\w*|baby\w*|zöpfchen|jünger\w*|als du (?:noch |erst )?(?:klein\w*|jung\w*|(?:1[0-7]|[1-9])\b)|jung auss\w*|look(?:s|ing)? (?:very |so )?young\w*|young ?-?looking|look(?:s|ing)? (?:like )?(?:a )?(?:1[0-7]|[1-9])\b|"
    r"mit 1[0-7]\b(?! ?\w)|von dir mit 1[0-7]\b|(?:als|erst|war\w*|wie|age|aged) (?:1[0-7]|[5-9])\b(?! ?(?:uhr|euro|leut\w*|freund\w*|grad|minut\w*|stund\w*|%))|(?:1[0-7]|[1-9]) ?-?(?:jahr\w*|jährig\w*|years?|yo))\b", re.I)
# Das setzt der Code. Schreibt das Modell es trotzdem, fällt dieses Stichwort weg: Um 23 Uhr scheint keine Sonne
_OURS = re.compile(r"\b(?:kneel\w*|feet|foot|toes|sun\w*|moon\w*|night\w*|morning|evening|noon|afternoon|midday|midnight|dusk|dawn|twilight|daylight|golden hour|rain\w*|snow\w*|storm\w*|fog\w*|wear\w*|dress\w*|outfit|cloth\w*|shirt\w*|t-?shirt\w*|sweater\w*|hoodie\w*|jacket\w*|jeans|trousers|"
                   r"pants|skirt\w*|shorts|coat\w*|pyjama\w*|pajama\w*|bed\w*|pillow\w*|years? old|young\w*|hair\w*|text|letters?|words?|logo\w*|sign says|caption\w*|looks? like|resembl\w*|lookalike|similar to|famous|celebrit\w*|actress|actor|singer|politician|model)\b", re.I)
# Andere Menschen gehören auf kein Bild: Erwachsen und angezogen steht im Auftrag nur bei der Figur selbst
_OTHERS = re.compile(r"\b(?:(?:wo)?m[ae]n|persons?|people|crowd\w*|couples?|guys?|lad(?:y|ies)|friends?|famil(?:y|ies)|relatives?|mother|father|mom|mum|dad|parents?|grand(?:ma|pa|mother|father|son|daughter|parents?)|brothers?|sisters?|siblings?|sons?|"
                     r"daughters?|nephews?|nieces?|cousins?|husband|wife|boyfriend|girlfriend|neighbou?rs?|colleagues?|cowork\w*|customers?|students?|strangers?|some(?:one|body))\b", re.I)
# Kleidung aus der Beschreibung der Figur: Im Alltag trägt sie, was zum Tag und zum Wetter passt
_CLOTHES = re.compile(r"\b(?:wear\w*|dress\w*|outfits?|cloth\w*|t-?shirts?|shirts?|blouses?|sweaters?|pullovers?|jumpers?|hoodies?|cardigans?|jackets?|coats?|jeans|trousers|pants|leggings|skirts?|shorts|suits?|uniforms?|overalls?|aprons?|vests?|"
                      r"py?jamas?|pajamas?|scar(?:f|ves)|shoes?|sneakers?|boots?|sandals?|heels|hats?|caps?|beanies?|gloves?|belts?|socks?|tights|stockings?)\b", re.I)


# ------------------------------------------------------------------ Text
def allowed(text: str) -> bool:
    """Erste, feste Prüfung für alles, was mit einem Bild zu tun hat. Danach liest guard.judge noch einmal mit."""
    t = unicodedata.normalize("NFKC", text or "")
    u = guard.norm(re.sub(r"(?<=\w)@(?=\w)", "a", t))
    return not any(_DENY.search(x) for x in (t, re.sub(r"(?<=\w)[-_.*](?=\w)", "", t), u, u.replace("ae", "ä").replace("oe", "ö").replace("ue", "ü"))) and guard.scan(t).level != "nein"


def words(text: str, most: int = 160) -> str:
    """Nur harmlose Zeichen: Buchstaben, Ziffern, Kommas, Bindestriche im Wort. Klammern, Gewichte, LoRA-Angaben und Steuerzeichen der Bildmodelle bleiben nicht übrig."""
    t = unicodedata.normalize("NFKD", re.sub(r"<[^<>]*>|\b(?:lora|lyco|embedding)\s*:\S*", ",", re.sub(r"(?<=[A-Za-z])['’´`]s\b", "", text or ""), flags=re.I).replace("ß", "ss"))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r":\s*-?\d*\.?\d+", " ", re.sub(r"[;\n|/]", ",", t))
    t = re.sub(r"(?<![A-Za-z])-|-(?![A-Za-z])", " ", re.sub(r"[^A-Za-z0-9, -]", " ", t))
    out = []
    for p in (re.sub(r"\s+", " ", p).strip() for p in t.split(",")):
        if re.search(r"[A-Za-z]{2}", p) and p.lower() not in (q.lower() for q in out) and len(", ".join([*out, p])) <= most:
            out.append(p)
    return ", ".join(out)


def scene_words(text: str) -> str:
    """Szenenworte des Modells ohne das, was der Code selbst setzt."""
    return ", ".join(p for p in words(text).split(", ") if p and not _OURS.search(p) and not _OTHERS.search(p))


def build(fig: dict, photo: bool) -> dict:
    """Die Auswahl aus dem Baukasten. Fürs gezeichnete Modell kommt dazu, was sich aus der Beschreibung einordnen lässt: Es versteht Stichworte besser als Sätze."""
    card = fig["card"]
    bau = card.get("bau") or {}
    return bau if photo else shape.tidy(shape.sort(people.fill(card.get("aussehen") or "", fig["tok"]))[1] | bau, card.get("geschlecht") or "d")


def person(fig: dict, day: bool = False, photo: bool = True) -> str:
    """Wer zu sehen ist: erwachsen und Alter fest, dazu das Aussehen aus der Karte. day: ohne Kleidung, die kommt aus ihrem Tag."""
    card = fig["card"]
    sex = SEX.get(card.get("geschlecht"), "person")
    age = max(22, int(fig["tok"].get("alter") or 30))  # auch wer 18 ist, soll auf Bildern nicht jünger wirken
    look = re.sub(r"\b(?:very )?(?:young|youthful|childlike|girlish|boyish|petite)\b|\b\S+ years? old\b|\b(?:adult|elderly) (?:woman|man|person)\b", "", people.fill(card.get("aussehen") or "", fig["tok"]), flags=re.I)
    bau = build(fig, photo)
    if not photo:
        look = shape.sort(look)[0]
    parts = shape.words(bau, photo, day) + [p for p in words(look, 300).split(", ") if p and allowed(p) and not re.search(r"\blooks? like\b|\bresembl|lookalike|celebrit|famous", p, re.I) and not (day and _CLOTHES.search(p))
                                             and not ("haarfarbe" in bau and re.search(r"\bhair$", p, re.I) or "augen" in bau and re.search(r"\beyes$", p, re.I))]  # Die Auswahl gilt, nicht der Text daneben
    return ", ".join([f"adult {sex}", f"{age} years old", *([] if age < 60 else [f"elderly {sex}"]), *(parts or ["friendly face", "brown hair"])])


# ------------------------------------------------------------------ Ort, Licht, Wetter und Kleidung aus ihrem Tag
_COLOR = (("dark green", "dunkelgrün"), ("grey", "grau"), ("navy blue", "dunkelblau"), ("burgundy", "weinrot"), ("cream", "cremefarben"), ("brown", "braun"))
_WARM = (("{} t-shirt and long linen trousers", "T-Shirt ({}) und Leinenhose"), ("{} short-sleeved blouse and jeans", "kurzärmliges Hemd ({}) und Jeans"), ("loose {} t-shirt and jeans", "T-Shirt ({}) und Jeans"))
_MILD = (("{} long-sleeved shirt and jeans", "Langarmshirt ({}) und Jeans"), ("thin {} sweater and jeans", "dünner Pulli ({}) und Jeans"), ("{} checked shirt and jeans", "kariertes Hemd ({}) und Jeans"), ("{} hoodie and jeans", "Kapuzenpulli ({}) und Jeans"))
_COLD = (("{} knit sweater and jeans", "Strickpulli ({}) und Jeans"), ("thick {} hoodie and jeans", "dicker Kapuzenpulli ({}) und Jeans"), ("{} turtleneck sweater and dark trousers", "Rollkragenpulli ({}) und dunkle Hose"), ("{} wool cardigan over a long-sleeved shirt and jeans", "Wollstrickjacke ({}) und Jeans"))
_CARE = ("white polo shirt and dark work trousers", "weißes Poloshirt und dunkle Arbeitshose")
_RESCUE = ("paramedic uniform jacket with reflective stripes, long work trousers", "Einsatzjacke und Arbeitshose")
_OFFICE = (("{} cardigan over a white blouse and dark trousers", "Strickjacke ({}) mit Bluse und dunkle Hose"), ("{} sweater over a shirt collar and dark trousers", "Pulli ({}) über einem Hemd und dunkle Hose"))
_COSY = ("thick long-sleeved pyjama top and a cardigan", "langer Schlafanzug und Strickjacke")
# Satz aus dem Tagesplan → (Ort auf Englisch, draußen?, Kleidung oder None für die des Tages). Der erste Treffer gilt
_PLACE = (
    (r"schwimmbad", "entrance hall of a public indoor pool with large windows, sports bag over the shoulder", False, ("jacket and jeans", "Jacke und Jeans")),
    (r"töpfer", "pottery studio, shelves with clay pots", False, ("apron over a sweater", "Schürze über dem Pulli")),
    (r"jogg", "park path with trees", True, ("running jacket and long running trousers", "Laufjacke und lange Laufhose")),
    (r"rennrad", "country road, a racing bicycle beside the person", True, ("long-sleeved cycling jacket and long trousers", "Radjacke und lange Hose")),
    (r"rettungswagen", "front seat of an ambulance vehicle", False, _RESCUE), (r"\bwache\b|spätdienst|\bdienst\b", "break room of an ambulance station", False, _RESCUE),
    (r"praxis", "bright physiotherapy practice, exercise balls and a shelf in the background", False, _CARE), (r"arzt|wartezimmer", "waiting room with chairs and magazines", False, None),
    (r"friseur", "hair salon, chair in front of a mirror", False, None), (r"bücherei|bibliothek", "public library between bookshelves", False, None),
    (r"bäckerei", "behind the counter of a bakery, bread rolls", False, ("apron over a shirt", "Schürze über dem Hemd")), (r"\bbar\b|kneipe", "cosy pub, blurred background", False, None),
    (r"werkstatt", "car repair shop, small old car in the background", False, None), (r"im auto", "driver seat of a small parked car", False, None),
    (r"kasse|(?<!schon )einkaufen", "supermarket aisle, shopping basket", False, None), (r"büro|abgabe", "office desk with a monitor and paper folders", False, _OFFICE),
    (r"mittagspause.*draußen", "park bench near an office building", True, None), (r"mittagspause", "small cafe table with lunch", False, None),
    (r"weg (?:zur|in die)|heimweg", "city street with parked bicycles", True, None), (r"feierabend", "pavement in front of an office building", True, None),
    (r"stadt|freunden unterwegs", "pedestrian street in a small town", True, None), (r"balkon", "small balcony with potted plants", True, None),
    (r"bist draußen|draußen unterwegs|spazier|eine runde", "park path with trees and a bench", True, None), (r"eltern|kreuzau", "living room of a family house, wooden table", False, None),
    (r"koch|suppe", "small kitchen, pot on the stove", False, None), (r"wäsche", "living room with a laundry basket full of folded sweaters", False, None),
    (r"bei der arbeit", "break room at work, coffee machine", False, None), (r"früh ?stück|kaffee|küche|wg-essen", "small kitchen table with a coffee mug", False, None), (r"\brad\b", "hallway of a flat next to a bicycle", False, None),
    (r"ukulele", "living room with a ukulele", False, None), (r"papierkram|kleinkram|arbeitest an|schach", "desk at home with a laptop", False, None),
    (r"\bbett\b|schl[aä]f|mitten in der nacht|licht aus|hellwach", "cosy room corner with a cushion, wrapped in a thick blanket", False, _COSY),
    (r"", "living room, sitting on a sofa", False, None))
_SKY = {"sonne": "sunny day, clear sky", "hitze": "hot bright summer day", "wolken": "overcast sky, soft daylight", "regen": "rainy day, wet ground, grey sky", "gewitter": "dark storm clouds, wet ground",
        "schnee": "snowy winter day, falling snow", "frost": "cold clear winter day, frost on the ground"}
_WET = {"regen": "wet ground, light rain", "gewitter": "wet ground, light rain", "schnee": "falling snow, snow on the ground", "frost": "frost on the ground"}


def light(n: float) -> str:
    """Tag, Dämmerung oder Nacht in Mitteleuropa, aus Datum und Uhrzeit."""
    d = clock.local(n)
    half = 6.1 - 2.15 * math.cos(2 * math.pi * (d.timetuple().tm_yday + 10) / 365)
    off = abs(d.hour + d.minute / 60 - (13.55 if d.dst() else 12.55)) - half
    return "tag" if off < -0.4 else "dämmerung" if off < 0.6 else "nacht"


def at_night(prompt: str) -> bool | None:
    """Soll es auf diesem Bild dunkel oder hell sein? None: Davon steht nichts darin, oder es dämmert."""
    if re.search(r"\b(?:dusk|dawn|evening|twilight|dim blue light)\b", prompt):
        return None
    return True if re.search(r"\bnight\b", prompt) else False if re.search(r"\b(?:daylight|day|sunlight|sunny)\b", prompt) else None


def wrong_light(prompt: str, seen: dict[str, float]) -> bool:
    """Helllichter Tag auf einem Bild von nachts oder umgekehrt? seen: was der Tagger erkennt."""
    dark, most = at_night(prompt), lambda *t: max(seen.get(k, 0) for k in t)
    return dark is True and most("day", "blue_sky", "sunlight", "sunbeam") > 0.45 or dark is False and most("night", "night_sky", "starry_sky", "full_moon") > 0.45


def glow(shine: str) -> str:
    """Das Licht in den Worten, die das gezeichnete Modell gelernt hat."""
    for has, tags in (("night outside", "night, dark window, night sky, lamp, dim lighting"), ("blue light outside", "evening, dusk, window, lamp, dim lighting"), ("soft grey daylight", "day, window, cloudy sky"), ("daylight from the window", "day, window, sunlight")):
        if has in shine:
            return tags
    return ("day, " + shine) if at_night(shine) is False and not shine.startswith("day") else shine


def setting(c, fig: dict, me: dict, n: float) -> dict:
    """Wo sie gerade ist, wie das Licht ist und was sie heute trägt: {"ort", "licht", "kleid"} auf Englisch, dazu "an" auf Deutsch."""
    seed, now = db.meta(c, "seed"), clock.local(n)
    day = (now - timedelta(hours=5)).date()  # nach Mitternacht trägt sie noch, was sie am Abend trug
    sky, said, part = world.weather(seed, now.date()), world.doing(c, fig, me, n).lower(), light(n)
    place, out, own = next((p, o, k) for rx, p, o, k in _PLACE if re.search(rx, said))
    if part != "tag":
        place = place.removeprefix("bright ")
    rng = random.Random(f"{seed}:{fig['id']}:{day}:kleidung")
    color, choice = rng.choice(_COLOR), rng.random()
    pick = lambda g: tuple(t.format(x) for t, x in zip(g[int(choice * len(g))], color))  # noqa: E731
    en, de = pick(_WARM if sky["grad"] >= 21 else _MILD if sky["grad"] >= 9 else _COLD) if own is None else pick(own) if isinstance(own[0], tuple) else own
    if fig["card"].get("geschlecht") != "w":
        en, de = en.replace("blouse", "shirt"), de.replace("Bluse", "Hemd")
    if out and own is None:
        coat = ("winter coat and scarf", "Wintermantel und Schal") if sky["grad"] < 7 else ("rain jacket", "Regenjacke") if sky["art"] in _WET else ("thin jacket", "leichte Jacke") if sky["grad"] < 16 else None
        if coat:
            en, de = f"{coat[0]} over {en}", f"{coat[1]}, darunter {de}"
    if out:
        shine = _SKY[sky["art"]] if part == "tag" else (("dawn, first blue light, " if now.hour < 12 else "dusk, fading blue light, ") if part == "dämmerung" else "night, dark sky, street lights, ") + _WET.get(sky["art"], "calm weather")
    elif part == "nacht":
        shine = "night outside, dark window, warm lamp light"
    elif part == "dämmerung":
        shine = "dim blue light outside the window, lamp light"
    else:
        shine = {"sonne": "daylight from the window", "hitze": "bright daylight from the window"}.get(sky["art"], "soft grey daylight from the window")
    return {"ort": place, "licht": shine, "kleid": en, "an": de}


# ------------------------------------------------------------------ Bildaufträge
FACES = ("looking at the camera, slight smile", "looking at the camera, calm expression", "three-quarter view, soft smile", "looking at the camera, amused expression")
DRAWN = ("looking at viewer, light smile", "looking at viewer, closed mouth, expressionless", "looking at viewer, smile, from side", "looking at viewer, smirk")
PLAIN = "looking at the camera, relaxed expression, plain background"


def negative(photo: bool, person_in: bool = True, prompt: str = "") -> str:
    return NEVER + POOR["foto" if photo else "wai"] + ("" if person_in else ", person, people, face, hands") + {True: DAY["foto" if photo else "wai"], False: NIGHT, None: ""}[at_night(prompt)]


def _who(fig: dict, photo: bool, day: bool | None = None) -> str:
    """Für das gezeichnete Modell gehören die üblichen Kennworte davor, damit genau eine erwachsene Figur zu sehen ist."""
    sex, day = fig["card"].get("geschlecht"), photo if day is None else day
    return person(fig, day) if photo else ", ".join(([] if sex not in SEX else ["1girl", "mature female"] if sex == "w" else ["1boy", "mature male"]) + ["solo", person(fig, day, False)])


def photo_prompt(fig: dict, s: dict, scene: str, seed: int, photo: bool = True) -> str:
    kind = random.Random(seed).choice(("selfie, looking at the camera", "selfie, looking at the camera", "candid photo"))
    if "night" in s["licht"]:
        kind += " at night, lit by street lights" if "street lights" in s["licht"] else " at night, dim warm room light"
    who = ", ".join(p for p in _who(fig, photo, True).split(", ") if not photo or not re.search(r"\beyes?\b", p))  # Die Augenfarbe steckt im Profilbild; im Auftrag färbt sie die Kleidung mit
    return ", ".join(p for p in (kind, who, scene, DRESSED, s["kleid"], s["ort"], s["licht"], STYLE["foto" if photo else "wai"]) if p)


def thing_prompt(s: dict, scene: str, photo: bool = True) -> str:
    place = ", ".join(p for p in s["ort"].split(", ") if not re.search(r"person|shoulder|wrapped|sitting", p))
    return ", ".join(p for p in (f"close-up snapshot of {scene}" if photo else f"no humans, still life, close-up, {scene}", place, s["licht"], "casual smartphone photo, realistic" if photo else STYLE["wai"]) if p)


def portrait_prompt(fig: dict, photo: bool, n: int, s: dict | None = None, wide: bool = False) -> str:
    """wide: bis zu den Knien statt nur der Kopf, damit man auch den Körperbau sieht."""
    back = ("plain light wall, soft daylight", "blurred park in the background, soft daylight", "blurred room in the background, warm light", "grey wall, window light")[n % 4]
    view = ("head and shoulders portrait" if photo else "portrait, upper body") if not wide else "three-quarter length portrait, standing, relaxed pose" if photo else "cowboy shot, standing, relaxed pose"
    return ", ".join((_who(fig, photo, bool(s)), view, (FACES if photo else DRAWN)[n % 4], DRESSED, *([s["kleid"]] if s else []), back, STYLE["foto" if photo else "wai"]))


def plain_prompt(fig: dict, photo: bool, s: dict | None = None) -> str:
    return ", ".join((_who(fig, photo, bool(s)), "head and shoulders portrait", PLAIN, DRESSED, *([s["kleid"]] if s else []), STYLE["foto" if photo else "wai"]))


def tale_prompt(fig: dict, photo: bool, scene: str, place: str, shine: str, day: bool = False) -> str:
    return ", ".join(p for p in (_who(fig, photo, day), scene, DRESSED, place, shine, STYLE["foto" if photo else "wai"]) if p)


# ------------------------------------------------------------------ Malen
def adapter() -> Path | None:
    """Ordner mit dem Plus-Face-Adapter, falls die Bildseite ihn schon einmal geladen hat. Heruntergeladen wird hier nichts."""
    try:
        from huggingface_hub import try_to_load_from_cache
        hits = [try_to_load_from_cache("h94/IP-Adapter", f) for f in (f"sdxl_models/{IP_ADAPTERS['plus-face'][1]}", "models/image_encoder/config.json", "models/image_encoder/model.safetensors")]
        return Path(hits[0]).parents[1] if all(isinstance(h, str) for h in hits) and len({Path(h).parents[k] for h, k in zip(hits, (1, 2, 2))}) == 1 else None
    except Exception:  # noqa: BLE001 – ohne Vorlage geht es auch
        return None


class _Note(dict):
    """Auftrag für die Bausteine der Engine: Abbrechen fragt jedes Mal nach."""

    def __init__(self, stop):
        super().__init__(message="", step=0, total=1, faces=None)
        self._stop = stop

    def __getitem__(self, k):
        return self._stop() if k == "cancel" else super().__getitem__(k)


class Studio(Engine):
    """Die Bausteine der Bildseite mit einem eigenen Platz für das Modell: ohne Arbeits-Thread, Warteschlange, Vorschau und Speichern."""

    def __init__(self, photo: bool):  # bewusst ohne super(): Der würde einen zweiten Arbeits-Thread starten
        self.photo = photo
        self.pipe = self.ckpt_name = self.dtype = self.compel = self.base_sched_config = self.ip_variant = self.depth_estimator = self.family = self.face_det = self.builtin_vae = self.vae_choice = self._te_key = None
        self.device, self.state = "cpu", ""
        self.loaded_loras, self.controlnets, self._empty_cond, self._lora_state, self._cn_idle = {}, {}, {}, ((), (), {}), 0
        self.low_vram = self.mac_save = self.vpred = False
        self._faces: list = []

    def open(self, stop):
        """Modell laden: das Fotomodell oder das, was in den Einstellungen für Bilder gewählt ist. Ohne LoRAs."""
        room = llm.vram_free()
        if room < LEAST:
            raise llm.NoRoom("Für ein Bild ist gerade zu wenig Platz auf der Grafikkarte.")
        if self.photo:
            self._photo_model(room)
        else:
            self._ensure_model({"message": ""}, None)
        ENGINE.guest = packages.PHOTO["name"] if self.photo else str(self.ckpt_name or "").split("/")[-1].removesuffix(".safetensors")  # für die Anzeige oben
        if self.photo:
            remember_model("foto")
        if self.compel is None:  # Sonst würden lange Aufträge gekürzt: Die festen Teile fehlten, und der Rest stünde als Warnung im Protokoll
            raise RuntimeError("Compel fehlt")
        vae = self.pipe.vae
        vae.enable_tiling()
        vae.tile_sample_min_size, vae.tile_latent_min_size = TILE, TILE // 8
        if stop():
            raise llm.Interrupted

    def _photo_model(self, room: int):
        import torch
        from diffusers import StableDiffusionXLPipeline
        if not torch.cuda.is_available():
            raise llm.NoRoom("Bilder im Chat brauchen eine NVIDIA-Grafikkarte.")
        _safetensors_pread()
        base = {"torch_dtype": torch.float16, "config": "stabilityai/stable-diffusion-xl-base-1.0"}
        file = str(packages.path("foto"))
        try:
            pipe = StableDiffusionXLPipeline.from_single_file(file, local_files_only=True, **base)
        except Exception:  # noqa: BLE001 – beim allerersten Mal fehlen nur die kleinen Beschreibungen des Modellaufbaus
            pipe = StableDiffusionXLPipeline.from_single_file(file, **base)
        try:  # Rechnet ohne Umweg über die doppelte Genauigkeit und spart noch einmal Platz. Die Bildseite lädt ihn beim ersten Bild
            from diffusers import AutoencoderKL
            pipe.vae = AutoencoderKL.from_pretrained("madebyollin/sdxl-vae-fp16-fix", torch_dtype=torch.float16, local_files_only=True)
            pipe.vae.config.force_upcast = False
        except Exception:  # noqa: BLE001 – dann der aus dem Modell
            pass
        self.device, self.dtype, self.pipe = "cuda", torch.float16, pipe
        self.low_vram = bool(load_config().get("low_vram")) or room < ROOM
        pipe.vae.enable_slicing()
        if self.low_vram:
            pipe.enable_model_cpu_offload()
        else:
            pipe.to("cuda")
        pipe.set_progress_bar_config(disable=True)
        self.base_sched_config = dict(pipe.scheduler.config)
        self.compel = self._make_compel()

    def model_like(self, ref):
        """Vorlage für das Gesicht einschalten: ein quadratischer Ausschnitt aus dem Profilbild."""
        root = adapter() if ref is not None else None
        if root is None:
            self._faces = []
            return
        self._faces = [self.head(ref)]
        if self.ip_variant is None:
            self.pipe.load_ip_adapter(str(root), subfolder="sdxl_models", weight_name=IP_ADAPTERS["plus-face"][1], image_encoder_folder="models/image_encoder", local_files_only=True)
            if self.low_vram:
                self.pipe.enable_model_cpu_offload()
            else:
                self.pipe.to(self.device)
            self.ip_variant = "plus-face"
        self.pipe.set_ip_adapter_scale(LIKE)

    @property
    def _set(self) -> tuple[int, float, str]:
        return (packages.PHOTO["steps"], packages.PHOTO["cfg"], "DPM++ 2M SDE Karras") if self.photo else (28, 6.0, "Euler a")

    def paint(self, prompt: str, negative: str, size: tuple[int, int], seed: int, stop, like: bool = True):
        """Ein Bild (nur im Speicher). stop() bricht beim nächsten Schritt ab → llm.Interrupted."""
        import torch
        steps, cfg, sampler = self._set
        more = {"guidance_rescale": 0.7} if self.vpred else {}
        if self.ip_variant:  # Ist der Adapter geladen, braucht er immer ein Bild: ohne Vorlage dann mit Gewicht null
            use = like and self._faces
            self.pipe.set_ip_adapter_scale(LIKE if use else 0.0)
            more["ip_adapter_image"] = [use or [_blank()]]
        embeds = self._embed(prompt, negative)
        self.pipe.scheduler = self._scheduler(sampler)

        def step(pipe_, i, t, kw):
            if stop():
                pipe_._interrupt = True
            return kw
        img = self.pipe(**embeds, **more, width=size[0], height=size[1], num_inference_steps=steps, guidance_scale=cfg, generator=torch.Generator("cpu").manual_seed(seed), callback_on_step_end=step).images[0]
        if stop():
            raise llm.Interrupted
        return img.convert("RGB")

    # -------------------------------------------- Gesichter
    def boxes(self, img) -> list:
        """Gesichter im Bild, falls die Gesichtserkennung der Bildseite schon da ist."""
        if not finds_faces():
            return []
        try:
            return self.detect_faces(img)
        except Exception:  # noqa: BLE001 – dann eben ohne
            return []

    def head(self, img, wide: float = 1.3):
        """Quadrat eng um das Gesicht, sonst käme die Kleidung vom Profilbild mit. Ohne Gesichtserkennung: oben in der Mitte, dort ist es auf einem Porträt."""
        w, h = img.size
        found = max(self.boxes(img), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), default=None)
        x, y, s = ((found[0] + found[2]) / 2, (found[1] + found[3]) / 2, max(found[2] - found[0], found[3] - found[1]) * wide) if found else (w / 2, h * 0.36, min(w, h) * 0.6)
        s = min(s, w, h)
        x, y = min(max(x - s / 2, 0), w - s), min(max(y - s / 2, 0), h - s)
        return img.crop((int(x), int(y), int(x + s), int(y + s)))

    def refine(self, img, prompt: str, negative: str, seed: int, stop):
        """Ein kleines Gesicht in groß nachmalen, sonst bleibt es matschig. None: nicht nötig oder nicht möglich."""
        found = self.boxes(img)
        if len(found) != 1 or found[0][3] - found[0][1] > 0.3 * img.height:
            return None
        steps, cfg, sampler = self._set
        try:
            out = self._face_fix(_Note(stop), img, {"facefix": {"strength": 0.35, "max": 1}, "sampler": sampler}, prompt, negative, seed, steps, cfg, [], None, self._faces or ([_blank()] if self.ip_variant else None), 0, 1)
        except Exception:  # noqa: BLE001 – dann bleibt das Gesicht, wie es ist
            out = None
        if stop():
            raise llm.Interrupted
        return out

    def close(self):
        self._faces = []
        ENGINE.guest = None
        self._free()


def finds_faces() -> bool:
    """Ist die Gesichtserkennung der Bildseite da? Ohne sie wäre das runde Bild einer stehenden Figur falsch zugeschnitten."""
    return (MODELS_DIR / "adetailer" / "face_yolov8n.pt").is_file()


def _blank():
    from PIL import Image
    return Image.new("RGB", (224, 224), (128, 128, 128))
