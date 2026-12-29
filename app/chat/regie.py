"""Regie für gezeichnete Bilder: verbindet das Sprachmodell mit dem Bild-Modell, in beide Richtungen.

Hin: Das Sprachmodell wählt Ausschnitt, Blick, Miene, Haltung und Hand aus festen Listen und nennt ein paar Dinge dazu. Daraus werden Tags,
wie sie das gezeichnete Modell gelernt hat. Freie Worte kommen erst durch die Listen in studio.py und look.py.
Zurück: Der Tagger, der jedes Bild ohnehin prüft, sagt auch, ob das Bestellte zu sehen ist. Danach wird das bessere Bild ausgesucht, Fehlendes
beim nächsten Versuch betont, und die Figur erfährt, was wirklich auf ihrem Foto ist."""
from __future__ import annotations

import csv
import json
import re
from functools import lru_cache

from ..config import TAGGER_DIR
from . import look, shape, studio

# Name für das Sprachmodell → (Tags für den Auftrag, woran der Tagger es erkennt (eins davon genügt))
SHOT = {"Selfie": ("selfie, upper body", "selfie outstretched_arm reaching_towards_viewer"), "Spiegel-Selfie": ("selfie, mirror, holding phone, smartphone, upper body", "mirror holding_phone smartphone reflection"),
        "nah am Gesicht": ("portrait, close-up", "portrait close-up"), "Oberkörper": ("upper body", "upper_body"), "bis zu den Knien": ("cowboy shot", "cowboy_shot"), "schiefer Schnappschuss": ("dutch angle, upper body", "dutch_angle")}
GAZE = {"in die Kamera": ("looking at viewer", "looking_at_viewer"), "zur Seite": ("looking to the side", "looking_to_the_side"), "nach unten": ("looking down", "looking_down"), "Augen zu": ("closed eyes", "closed_eyes")}
FACE = {"lächelt leicht": ("light smile, closed mouth", "light_smile smile"), "strahlt": ("smile, open mouth, happy", "smile :d happy"), "grinst": ("grin, smile", "grin"), "lacht": ("laughing, open mouth, smile", "laughing :d open_mouth"),
        "grinst frech": ("smirk", "smirk grin smug"), "zwinkert": ("one eye closed, smile", "one_eye_closed"), "müde": ("sleepy, half-closed eyes", "sleepy half-closed_eyes bags_under_eyes"), "gelangweilt": ("bored, half-closed eyes, closed mouth", "bored half-closed_eyes expressionless"),
        "ernst": ("serious, closed mouth", "serious closed_mouth expressionless"), "nachdenklich": ("thinking, closed mouth", "thinking hand_on_own_chin closed_mouth"), "genervt": ("annoyed, frown", "annoyed frown furrowed_brow unamused"),
        "schmollt": ("pout, frown", "pout :t frown"), "wütend": ("angry, v-shaped eyebrows, clenched teeth", "angry v-shaped_eyebrows clenched_teeth"), "verlegen": ("embarrassed, light blush, light smile", "embarrassed blush light_blush"), "überrascht": ("surprised, wide-eyed, open mouth", "surprised wide-eyed :o"),
        "traurig": ("sad, frown", "sad frown tears"), "den Tränen nah": ("sad, tears, frown", "tears crying tearing_up"), "ängstlich": ("scared, wide-eyed, sweatdrop", "scared wide-eyed nervous sweatdrop"), "entschlossen": ("determined, serious, v-shaped eyebrows", "determined serious v-shaped_eyebrows"),
        "stolz": ("smug, smile", "smug smile"), "gleichgültig": ("expressionless, closed mouth", "expressionless closed_mouth")}
POSE = {"steht": ("standing", "standing"), "sitzt": ("sitting", "sitting"), "geht": ("walking", "walking"), "lehnt an der Wand": ("against wall, leaning back", "against_wall leaning_back leaning"), "stützt den Kopf auf": ("head rest, elbow rest, sitting", "head_rest elbow_rest hand_on_own_cheek"),
        "Arme verschränkt": ("crossed arms", "crossed_arms"), "sitzt am Schreibtisch": ("sitting, desk", "desk sitting"), "in eine Decke gewickelt": ("wrapped in blanket, blanket, sitting", "blanket")}
HAND = {"nichts": ("", ""), "hält das Ding": ("holding", "holding"), "winkt": ("waving", "waving"), "Peace-Zeichen": ("v", "v double_v"), "Daumen hoch": ("thumbs up", "thumbs_up"), "Hand an der Wange": ("hand on own cheek, hand on own face", "hand_on_own_cheek hand_on_own_face"),
        "Hand an der Stirn": ("facepalm, hand on own forehead", "facepalm hand_on_own_forehead hand_on_own_head"), "Finger vor dem Mund": ("finger to mouth", "finger_to_mouth shushing")}
LISTS = {"ausschnitt": SHOT, "blick": GAZE, "miene": FACE, "haltung": POSE, "hand": HAND}
# Fällt auf einem Bild auf, auch wenn es niemand bestellt hat
AROUND = {"cat": "Katze", "dog": "Hund", "window": "Fenster", "rain": "Regen", "snow": "Schnee", "night_sky": "Nachthimmel", "potted_plant": "Topfpflanze", "flower": "Blumen", "tree": "Bäume", "book": "Buch", "bookshelf": "Bücherregal", "laptop": "Laptop", "monitor": "Bildschirm",
          "television": "Fernseher", "cup": "Tasse", "mug": "Tasse", "food": "Essen", "cake": "Kuchen", "umbrella": "Regenschirm", "bicycle": "Fahrrad", "car": "Auto", "bag": "Tasche", "headphones": "Kopfhörer", "guitar": "Gitarre", "lamp": "Lampe", "blanket": "Decke", "stuffed_toy": "Kuscheltier"}
# Die Orte aus studio._PLACE in den Worten der Bildseite, von Hand: Wort für Wort übersetzt würde aus der Eingangshalle ein Becken und aus dem Fahrersitz ein Auto von außen
SPOT = {
    "entrance hall of a public indoor pool with large windows, sports bag over the shoulder": "indoors, hallway, window, duffel bag",
    "pottery studio, shelves with clay pots": "indoors, workshop, shelf, vase", "park path with trees": "outdoors, park, path, tree",
    "country road, a racing bicycle beside the person": "outdoors, road, bicycle, field", "front seat of an ambulance vehicle": "car interior, seatbelt, sitting",
    "break room of an ambulance station": "indoors, table, chair, locker", "bright physiotherapy practice, exercise balls and a shelf in the background": "indoors, exercise ball, shelf", "physiotherapy practice, exercise balls and a shelf in the background": "indoors, exercise ball, shelf",
    "waiting room with chairs and magazines": "indoors, chair, sitting, magazine (object)", "hair salon, chair in front of a mirror": "indoors, hair salon, chair, mirror",
    "public library between bookshelves": "indoors, library, bookshelf", "behind the counter of a bakery, bread rolls": "indoors, bakery, counter, bread",
    "cosy pub, blurred background": "indoors, bar (place), table, blurry background", "car repair shop, small old car in the background": "indoors, garage, car, tools",
    "driver seat of a small parked car": "car interior, seatbelt, sitting", "supermarket aisle, shopping basket": "indoors, supermarket, shelf, shopping basket",
    "office desk with a monitor and paper folders": "indoors, office, desk, monitor", "park bench near an office building": "outdoors, bench, tree, building",
    "small cafe table with lunch": "indoors, cafe, table, food", "city street with parked bicycles": "outdoors, street, city, bicycle",
    "pavement in front of an office building": "outdoors, street, building", "pedestrian street in a small town": "outdoors, street, town, shop",
    "small balcony with potted plants": "outdoors, balcony, potted plant", "park path with trees and a bench": "outdoors, park, tree, bench",
    "living room of a family house, wooden table": "indoors, living room, wooden table", "small kitchen, pot on the stove": "indoors, kitchen, stove, pot",
    "living room with a laundry basket full of folded sweaters": "indoors, living room, laundry basket", "break room at work, coffee machine": "indoors, table, chair, coffee maker",
    "small kitchen table with a coffee mug": "indoors, kitchen, table", "hallway of a flat next to a bicycle": "indoors, hallway, bicycle",
    "living room with a ukulele": "indoors, living room, ukulele", "desk at home with a laptop": "indoors, desk, laptop, sitting",
    "cosy room corner with a cushion, wrapped in a thick blanket": "indoors, blanket, pillow", "living room, sitting on a sofa": "indoors, living room, couch, sitting"}
GOOD = "masterpiece, best quality, amazing quality, very aesthetic, absurdres, general"
SEEN = 0.35      # ab diesem Wert ist etwas zu sehen
ENOUGH = 0.7     # so viel vom Bestellten genügt
_STOP = set("a an the of with some her his its their on in at and or by from to into near next very small big little large old new half full empty warm cold tiny messy nice cute chipped cozy cosy one two three few several".split())
_VAGUE = set("light lights broken pulling screen sign signature pattern border bar box line shadow set case bill card cover open closed looking holding".split())
_ROOM = set("kitchen office bathroom bedroom library cafe restaurant garden balcony airship ship train car bus forest castle tavern city street park beach church temple".split())  # auch als Beiwort brauchbar: „office desk“
_COLOR = set("red blue green yellow orange pink purple black white grey gray brown golden silver".split())
_BODY = re.compile(r"(?:^|_)(?:hair|eyes?|eyebrows?|eyelashes|skin|breasts?|thighs?|legs?|arms?|shoulders?|neck|collarbone|mouth|lips?|teeth|nose|ears?|face|body|girls?|boys?|focus|solo|breath|sweat|navel|stomach|hips?|back|chest|knees?|feet|toes|barefoot|male|female|mature|old|aged)(?:_|$)")


# ------------------------------------------------------------------ Tags
@lru_cache(1)
def known() -> dict[str, int]:
    """Alle Merkmale, die der Tagger erkennt, mit ihrer Häufigkeit. Ohne die Datei gibt es ohnehin keine Bilder."""
    try:
        with open(TAGGER_DIR / "selected_tags.csv", encoding="utf-8") as f:
            return {r["name"]: int(r["count"]) for r in csv.DictReader(f) if r["category"] == "0"}
    except OSError:
        return {}


@lru_cache(1)
def _other() -> dict[str, str]:
    """Andere Namen für dieselbe Sache („sofa“ → „couch“), aus der Tagliste der Bildseite, falls sie schon da ist."""
    out = {}
    try:
        with open(TAGGER_DIR / "danbooru.csv", encoding="utf-8") as f:
            for r in csv.reader(f):
                if len(r) > 3 and r[1] == "0" and r[0] in known():
                    out |= {a: r[0] for a in r[3].split(",") if a and a not in known() and a not in out}
    except OSError:
        pass
    return out


@lru_cache(1)
def _german() -> dict[str, str]:
    try:
        return json.loads((TAGGER_DIR / "tags_de.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def clean(tag: str) -> bool:
    """Darf dieses Merkmal bestellt werden? Alles, was look.py auf keinem Bild duldet, auch nicht."""
    return not any(rx.fullmatch(tag) for rx, _ in look.TAGS) and studio.allowed(tag.replace("_", " "))


def _find(words: list[str]) -> str | None:
    """Merkmal zu genau diesen Worten, auch in der Einzahl."""
    t = "_".join(words)
    for k in (t, t[:-1] if t.endswith("s") else t, t[:-2] if t.endswith("es") else t):
        k = _other().get(k, k) if len(words) == 1 else k  # bei mehreren Worten meint der andere Name oft etwas anderes
        if known().get(k, 0) >= (1500 if len(words) == 1 else 200) and not (len(words) == 1 and (k in _COLOR or k in _VAGUE or len(k) < 3)):
            return k
    return None


def tags(text: str, most: int = 6) -> list[tuple[str, str | None]]:
    """Freie englische Stichworte → [(Worte für den Auftrag, Merkmal zum Wiedererkennen oder None)]. Was kein Tag ist, bleibt als kurzer Text stehen."""
    out: list[tuple[str, str | None]] = []

    def add(say: str, tag: str | None):
        if say and (tag is None or clean(tag)) and studio.allowed(say) and say not in [s for s, _ in out] and (tag is None or tag not in [t for _, t in out]):
            out.append((say, tag))
    for part in text.lower().split(","):
        words = re.findall(r"[a-z0-9][a-z0-9'-]*", part)
        if not words:
            continue
        if k := _find(words):
            add(k.replace("_", " "), k)
            continue
        i, hit = 0, False
        while i < len(words):
            n, k = next(((n, k) for n in range(min(4, len(words) - i), 0, -1) if words[i] not in _STOP and (k := _find(words[i:i + n]))), (1, None))
            head = i + n >= len(words) or words[i + n] in _STOP or words[i].endswith("ing") or n > 1 or words[i] in _ROOM  # „electricity bill“ ist keine Elektrizität
            if k and head and not _BODY.search(k):
                color = words[i - 1] if i and words[i - 1] in _COLOR else ""
                add(f"{color} {k.replace('_', ' ')}".strip(), k)
                hit = True
            i += n
        if not hit:
            add(" ".join(w for w in words if w not in ("a", "an", "the"))[:50], None)
    return out[:most]


# ------------------------------------------------------------------ hin: was das Sprachmodell gefragt wird
def fields(*keys: str) -> dict:
    return {k: {"type": "string", "enum": list(LISTS[k])} for k in keys}


def ask(name: str) -> str:
    """Der Teil der Frage, der bei gezeichneten Figuren die freie Szene ersetzt."""
    return (f"ausschnitt, blick, miene, haltung, hand: wie {name} auf dem Foto zu sehen ist, jeweils eins aus der Liste. Nimm, was zur Stimmung im Gespräch und zu dem passt, was {name} gerade macht, nicht jedes Mal Selfie und Lächeln: "
            f"Wer genervt ist, schaut genervt, wer müde ist, müde. „hält das Ding“ nur, wenn unter dinge zuerst etwas steht, das man in der Hand halten kann.\n"
            "szene: ein bis drei Dinge, die auf dem Foto auffallen, auf Englisch, jedes in ein bis drei Worten, mit Kommas, das wichtigste zuerst. Sie passen zum Gespräch und sind alltäglich. "
            "Nicht hinein gehören Miene, Haltung, Ort, Tageszeit, Wetter, Kleidung, Aussehen, Namen, andere Menschen und Text. Beispiel: coffee mug, laptop, cat\n")


def pick(d: dict) -> dict:
    """Die Auswahl des Sprachmodells, nur Bekanntes. Widersprüche gleicht der Code aus."""
    r = {k: d[k] for k, l in LISTS.items() if isinstance(d.get(k), str) and d[k] in l}
    if r.get("miene") == "zwinkert" or r.get("ausschnitt") in ("Selfie", "Spiegel-Selfie") and r.get("blick") in ("zur Seite", "nach unten"):
        r["blick"] = "in die Kamera"
    if r.get("blick") == "Augen zu" and r.get("miene") in ("überrascht", "ängstlich", "müde", "gelangweilt"):
        r.pop("blick")
    if r.get("ausschnitt") == "nah am Gesicht":
        r.pop("haltung", None)
    if r.get("ausschnitt") == "Spiegel-Selfie":
        r.pop("hand", None)  # darin ist das Handy
    if r.get("haltung") == "Arme verschränkt" or r.get("haltung") == "stützt den Kopf auf":
        r.pop("hand", None)
    return r


def _thing(o: dict) -> list[tuple[str, str | None]]:
    """Die Dinge auf dem Bild. Was sie hält, steht mit „holding“ davor, wenn es dafür einen Tag gibt."""
    got = tags(o.get("szene") or "", 3)
    if got and o["regie"].get("hand") == "hält das Ding":
        say, tag = got[0]
        for t in (tag, (tag or "").split("_")[-1]):
            if t and known().get("holding_" + t) and clean("holding_" + t):
                return [("holding " + t.replace("_", " "), "holding_" + t), *got]
        return [("holding " + say, tag or "holding"), *got[1:]]
    return got


def _says(r: dict, *keys: str) -> list[str]:
    return [LISTS[k][r[k]][0] for k in keys if k in r and not (k == "hand" and r[k] == "hält das Ding") and LISTS[k][r[k]][0]]


def _join(*parts: str) -> str:
    out: list[str] = []
    for p in ", ".join(p for p in parts if p).split(", "):
        if p and p not in out:
            out.append(p)
    return ", ".join(out)


def _place(o: dict) -> list[str]:
    """Wo es ist. Steht die Haltung schon in der Regie, gilt sie: nicht zugleich gehen und sitzen."""
    spot = [(s, s) for s in SPOT[o["ort"]].split(", ")] if o["ort"] in SPOT else tags(o["ort"], 6)
    return [s for s, t in spot if not ("haltung" in (o.get("regie") or {}) and re.match(r"(?:sitting|standing|walking|lying|leaning)", t or s))][:5]


def photo(fig: dict, o: dict) -> str:
    """Auftrag für ein Foto einer gezeichneten Figur: wer, Miene und Haltung, Dinge, Kleidung, Ort, Licht, Güte. So ordnet auch die Bildseite."""
    r = o["regie"]
    return _join(studio._who(fig, False, True), *_says(r, "ausschnitt", "blick", "miene", "haltung", "hand"), *(s for s, _ in _thing(o)), studio.DRESSED, o["kleid"], *_place(o), studio.glow(o["licht"]), GOOD)


def thing(o: dict) -> str:
    """Nur ein Ding, kein Mensch."""
    place = [p for p in _place(o) if p not in ("sitting", "seatbelt", "duffel bag")][:3]
    return _join("no humans, still life, close-up", *(s for s, _ in tags(o["szene"], 4)), *place, studio.glow(o["licht"]), GOOD)


def tale(fig: dict, o: dict, shine: str, day: bool = False) -> str:
    """Bild zur Szene im Rollenspiel."""
    return _join(studio._who(fig, False, day), *_says(o["regie"], "miene", "blick"), *(s for s, _ in tags(o["tun"], 6)), studio.DRESSED, *(s for s, _ in tags(o["ort"], 5)), shine, GOOD)


# ------------------------------------------------------------------ zurück: ist zu sehen, was bestellt war?
def looks(fig: dict, r: dict | None = None) -> list[tuple]:
    """Woran man die Figur erkennt."""
    bau, out, r = studio.build(fig, False), [], r or {}
    heavy = {"haarfarbe": 1.5, "augen": 1.0, "haarlaenge": 0.7, "frisur": 0.7, "ohren": 1.2, "bart": 0.8}
    for k, w in heavy.items():
        if k in bau and not (k == "augen" and (r.get("blick") == "Augen zu" or r.get("miene") in ("lacht", "strahlt"))) and not (k != "ohren" and k != "augen" and k != "bart" and bau.get("haarlaenge") == "glatze" and k != "haarlaenge"):
            say = shape.words({k: bau[k]}, False)
            hits = [t.replace(" ", "_") for s in say for t in s.split(", ") if t.replace(" ", "_") in known()]
            if k == "haarlaenge" and hits and hits[0] in ("long_hair", "very_long_hair"):
                hits = ["long_hair", "very_long_hair"]
            if hits:
                out.append((say[0], tuple(hits), w))
    out += [(s, (t,), 0.8) for s in shape.words({"extras": bau.get("extras", [])}, False) if (t := s.replace(" ", "_")) in known()]
    return out


def want(fig: dict | None, o: dict) -> list[tuple]:
    """[(Worte im Auftrag, Merkmale (eins genügt), Gewicht)]: das Aussehen, die Regie und die Dinge."""
    r = {} if o.get("motiv") == "sache" else o.get("regie") or {}  # Ein Ding hat keine Miene
    out = looks(fig, r) if fig else []
    weigh = {"miene": 1.2, "haltung": 0.6, "hand": 0.8, "ausschnitt": 0.4, "blick": 0.4}
    for k in weigh:
        if k in r and not (k == "hand" and r[k] in ("nichts", "hält das Ding")) and not (o["art"] == "szene" and k not in ("miene", "blick")):
            say, hits = LISTS[k][r[k]]
            out.append((say.split(", ")[0], tuple(t for t in hits.split() if t in known()), weigh[k]))
    got = tags(o["szene"], 4) if o.get("motiv") == "sache" else tags(o["tun"], 6) if o["art"] == "szene" else _thing(o) if r else []
    out += [(s, (t,), 1.0) for s, t in got if t]
    if o["art"] == "szene":
        out += [(s, (t,), 0.4) for s, t in tags(o["ort"], 5) if t]
    return [x for x in out if x[1]]


def fit(wanted: list[tuple], seen: dict[str, float]) -> tuple[float, list[str]]:
    """Wie viel vom Bestellten zu sehen ist (0 bis 1), und die Worte für das, was fehlt."""
    full = sum(w for *_, w in wanted)
    if not full:
        return 1.0, []
    hit = {i: max(seen.get(t, 0) for t in ts) for i, (_, ts, _) in enumerate(wanted)}
    return sum(w * min(1.0, hit[i] / SEEN) for i, (*_, w) in enumerate(wanted)) / full, [say for i, (say, *_) in enumerate(wanted) if hit[i] < SEEN]


def louder(prompt: str, missing: list[str]) -> str:
    """Was fehlte, im nächsten Versuch betonen."""
    return ", ".join(f"({p}:1.3)" if p in missing and re.fullmatch(r"[\w' -]+", p) else p for p in prompt.split(", "))


def _name(tag: str, say: str) -> str:
    t = tag.replace("_", " ")
    held = t.startswith("holding ")
    word = _german().get(t[8:] if held else t) or AROUND.get(tag) or (t[8:] if held else say)
    return word + (" in der Hand" if held else "")


def about(o: dict, was: str, seen: dict[str, float]) -> str:
    """Was die Figur über ihr eigenes Bild weiß: ihr Einfall, wenn er zu sehen ist, sonst das, was der Tagger erkennt."""
    asked = [(s, t) for s, t in (tags(o["szene"], 4) if o.get("motiv") == "sache" else _thing(o)) if t]
    there = [(s, t) for s, t in asked if seen.get(t, 0) >= SEEN]
    r, by = o.get("regie") or {}, lambda k: any(seen.get(t, 0) >= SEEN for t in LISTS[k][r[k]][1].split())
    if len(there) == len(asked) and ("miene" not in r or by("miene")):
        parts = [was]
    else:
        parts = [r[k] for k in ("ausschnitt", "miene", "haltung", "hand") if k in r and r[k] not in ("nichts", "hält das Ding") and by(k)] + [_name(t, s) for s, t in there]
        parts = list(dict.fromkeys(parts)) or ["ein einfaches Bild" if o.get("motiv") == "sache" else "ein schlichtes Bild von dir"]
    said = " ".join(parts).lower()
    more = [n for t, n in AROUND.items() if seen.get(t, 0) >= 0.6 and n.lower() not in said and t not in [x for _, x in there] and f"holding_{t}" not in [x for _, x in there]]
    return ", ".join(parts) + (f". Außerdem im Bild: {', '.join(list(dict.fromkeys(more))[:2])}" if more else "")
