"""Deutsch -> Danbooru-Tags (offline).

1. Deutsches Tag-Wörterbuch: die häufigsten Danbooru-Tags einmalig maschinell übersetzt (opus-mt-en-de)
   plus handgepflegte Begriffe. Dient der deutschen Autovervollständigung und als Glossar.
2. Freitext: Abschnitte zwischen Kommas, die genau im Wörterbuch stehen, werden direkt zum Tag.
   Figurennamen und LoRA-Trigger werden nicht übersetzt. Der Rest geht durch opus-mt-de-en und wird
   mit der Danbooru-Liste (inkl. Aliase) abgeglichen.
"""
from __future__ import annotations

import json
import re
import threading
import time

from .config import TAGGER_DIR

DE_EN = "Helsinki-NLP/opus-mt-de-en"
EN_DE = "Helsinki-NLP/opus-mt-en-de"
DICT_FILE = TAGGER_DIR / "tags_de.json"
N_DICT = 8000

# Handgepflegt: Tag -> deutsche Bezeichnung (Anzeige, Suche, Glossar). Hat Vorrang vor der Maschinenübersetzung.
MANUAL = {
    "1girl": "ein Mädchen", "2girls": "zwei Mädchen", "3girls": "drei Mädchen", "multiple girls": "mehrere Mädchen",
    "1boy": "ein Junge", "2boys": "zwei Jungen", "multiple boys": "mehrere Jungen", "solo": "allein", "solo focus": "Fokus auf eine Person",
    "long hair": "lange Haare", "short hair": "kurze Haare", "medium hair": "mittellange Haare", "very long hair": "sehr lange Haare",
    "blonde hair": "blonde Haare", "brown hair": "braune Haare", "black hair": "schwarze Haare", "white hair": "weiße Haare",
    "grey hair": "graue Haare", "silver hair": "silberne Haare", "red hair": "rote Haare", "pink hair": "rosa Haare",
    "blue hair": "blaue Haare", "green hair": "grüne Haare", "purple hair": "lila Haare", "orange hair": "orange Haare",
    "multicolored hair": "mehrfarbige Haare", "gradient hair": "Farbverlauf-Haare", "streaked hair": "Strähnen",
    "twintails": "zwei Zöpfe (Twintails)", "ponytail": "Pferdeschwanz", "side ponytail": "seitlicher Pferdeschwanz",
    "braid": "Zopf (geflochten)", "twin braids": "zwei geflochtene Zöpfe", "hair bun": "Dutt", "double bun": "zwei Dutts",
    "bob cut": "Bob-Frisur", "bangs": "Pony (Stirnfransen)", "blunt bangs": "gerader Pony", "parted bangs": "gescheitelter Pony",
    "ahoge": "Antenne (Ahoge)", "hair between eyes": "Haare zwischen den Augen", "sidelocks": "Seitensträhnen", "messy hair": "zerzauste Haare",
    "blue eyes": "blaue Augen", "green eyes": "grüne Augen", "red eyes": "rote Augen", "brown eyes": "braune Augen",
    "purple eyes": "lila Augen", "yellow eyes": "gelbe Augen", "pink eyes": "rosa Augen", "grey eyes": "graue Augen",
    "black eyes": "schwarze Augen", "orange eyes": "orange Augen", "aqua eyes": "türkise Augen", "heterochromia": "verschiedenfarbige Augen",
    "pointy ears": "spitze Ohren", "animal ears": "Tierohren", "cat ears": "Katzenohren", "fox ears": "Fuchsohren", "wolf ears": "Wolfsohren",
    "rabbit ears": "Hasenohren", "tail": "Schwanz", "cat tail": "Katzenschwanz", "fox tail": "Fuchsschwanz", "wings": "Flügel",
    "horns": "Hörner", "halo": "Heiligenschein", "elf": "Elfe", "glasses": "Brille", "freckles": "Sommersprossen", "mole": "Leberfleck",
    "large breasts": "große Brüste", "medium breasts": "mittelgroße Brüste", "small breasts": "kleine Brüste", "flat chest": "flache Brust",
    "dark skin": "dunkle Haut", "pale skin": "blasse Haut", "tan": "gebräunt", "muscular": "muskulös", "petite": "zierlich",
    "smile": "lächeln", "open mouth": "offener Mund", "closed mouth": "geschlossener Mund", "grin": "Grinsen", "laughing": "lachend",
    "blush": "erröten", "crying": "weinend", "tears": "Tränen", "angry": "wütend", "annoyed": "genervt", "sad": "traurig",
    "surprised": "überrascht", "embarrassed": "verlegen", "scared": "verängstigt", "serious": "ernst", "expressionless": "ausdruckslos",
    "smug": "selbstgefällig", "pout": "Schmollmund", "frown": "Stirnrunzeln", "happy": "glücklich", "sleepy": "schläfrig",
    "closed eyes": "geschlossene Augen", "one eye closed": "zwinkern", "wink": "Zwinkern", "tongue out": "Zunge rausstrecken",
    "looking at viewer": "schaut zum Betrachter", "looking away": "schaut weg", "looking back": "schaut zurück",
    "looking up": "schaut nach oben", "looking down": "schaut nach unten", "looking to the side": "schaut zur Seite",
    "looking over shoulder": "schaut über die Schulter",
    "standing": "stehend", "sitting": "sitzend", "lying": "liegend", "on back": "auf dem Rücken liegend", "on stomach": "auf dem Bauch liegend",
    "kneeling": "kniend", "squatting": "hockend", "walking": "gehend", "running": "rennend", "jumping": "springend", "flying": "fliegend",
    "sleeping": "schlafend", "eating": "essend", "drinking": "trinkend", "reading": "lesend", "fighting stance": "Kampfhaltung",
    "dancing": "tanzend", "swimming": "schwimmend", "hugging": "umarmen", "holding hands": "Händchen halten", "kiss": "Kuss",
    "waving": "winken", "pointing": "zeigen", "arms up": "Arme hoch", "arms behind back": "Arme hinter dem Rücken",
    "arms crossed": "verschränkte Arme", "hand on hip": "Hand an der Hüfte", "hands on hips": "Hände an den Hüften",
    "peace sign": "Peace-Zeichen", "v": "V-Zeichen", "salute": "salutieren", "stretching": "strecken",
    "crossed legs": "überschlagene Beine", "knee up": "Knie angezogen", "leaning forward": "nach vorne gebeugt",
    "holding": "hält", "holding sword": "hält ein Schwert", "holding weapon": "hält eine Waffe", "holding staff": "hält einen Stab",
    "holding book": "hält ein Buch", "holding umbrella": "hält einen Regenschirm", "holding phone": "hält ein Handy", "holding cup": "hält eine Tasse",
    "full body": "Ganzkörper", "upper body": "Oberkörper", "cowboy shot": "bis zu den Oberschenkeln", "portrait": "Porträt",
    "close-up": "Nahaufnahme", "face": "Gesicht", "from above": "von oben", "from below": "von unten", "from side": "von der Seite",
    "from behind": "von hinten", "profile": "Profil", "dutch angle": "schräger Bildwinkel", "wide shot": "Weitwinkel", "pov": "Ich-Perspektive",
    "dress": "Kleid", "skirt": "Rock", "miniskirt": "Minirock", "pleated skirt": "Faltenrock", "shirt": "Hemd", "t-shirt": "T-Shirt",
    "blouse": "Bluse", "jacket": "Jacke", "coat": "Mantel", "winter coat": "Wintermantel", "hoodie": "Kapuzenpulli", "sweater": "Pullover",
    "vest": "Weste", "cape": "Umhang", "capelet": "kurzer Umhang", "cloak": "Umhang (lang)", "hood": "Kapuze", "scarf": "Schal",
    "necktie": "Krawatte", "bowtie": "Fliege", "ribbon": "Schleife", "hair ribbon": "Haarschleife", "hair ornament": "Haarschmuck",
    "hairband": "Haarreif", "hat": "Hut", "witch hat": "Hexenhut", "beret": "Baskenmütze", "cap": "Kappe", "crown": "Krone",
    "school uniform": "Schuluniform", "serafuku": "Matrosen-Schuluniform", "maid": "Dienstmädchen", "maid outfit": "Dienstmädchen-Outfit",
    "kimono": "Kimono", "yukata": "Yukata", "armor": "Rüstung", "uniform": "Uniform", "suit": "Anzug", "apron": "Schürze",
    "swimsuit": "Badeanzug", "bikini": "Bikini", "one-piece swimsuit": "einteiliger Badeanzug", "pajamas": "Schlafanzug",
    "shorts": "kurze Hose", "pants": "Hose", "jeans": "Jeans", "pantyhose": "Strumpfhose", "black pantyhose": "schwarze Strumpfhose",
    "thighhighs": "Overknees", "black thighhighs": "schwarze Overknees", "white thighhighs": "weiße Overknees", "socks": "Socken",
    "kneehighs": "Kniestrümpfe", "boots": "Stiefel", "shoes": "Schuhe", "sandals": "Sandalen", "high heels": "High Heels",
    "barefoot": "barfuß", "gloves": "Handschuhe", "earrings": "Ohrringe", "necklace": "Halskette", "choker": "Halsband",
    "jewelry": "Schmuck", "belt": "Gürtel", "bag": "Tasche", "backpack": "Rucksack", "umbrella": "Regenschirm", "sword": "Schwert",
    "weapon": "Waffe", "staff": "Stab", "wand": "Zauberstab", "book": "Buch", "gun": "Pistole", "bow (weapon)": "Bogen",
    "long sleeves": "lange Ärmel", "short sleeves": "kurze Ärmel", "sleeveless": "ärmellos", "bare shoulders": "freie Schultern",
    "off shoulder": "schulterfrei", "detached sleeves": "lose Ärmel", "nude": "nackt", "naked": "nackt",
    "outdoors": "draußen", "indoors": "drinnen", "forest": "Wald", "beach": "Strand", "ocean": "Meer", "sea": "See (Meer)",
    "lake": "See", "river": "Fluss", "mountain": "Berg", "field": "Feld", "flower field": "Blumenwiese", "garden": "Garten",
    "park": "Park", "city": "Stadt", "street": "Straße", "alley": "Gasse", "rooftop": "Dach", "classroom": "Klassenzimmer",
    "school": "Schule", "bedroom": "Schlafzimmer", "bed": "Bett", "kitchen": "Küche", "bathroom": "Badezimmer", "library": "Bibliothek",
    "cafe": "Café", "restaurant": "Restaurant", "castle": "Schloss", "church": "Kirche", "ruins": "Ruinen", "cave": "Höhle",
    "desert": "Wüste", "snow": "Schnee", "rain": "Regen", "fog": "Nebel", "sky": "Himmel", "cloud": "Wolke", "cloudy sky": "bewölkter Himmel",
    "blue sky": "blauer Himmel", "starry sky": "Sternenhimmel", "night": "Nacht", "night sky": "Nachthimmel", "day": "Tag",
    "sunset": "Sonnenuntergang", "sunrise": "Sonnenaufgang", "evening": "Abend", "moon": "Mond", "full moon": "Vollmond", "sun": "Sonne",
    "tree": "Baum", "log": "Baumstamm (liegend)", "tree stump": "Baumstumpf", "grass": "Gras", "flower": "Blume", "rose": "Rose",
    "cherry blossoms": "Kirschblüten", "autumn leaves": "Herbstlaub", "water": "Wasser", "fire": "Feuer", "window": "Fenster",
    "door": "Tür", "chair": "Stuhl", "table": "Tisch", "desk": "Schreibtisch", "couch": "Sofa", "stairs": "Treppe", "train": "Zug",
    "car": "Auto", "simple background": "einfacher Hintergrund", "white background": "weißer Hintergrund",
    "black background": "schwarzer Hintergrund", "detailed background": "detaillierter Hintergrund", "scenery": "Landschaft",
    "sunlight": "Sonnenlicht", "moonlight": "Mondlicht", "backlighting": "Gegenlicht", "light rays": "Lichtstrahlen",
    "dramatic lighting": "dramatisches Licht", "soft lighting": "weiches Licht", "dark": "dunkel", "shadow": "Schatten",
    "lens flare": "Lichtreflex", "depth of field": "Tiefenschärfe", "blurry background": "unscharfer Hintergrund", "bokeh": "Bokeh",
    "neon lights": "Neonlicht", "lantern": "Laterne", "candle": "Kerze", "fireworks": "Feuerwerk", "sparkle": "Funkeln",
    "monochrome": "schwarzweiß", "greyscale": "Graustufen", "sketch": "Skizze", "watercolor (medium)": "Aquarell",
    "chibi": "Chibi", "cat": "Katze", "dog": "Hund", "bird": "Vogel", "horse": "Pferd", "dragon": "Drache",
}

# Weitere deutsche Begriffe/Synonyme -> Tag (nur für Glossar und Suche)
EXTRA = {
    "mädchen": "1girl", "frau": "1girl", "junge": "1boy", "mann": "1boy", "zwei frauen": "2girls",
    "haare": "long hair", "zöpfe": "twintails", "zwei zöpfe": "twintails", "twintails": "twintails", "zopf": "braid",
    "pony": "bangs", "stirnfransen": "bangs", "rotschopf": "red hair", "blond": "blonde hair", "blondine": "blonde hair",
    "lächelnd": "smile", "lächelt": "smile", "lachen": "laughing", "lacht": "laughing", "errötet": "blush", "rot werden": "blush",
    "weint": "crying", "wütend": "angry", "sauer": "angry", "grinsen": "grin", "grinst": "grin",
    "sitzt": "sitting", "sitzen": "sitting", "steht": "standing", "stehen": "standing", "liegt": "lying", "liegen": "lying",
    "kniet": "kneeling", "rennt": "running", "läuft": "walking", "geht": "walking", "springt": "jumping", "schläft": "sleeping",
    "tanzt": "dancing", "fliegt": "flying", "umarmung": "hugging", "küssen": "kiss", "küsst": "kiss",
    "ganzkörper": "full body", "ganzer körper": "full body", "oberkörper": "upper body", "brustbild": "upper body",
    "nahaufnahme": "close-up", "porträt": "portrait", "von unten": "from below", "von oben": "from above",
    "von hinten": "from behind", "von der seite": "from side", "seitenansicht": "from side", "froschperspektive": "from below",
    "vogelperspektive": "from above", "schaut zum betrachter": "looking at viewer", "blick zum betrachter": "looking at viewer",
    "blick in die kamera": "looking at viewer", "schaut in die kamera": "looking at viewer", "schaut weg": "looking away",
    "über die schulter": "looking over shoulder", "pferdeschwanz": "ponytail", "zopffrisur": "braid", "dutt": "hair bun",
    "overknees": "thighhighs", "overknee-strümpfe": "thighhighs", "strumpfhose": "pantyhose", "kniestrümpfe": "kneehighs",
    "strümpfe": "thighhighs", "badeanzug": "swimsuit", "schlafanzug": "pajamas", "pyjama": "pajamas", "umhang": "cape",
    "kapuzenpulli": "hoodie", "hoodie": "hoodie", "pulli": "sweater", "wintermantel": "winter coat", "winterjacke": "winter coat",
    "mütze": "beanie", "brille": "glasses", "rucksack": "backpack", "handy": "holding phone", "regenschirm": "umbrella",
    "schwert": "sword", "stab": "staff", "zauberstab": "wand", "elfe": "elf", "elfenohren": "pointy ears", "spitze ohren": "pointy ears",
    "katzenohren": "cat ears", "fuchsohren": "fox ears", "hasenohren": "rabbit ears", "flügel": "wings", "heiligenschein": "halo",
    "draußen": "outdoors", "drinnen": "indoors", "wald": "forest", "strand": "beach", "meer": "ocean", "stadt": "city",
    "straße": "street", "klassenzimmer": "classroom", "schlafzimmer": "bedroom", "nacht": "night", "tag": "day",
    "sonnenuntergang": "sunset", "sonnenaufgang": "sunrise", "regen": "rain", "schnee": "snow", "nebel": "fog",
    "mondlicht": "moonlight", "sonnenlicht": "sunlight", "gegenlicht": "backlighting", "neonlicht": "neon lights",
    "baumstamm": "log", "baumstumpf": "tree stump", "kirschblüten": "cherry blossoms", "herbstlaub": "autumn leaves",
    "einfacher hintergrund": "simple background", "weißer hintergrund": "white background", "landschaft": "scenery",
    "unscharfer hintergrund": "blurry background", "schwarzweiß": "monochrome", "schwarz-weiß": "monochrome",
    "barfuß": "barefoot", "nackt": "nude", "schulterfrei": "off shoulder", "freie schultern": "bare shoulders",
}

_ART = r"^(ein|eine|einen|einem|einer|eines|der|die|das|den|dem|des|mit|im|am)\s+"
_state = {"phase": "", "done": 0, "total": 0, "error": None, "running": False}
_lock = threading.Lock()
_models: dict = {}
_busy = 0             # laufende Übersetzungen (Modelle dann nicht freigeben)
_last_use = 0.0
_timer: threading.Timer | None = None
IDLE_FREE = 300       # Übersetzungsmodelle (je ~300 MB) nach 5 Minuten ohne Nutzung freigeben
_dict: dict | None = None
_rev: dict | None = None
_phr: dict | None = None


def norm_de(s: str) -> str:
    s = re.sub(r"\s+", " ", s.strip().lower().replace("_", " "))
    s = re.sub(_ART, "", s)
    return s.strip(" .!?")


# ------------------------------------------------------------------ Modelle
def _model(name: str):
    with _lock:
        if name not in _models:
            from transformers import MarianMTModel, MarianTokenizer
            _state["phase"] = "lade Übersetzungsmodell (~300 MB, nur beim ersten Mal)"
            tok = MarianTokenizer.from_pretrained(name)
            mdl = MarianMTModel.from_pretrained(name).eval()
            mdl.generation_config.max_length = None  # sonst Warnung neben max_new_tokens
            _models[name] = (tok, mdl)
        return _models[name]


def _mt(texts: list[str], name: str, beams: int = 2, batch: int = 32, progress=None, max_new: int = 96) -> list[str]:
    global _busy, _last_use
    import torch
    with _lock:
        _busy += 1
    try:
        tok, mdl = _model(name)
        out = []
        for i in range(0, len(texts), batch):
            chunk = texts[i:i + batch]
            with torch.no_grad():
                enc = tok(chunk, return_tensors="pt", padding=True, truncation=True, max_length=128)
                gen = mdl.generate(**enc, num_beams=beams, max_new_tokens=max_new)
            out += tok.batch_decode(gen, skip_special_tokens=True)
            if progress:
                progress(len(out))
        return out
    finally:
        with _lock:
            _busy -= 1
            _last_use = time.time()
        _schedule_free()


def _schedule_free(delay: float = IDLE_FREE + 1):
    global _timer
    with _lock:
        if _timer is not None or not _models:
            return
        _timer = threading.Timer(delay, _idle_check)
        _timer.daemon = True
        _timer.start()


def _idle_check():
    global _timer
    with _lock:
        _timer = None
        idle = time.time() - _last_use
        if _busy or idle < IDLE_FREE:
            wait = max(5.0, IDLE_FREE - idle + 1)
        else:
            wait = None
    if wait is not None:
        _schedule_free(wait)
    else:
        unload()


def unload() -> bool:
    """Übersetzungsmodelle aus dem Arbeitsspeicher entfernen (nach Leerlauf oder beim Entladen)."""
    if not _lock.acquire(timeout=2):  # lädt gerade ein Modell -> später
        return False
    try:
        if _busy or not _models:
            return False
        _models.clear()
    finally:
        _lock.release()
    import gc
    gc.collect()
    return True


# ------------------------------------------------------------------ Wörterbuch
_cnt: dict | None = None


def _counts() -> dict:
    global _cnt
    if _cnt is None:
        from . import tags as tagmod
        _cnt = {name.replace("_", " "): cnt for name, cat, cnt, _ in tagmod._load()}
    return _cnt


def _plausible(en: str, de: str) -> bool:
    """Offensichtlich misslungene Maschinenübersetzungen aussortieren."""
    d = de.lower()
    if not re.search(r"[a-z]{2}", en):  # Emoticons wie ":>" oder "!?"
        return False
    if not d or d.startswith(("-", '"', "'")) or (re.search(r"\d", d) and not re.search(r"\d", en)):
        return False
    if len(d) > 3 * len(en) + 8 or len(d.split()) > len(en.split()) + 3:
        return False
    if re.search(r"\b(ich|du|wir|bitte|es ist|sie ist|er ist|nicht)\b", d):
        return False
    return True


def de_dict() -> dict:
    """Tag -> deutsch. Ohne fertiges Wörterbuch nur die Handliste (Aufbau startet im Hintergrund)."""
    global _dict
    if _dict is None:
        d = {}
        if DICT_FILE.exists():
            try:
                d = {k: v for k, v in json.loads(DICT_FILE.read_text(encoding="utf-8")).items() if _plausible(k, v)}
            except Exception:
                d = {}
        else:
            ensure_dict()
        d.update(MANUAL)
        _dict = d
    return _dict


def ensure_dict():
    if DICT_FILE.exists() or _state["running"]:
        return
    _state.update(running=True, error=None, done=0)
    threading.Thread(target=_build, daemon=True).start()


def _build():
    global _dict, _rev
    try:
        from . import tags as tagmod
        rows = [r for r in tagmod._load() if r[1] == 0 and not re.search(r"\d|[^\x00-\x7f]", r[0])][:N_DICT]
        names = [r[0].replace("_", " ") for r in rows]
        todo = [n for n in names if n not in MANUAL]
        _state.update(total=len(todo))
        _model(EN_DE)
        _state["phase"] = "übersetze Tags ins Deutsche"
        res = _mt(todo, EN_DE, beams=1, batch=64, progress=lambda n: _state.update(done=n))
        d = {}
        for en, de in zip(todo, res):
            de = de.strip().rstrip(".")
            if de and len(de) <= 60 and de.lower() != en:
                d[en] = de
        DICT_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")
        _dict = None
        _rev = None
        _state["phase"] = "fertig"
    except Exception as e:
        _state.update(error=str(e), phase="Fehler")
        print("Deutsches Tag-Wörterbuch fehlgeschlagen:", e)
    finally:
        _state["running"] = False


def status() -> dict:
    return {**_state, "dict_ready": DICT_FILE.exists(), "models": list(_models)}


def _reverse() -> dict:
    """Deutsch (normalisiert) -> Tag; handgepflegte Begriffe haben Vorrang, sonst der häufigere Tag."""
    global _rev
    if _rev is None:
        cnt = _counts()
        rev: dict = {}
        for tag, de in de_dict().items():
            for variant in re.split(r"\s*[(/]\s*|\)", de):
                k = norm_de(variant)
                if len(k) < 2:
                    continue
                old = rev.get(k)
                pri = 2 if tag in MANUAL else 1
                if not old or (pri, cnt.get(tag, 0)) > (old[1], cnt.get(old[0], 0)):
                    rev[k] = (tag, pri)
        for k, tag in EXTRA.items():
            rev[norm_de(k)] = (tag, 3)
        _rev = {k: v[0] for k, v in rev.items()}
    return _rev


def search_de(q: str, limit: int = 10) -> list[tuple[str, str]]:
    """Deutsche Suchanfrage -> [(tag, deutsch)] nach Häufigkeit; Treffer am Anfang eines Worts."""
    q = norm_de(q)
    if len(q) < 2:
        return []
    cnt = _counts()
    d = de_dict()
    rx = re.compile(r"(^|[\s\-(])" + re.escape(q))
    hits: dict = {}
    for k, tag in _reverse().items():
        if k.startswith(q) or (len(q) >= 3 and rx.search(k)):
            if tag not in hits:
                hits[tag] = (0 if k.startswith(q) else 1, -cnt.get(tag, 0))
    best = sorted(hits, key=lambda t: hits[t])[:limit]
    return [(t, d.get(t) or next((k for k, v in _reverse().items() if v == t), "")) for t in best]


def german_of(tag: str) -> str | None:
    return de_dict().get(tag.replace("_", " ").lower())


# ------------------------------------------------------------------ Anzeige „Prompts auf Deutsch“
QUALITY_DE = {  # Qualitäts-/Negativ-Tags: stehen in keiner Tagliste, kommen aber in fast jedem Prompt vor
    "masterpiece": "Meisterwerk", "best quality": "beste Qualität", "amazing quality": "herausragende Qualität",
    "high quality": "hohe Qualität", "good quality": "gute Qualität", "normal quality": "normale Qualität",
    "low quality": "niedrige Qualität", "worst quality": "schlechteste Qualität", "bad quality": "schlechte Qualität",
    "very aesthetic": "sehr ästhetisch", "aesthetic": "ästhetisch", "displeasing": "unschön", "very displeasing": "sehr unschön",
    "absurdres": "sehr hohe Auflösung", "highres": "hohe Auflösung", "lowres": "niedrige Auflösung", "newest": "neuester Stil",
    "recent": "neuerer Stil", "mid": "mittlerer Zeitraum", "early": "früher Stil", "old": "alter Stil",
    "bad anatomy": "fehlerhafte Anatomie", "bad hands": "fehlerhafte Hände", "bad feet": "fehlerhafte Füße",
    "extra fingers": "zusätzliche Finger", "missing fingers": "fehlende Finger", "fewer digits": "zu wenige Finger",
    "extra digits": "zu viele Finger", "extra arms": "zusätzliche Arme", "extra legs": "zusätzliche Beine",
    "deformed": "verformt", "disfigured": "entstellt", "mutated hands": "verformte Hände", "poorly drawn hands": "schlecht gezeichnete Hände",
    "poorly drawn face": "schlecht gezeichnetes Gesicht", "jpeg artifacts": "JPEG-Artefakte", "blurry": "unscharf",
    "signature": "Signatur", "watermark": "Wasserzeichen", "username": "Benutzername", "artist name": "Künstlername",
    "text": "Text", "error": "Fehler", "cropped": "abgeschnitten", "censored": "zensiert", "uncensored": "unzensiert",
    "sketch": "Skizze", "monochrome": "einfarbig", "greyscale": "Graustufen", "logo": "Logo", "simple background": "einfacher Hintergrund",
    "nsfw": "freizügig (NSFW)", "sfw": "jugendfrei (SFW)", "safe": "harmlos", "sensitive": "anzüglich", "questionable": "fragwürdig",
    "explicit": "explizit", "score 9": "Wertung 9", "score 8 up": "Wertung ab 8", "score 7 up": "Wertung ab 7",
}
MT_FILE = TAGGER_DIR / "tags_de_mt.json"   # per Modell übersetzte Tags, die nicht im Wörterbuch stehen
_mtc: dict | None = None
_cats: dict | None = None
_mt_lock = threading.Lock()


def _mt_cache() -> dict:
    global _mtc
    if _mtc is None:
        try:
            _mtc = json.loads(MT_FILE.read_text(encoding="utf-8")) if MT_FILE.exists() else {}
        except Exception:
            _mtc = {}
    return _mtc


def _tag_cat(key: str) -> int | None:
    """Danbooru-Kategorie eines Tags (0 allgemein, 1 Künstler, 3 Werk, 4 Figur, 5 Meta) – None, wenn unbekannt."""
    global _cats
    if _cats is None:
        from . import tags as tagmod
        c: dict = {}
        for name, cat, cnt, alias in tagmod._load():
            c.setdefault(name.replace("_", " ").lower(), cat)
        _cats = c
    return _cats.get(key)


def _mt_ok(key: str) -> bool:
    """Nur Beschreibungen übersetzen – keine Figuren-, Werk- oder Künstlernamen, keine LoRA-Trigger (Kunstwörter)."""
    if not key or len(key) > 120 or not re.fullmatch(r"[a-z][a-z' \-]*[a-z]", key):
        return False
    cat = _tag_cat(key)
    if cat is not None:
        return cat in (0, 5)
    return len(key.split()) >= 3  # unbekannt: nur ganze Wortgruppen (Freitext), keine Einzelwörter wie Trigger


def _clean(t: str) -> str:
    t = re.sub(r"^\(+|(:[\d.]+)?\)+$", "", str(t)).replace("\\", "").strip()
    return re.sub(r"\s+", " ", t.replace("_", " ")).lower()


def german_many(tags: list, mt: bool = False) -> dict:
    """Tag → deutsch für die Anzeige unter den Prompt-Feldern. mt: Unbekanntes mit dem Übersetzungsmodell (offline) übersetzen."""
    out, todo = {}, {}
    d, mc = de_dict(), _mt_cache()
    for t in tags:
        k = _clean(t)
        de = QUALITY_DE.get(k) or d.get(k) or mc.get(k)
        if de:
            out[t] = de
        elif mt and k not in mc and _mt_ok(k):
            todo.setdefault(k, []).append(t)
    if todo:
        keys = list(todo)[:120]
        with _mt_lock:
            res = _mt(keys, EN_DE, beams=1, batch=32)
            for k, de in zip(keys, res):
                de = de.strip().rstrip(".")
                ok = de and len(de) <= 160 and de.lower() != k
                mc[k] = de if ok else ""   # "" = versucht, nichts Brauchbares – nicht nochmal übersetzen
                if ok:
                    for t in todo[k]:
                        out[t] = de
            try:
                tmp = MT_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(mc, ensure_ascii=False, indent=0), encoding="utf-8")
                tmp.replace(MT_FILE)
            except OSError:
                pass
    return out


# ------------------------------------------------------------------ Englisch -> Tags
STOP = {"a", "an", "the", "her", "his", "their", "its", "is", "are", "was", "be", "she", "he", "it", "they", "who",
        "which", "that", "this", "of", "to", "in", "on", "at", "from", "into", "by", "has", "have", "very", "some",
        "there", "and", "or", "as", "for", "up", "out", "one's", "while", "being", "also", "so", "just", "him", "them"}
EN_SPECIAL = {"girl": "1girl", "a girl": "1girl", "one girl": "1girl", "woman": "1girl", "young woman": "1girl",
              "two girls": "2girls", "two women": "2girls", "three girls": "3girls", "boy": "1boy", "a boy": "1boy",
              "man": "1boy", "young man": "1boy", "two boys": "2boys", "girls": "multiple girls", "boys": "multiple boys",
              "whole body": "full body", "horsetail": "ponytail", "pigtails": "twintails", "tree trunk": "log",
              "bathing suit": "swimsuit", "smiling": "smile", "smiles": "smile", "laughs": "laughing", "pointed ears": "pointy ears",
              "looks at the viewer": "looking at viewer", "looks at viewer": "looking at viewer", "over her shoulder": "looking over shoulder",
              "over his shoulder": "looking over shoulder", "close up": "close-up", "winter jacket": "winter coat"}


def _phrases() -> dict:
    global _phr
    if _phr is None:
        from . import tags as tagmod
        m: dict = {}
        for name, cat, cnt, alias in tagmod._load():
            if cat not in (0, 3, 4, 5):
                continue
            tag = name.replace("_", " ")
            for k in [tag] + [a.replace("_", " ") for a in alias.split(",") if a and cat in (0, 4)]:
                k = k.strip()
                if k and (k not in m or m[k][1] < cnt):
                    m[k] = (tag, cnt)
        _phr = m
    return _phr


def _variants(w: str) -> list[str]:
    v = [w]
    if w.endswith("ies") and len(w) > 4:
        v.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 3:
        v.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        b = w[:-1]
        v += [b, b + "ing", b[:-1] + "ing" if b.endswith("e") else b + b[-1] + "ing"]
    elif not w.endswith("ing") and len(w) > 2:
        v += [w + "ing", w[:-1] + "ing" if w.endswith("e") else w + w[-1] + "ing"]
    return v


def _lookup(words: list[str]):
    phr = _phrases()
    cands = [" ".join(words)]
    if len(words) > 2:
        inner = [w for w in words[1:-1] if w not in STOP]
        cands.append(" ".join([words[0], *inner, words[-1]]))
    for c in cands:
        if c in EN_SPECIAL:
            return EN_SPECIAL[c]
        if c in phr and (len(words) > 1 or phr[c][1] >= 50):
            return phr[c][0]
    first, last = words[0], words[-1]
    for f in _variants(first):
        for l in (_variants(last) if len(words) > 1 else [f]):
            c = " ".join([f, *words[1:-1], l]) if len(words) > 1 else f
            if c in phr and phr[c][1] >= 100:
                return phr[c][0]
    return None


# Handlungen mit Ziel ("looks at a house"): Verbform -> (ing-Form, Präpositionen, Familie)
_VERBS = {}
for forms, ing, preps, fam in [
    ("look looks looking gaze gazes gazing stare stares staring watch watches watching", "looking", ("at", "to", "towards", "toward", "into"), "look"),
    ("hold holds holding carry carries carrying", "holding", (), "hold"),
    ("sit sits sitting", "sitting", ("on", "in", "at", "under", "by", "beside", "next"), "pos"),
    ("stand stands standing", "standing", ("on", "in", "at", "under", "by", "beside", "next", "in front of"), "pos"),
    ("lie lies lying", "lying", ("on", "in", "under"), "pos"),
    ("lean leans leaning", "leaning", ("on", "against"), "pos"),
    ("point points pointing", "pointing", ("at",), "look"),
    ("hug hugs hugging", "hugging", (), "hold"),
]:
    for f in forms.split():
        _VERBS[f] = (ing, preps, fam)
_ING_NOUNS = {"building", "ceiling", "painting", "ring", "king", "wing", "clothing", "evening", "morning", "string",
              "swing", "spring", "thing", "sling", "railing", "awning", "drawing", "earring", "stocking", "stockings"}
_VIEWER = {"viewer", "camera", "you", "us", "spectator", "observer", "beholder"}
_DET = {"a", "an", "the", "her", "his", "their", "its", "my", "your", "some", "one"}
_NOISE = {"looks", "look", "seems", "appears", "gets", "makes", "does", "very", "really"}  # nie als Rest anzeigen


def _actions(words: list[str], phr: dict) -> tuple[list[str], list[str], list[str]]:
    """Findet "verb (präp) objekt" und gibt (Tags, Phrasen, übrige Wörter) zurück."""
    tags, phrases, keep, i = [], [], [], 0
    while i < len(words):
        w = words[i]
        if w not in _VERBS:
            keep.append(w); i += 1
            continue
        ing, preps, fam = _VERBS[w]
        j, prep = i + 1, ""
        if preps:
            if j < len(words) and words[j] in preps:
                prep = words[j]; j += 1
                if prep in ("next", "in") and j < len(words) and words[j] in ("to", "front"):
                    prep += " " + words[j]; j += 1
                    if prep == "in front" and j < len(words) and words[j] == "of":
                        prep += " of"; j += 1
            elif fam != "pos":
                keep.append(w); i += 1
                continue
        while j < len(words) and words[j] in _DET:
            j += 1
        obj = []
        while j < len(words) and len(obj) < 3 and words[j] not in STOP and words[j] not in _VERBS \
                and not (words[j].endswith("ing") and words[j] not in _ING_NOUNS):  # "chair reading a book"
            obj.append(words[j]); j += 1
        if not obj or (fam == "pos" and not prep):
            keep.append(w); i += 1
            continue
        o = " ".join(obj)
        o_sing = " ".join(obj[:-1] + [_variants(obj[-1])[1] if len(_variants(obj[-1])) > 1 else obj[-1]])
        if fam == "look" and ing == "looking" and obj[-1] in _VIEWER:
            tags.append("looking at viewer")
        else:
            base = f"{ing} {prep}".strip()
            hit = next((phr[c][0] for c in (f"{base} {o}", f"{base} {o_sing}") if c in phr), None)
            obj_tag = phr.get(o) or phr.get(o_sing)
            obj_tag = obj_tag[0] if obj_tag and obj_tag[1] >= 50 else None
            if hit:
                tags.append(hit)  # z. B. "holding sword" – das Objekt steckt schon drin
            else:
                if fam == "pos" and ing in phr:
                    tags.append(phr[ing][0])
                # "steht im Wald": Ort-Tag reicht, keine Extra-Phrase
                if not (fam == "pos" and prep in ("in", "at", "by") and obj_tag):
                    phrases.append(f"{base} {o}")
                if obj_tag:
                    tags.append(obj_tag)
        i = j
    return tags, phrases, keep


def en_to_tags(text: str) -> tuple[list[str], list[str]]:
    tags, rest = [], []
    en_to_tags.phrases = []
    phr = _phrases()
    for chunk in re.split(r"[,.;:!?]|\band\b|\bwith\b|\bwhile\b|\bwearing\b|\bwears\b", text.lower()):
        words = [w.replace("'s", "") for w in re.findall(r"[a-z0-9][a-z0-9'\-]*", chunk)]
        # Sonderfälle wie "over her shoulder" zuerst, dann Handlungen mit Ziel
        joined = " ".join(words)
        if not any(k in joined for k in ("over her shoulder", "over his shoulder", "looks at the viewer", "looks at viewer")):
            a_tags, a_phr, words = _actions(words, phr)
            tags += a_tags + a_phr
            en_to_tags.phrases += a_phr
        # "lange weiße Haare" -> long hair + white hair
        for noun in ("hair", "eyes"):
            if noun in words:
                j = words.index(noun)
                adj = [w for w in words[max(0, j - 3):j] if w not in STOP]
                hits = [f"{a} {noun}" for a in adj if f"{a} {noun}" in phr]
                if len(hits) >= 2:
                    tags += [phr[h][0] for h in hits]
                    words = words[:max(0, j - 3)] + words[j + 1:]
        i, miss = 0, []
        while i < len(words):
            hit = None
            for n in range(min(5, len(words) - i), 0, -1):
                seg = words[i:i + n]
                if seg[0] in STOP or seg[-1] in STOP:
                    continue
                t = _lookup(seg)
                if t:
                    hit = (n, t)
                    break
            if hit:
                if miss:
                    rest.append(" ".join(miss)); miss = []
                tags.append(hit[1]); i += hit[0]
            else:
                if words[i] not in STOP and words[i] not in _NOISE:
                    miss.append(words[i])
                i += 1
        if miss:
            rest.append(" ".join(miss))
    return tags, rest


# ------------------------------------------------------------------ Freitext
def _protected() -> tuple[set, dict]:
    """Figurennamen (Danbooru) und LoRA-Trigger – werden nie übersetzt."""
    from . import lora_info, tags as tagmod
    chars = set(lora_info.character_tags())
    trig = {t.lower(): t for t, _ in tagmod._lora_triggers()}
    return chars, trig


def translate_text(text: str, direction: str = "de-en") -> str:
    """Freier Text für den Übersetzer: Zeilen bleiben erhalten, lange Zeilen werden in Sätze zerlegt
    (das Modell schneidet sonst nach ~128 Token ab)."""
    name = EN_DE if direction == "en-de" else DE_EN
    lines = text.split("\n")
    parts = []  # (Zeile, Satz) – leere Zeilen bleiben leer
    for i, ln in enumerate(lines):
        for s in re.split(r"(?<=[.!?…])\s+", ln.strip()):
            if s.strip():
                parts.append((i, s.strip()))
    if not parts:
        return ""
    out = _mt([s for _, s in parts], name, beams=4, batch=16, max_new=256)
    res = [[] for _ in lines]
    for (i, _), t in zip(parts, out):
        res[i].append(t.strip())
    return "\n".join(" ".join(r) for r in res)


def translate_prompt(text: str) -> dict:
    chars, trig = _protected()
    rev = _reverse()
    phr = _phrases()
    segs = [s.strip() for s in re.split(r"[,\n;]+", text) if s.strip()]
    items, queue = [], []
    for s in segs:
        n = norm_de(s)
        if n in rev:
            items.append({"src": s, "tags": [rev[n]], "how": "Wörterbuch"})
            continue
        low = s.lower().strip()
        if low in trig:
            items.append({"src": s, "tags": [trig[low]], "how": "LoRA-Trigger"})
            continue
        if low.replace("_", " ") in chars:
            items.append({"src": s, "tags": [low.replace("_", " ")], "how": "Figur"})
            continue
        if re.fullmatch(r"[a-z0-9 \-_()']+", low) and low.replace("_", " ") in phr and not re.search(r"[äöüß]", low):
            items.append({"src": s, "tags": [phr[low.replace('_', ' ')][0]], "how": "schon englisch"})
            continue
        # geschützte Wörter herausnehmen, Rest übersetzen
        words = s.split()
        keep, rest_words, i = [], [], 0
        while i < len(words):
            found = None
            for n_ in (3, 2, 1):
                cand = " ".join(words[i:i + n_]).lower().strip(".,!?")
                if i + n_ <= len(words) and (cand in chars or cand in trig):
                    found = (n_, trig.get(cand, cand))
                    break
            if found:
                keep.append(found[1]); i += found[0]
            else:
                rest_words.append(words[i]); i += 1
        item = {"src": s, "tags": keep, "how": "übersetzt"}
        items.append(item)
        rest = " ".join(rest_words).strip()
        if rest:
            # einzelne Wörter, die im Wörterbuch stehen, direkt nehmen
            if norm_de(rest) in rev:
                item["tags"].append(rev[norm_de(rest)])
            else:
                queue.append((item, rest))
    if queue:
        out = _mt([r for _, r in queue], DE_EN)
        for (item, _), en in zip(queue, out):
            t, miss = en_to_tags(en)
            item["tags"] += t
            item["phrases"] = list(en_to_tags.phrases)
            item["en"] = en
            item["unmatched"] = miss
    seen, flat = set(), []
    for it in items:
        uniq = []
        for t in it["tags"]:
            if t not in seen:
                seen.add(t); uniq.append(t); flat.append(t)
        it["tags"] = uniq
    d = de_dict()
    return {"items": items, "tags": flat, "german": {t: d.get(t) for t in flat if d.get(t)}}
