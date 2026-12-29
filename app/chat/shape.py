"""Baukasten für das Aussehen eigener Figuren: feste Auswahl, feste Worte.

In der Karte stehen nur Kennungen aus dieser Liste ({"haarfarbe": "rot"}). Was daraus im Bildauftrag wird, setzt der Code. Darum
kommt hier nichts Freies an den Listen in studio.py vorbei, und dort dürfen Worte zum Körperbau weiter verboten bleiben. Alle
Figuren sind erwachsen und auf jedem Bild angezogen: Hier geht es um die Statur, nicht um Haut."""
from __future__ import annotations

import re

from ..config import WEB_DIR

STYLES = {"foto": "Realistisch", "anime": "Anime"}
# Gruppe → (Name, für wen, nur gezeichnet?, Kennung → (Name, Worte fürs Foto, Worte für Anime (None: dieselben), Farbfeld, woran man es in einer englischen Beschreibung erkennt))
GROUPS = {
    "statur": ("Körperbau", "wmd", False, {
        "schlank": ("schlank", "slim build", "slim", "", r"slim|slender|thin|lean"), "normal": ("durchschnittlich", "average build", "", "", r"average build"),
        "sportlich": ("sportlich", "athletic build", "toned", "", r"athletic|fit|toned"), "muskulös": ("muskulös", "muscular build, broad shoulders", "muscular", "", r"muscular"),
        "kurvig": ("kurvig", "curvy build", "curvy", "", r"curvy"), "mollig": ("mollig", "plus-size, chubby build", "plump", "", r"chubby|plump|plus-size"), "kräftig": ("kräftig", "stocky, heavyset build", "stocky build", "", r"stocky|heavyset|burly")}),
    "groesse": ("Größe", "wmd", False, {"klein": ("klein", "", "", "", ""), "mittel": ("mittel", "", "", "", ""), "groß": ("groß", "tall", "tall", "", r"tall")}),
    "brust": ("Brust", "wd", False, {"klein": ("klein", "small bust", "small breasts", "", r"small bust"), "mittel": ("mittel", "medium bust", "medium breasts", "", r"medium bust"), "groß": ("groß", "large bust", "large breasts", "", r"large bust")}),
    "hintern": ("Hintern", "wmd", False, {"klein": ("klein", "narrow hips", "narrow hips", "", r"narrow hips"), "mittel": ("mittel", "", "", "", ""), "groß": ("groß", "wide full hips", "wide hips", "", r"wide hips|wide full hips")}),
    "gesicht": ("Gesichtsform", "wmd", False, {"oval": ("oval", "oval face", None, "", r"oval face"), "rund": ("rund", "round face", None, "", r"round face"), "herz": ("herzförmig", "heart-shaped face", None, "", r"heart-shaped face"),
                                               "kantig": ("kantig", "square jaw", None, "", r"(?:strong )?square jaw|angular face")}),
    "haut": ("Hautton", "wmd", False, {
        "blass": ("sehr hell", "very pale skin", "pale skin", "#f6e3d8", r"(?:very )?pale skin"), "hell": ("hell", "fair skin", "", "#efcdb5", r"fair skin|light skin"), "gebräunt": ("gebräunt", "tanned skin", "tan", "#d3a077", r"tan(?:ned)?(?: skin)?"),
        "oliv": ("oliv", "olive skin", "tan, brown skin", "#b98d62", r"olive skin"), "braun": ("braun", "brown skin", "dark skin", "#8d5b3a", r"brown skin"), "dunkel": ("dunkel", "very dark black skin", "very dark skin", "#4f3021", r"dark skin")}),
    "haarfarbe": ("Haarfarbe", "wmd", False, {
        "schwarz": ("schwarz", "black hair", None, "#1b1a1f", r"black"), "dunkelbraun": ("dunkelbraun", "dark brown hair", None, "#3b2519", r"dark(?: brown)?"), "braun": ("braun", "brown hair", None, "#6b4327", r"(?:light )?brown"),
        "dunkelblond": ("dunkelblond", "dark blonde hair", None, "#a5824f", r"dark blonde?"), "blond": ("blond", "blonde hair", None, "#e6c675", r"blonde?"), "platin": ("platinblond", "platinum blonde hair", None, "#efe6cf", r"platinum(?: blonde?)?"),
        "rot": ("rot", "red hair", None, "#a8381e", r"red"), "kupfer": ("kupferrot", "copper red hair", "orange hair", "#c4622d", r"copper red|copper|ginger|auburn"), "grau": ("grau", "grey hair", None, "#8f9197", r"gr[ea]y"), "silber": ("silber", "silver hair", None, "#c9ced6", r"silver"),
        "weiß": ("weiß", "white hair", None, "#f2f2f4", r"white"), "blau": ("blau", "blue hair", None, "#3f6fd8", r"blue"), "türkis": ("türkis", "teal hair", "aqua hair", "#2fb5b0", r"teal|aqua|turquoise"), "grün": ("grün", "green hair", None, "#3d9a53", r"green"),
        "lila": ("lila", "purple hair", None, "#8450c4", r"purple|violet"), "rosa": ("rosa", "pink hair", None, "#ee8fb9", r"pink")}),
    "haarlaenge": ("Haarlänge", "wmd", False, {
        "glatze": ("Glatze", "shaved head", "bald", "", r"shaved head|bald(?: head)?"), "sehr_kurz": ("sehr kurz", "very short hair", None, "", r"very short|buzz ?cut"), "kurz": ("kurz", "short hair", None, "", r"short"), "kinn": ("kinnlang", "chin-length hair", "bob cut", "", r"chin-length|bob(?: cut)?"),
        "schulter": ("schulterlang", "shoulder-length hair", "medium hair", "", r"shoulder-length|medium(?:-length)?"), "lang": ("lang", "long hair", None, "", r"long"), "sehr_lang": ("sehr lang", "very long hair", None, "", r"very long")}),
    "haarart": ("Haarstruktur", "wmd", False, {"glatt": ("glatt", "straight hair", None, "", r"straight"), "wellig": ("wellig", "wavy hair", None, "", r"wavy"), "lockig": ("lockig", "curly hair", None, "", r"curly"), "kraus": ("Afro", "afro hair", "afro", "", r"afro|kinky|coily")}),
    "frisur": ("Frisur", "wmd", False, {
        "offen": ("offen", "hair down", None, "", r"loose|down"), "zopf": ("Pferdeschwanz", "ponytail", None, "", r"ponytail"), "seitenzopf": ("seitlicher Zopf", "side ponytail", None, "", r"side ponytail"), "flechtzopf": ("geflochtener Zopf", "single braid", None, "", r"(?:single )?braid"),
        "dutt": ("Dutt", "hair in a bun", "hair bun", "", r"bun"), "halboffen": ("halb hochgesteckt", "half-up hairstyle", "half updo", "", r"half-up"), "undercut": ("Undercut", "undercut hairstyle", "undercut", "", r"undercut"),
        "zurück": ("zurückgekämmt", "slicked back hair", "hair slicked back", "", r"slicked[- ]back"), "wuschelig": ("verwuschelt", "messy hair", None, "", r"messy|tousled"), "dreads": ("Dreadlocks", "dreadlocks", None, "", r"dreadlocks")}),
    "pony": ("Pony", "wmd", False, {"ohne": ("ohne", "forehead visible", "forehead", "", ""), "gerade": ("gerader Pony", "straight bangs", "blunt bangs", "", r"(?:straight|blunt) bangs"), "seitlich": ("seitlicher Pony", "side-swept bangs", "swept bangs", "", r"side-swept bangs"), "curtain": ("Vorhang-Pony", "curtain bangs", "parted bangs", "", r"curtain bangs")}),
    "augen": ("Augenfarbe", "wmd", False, {
        "braun": ("braun", "brown eyes", None, "#6a4326", r"brown"), "dunkel": ("dunkelbraun", "dark brown eyes", "dark eyes", "#33201a", r"dark brown|dark"), "bernstein": ("bernstein", "amber eyes", None, "#c98a2b", r"amber|hazel"), "grün": ("grün", "green eyes", None, "#4d9a55", r"green"),
        "graugrün": ("graugrün", "grey-green eyes", None, "#7f9a86", r"gr[ea]y-green"), "blau": ("blau", "blue eyes", None, "#4a83cf", r"(?:pale |light )?blue"), "grau": ("grau", "grey eyes", None, "#8b94a0", r"gr[ea]y"),
        "rot": ("rot", "red eyes", None, "#c4302f", r"red"), "lila": ("lila", "purple eyes", None, "#8450c4", r"purple|violet"), "gold": ("golden", "golden eyes", "yellow eyes", "#e0b52e", r"golden|yellow"), "rosa": ("rosa", "pink eyes", None, "#ee8fb9", r"pink")}),
    "bart": ("Bart", "md", False, {"ohne": ("ohne", "clean-shaven", "clean-shaven", "", r"clean-shaven"), "stoppeln": ("Dreitagebart", "stubble", None, "", r"stubble"), "kurz": ("kurzer Bart", "short beard", None, "", r"short beard"), "voll": ("Vollbart", "full beard", "thick beard", "", r"full beard"), "schnurrbart": ("Schnurrbart", "mustache", None, "", r"mou?stache")}),
    "schminke": ("Make-up", "wd", False, {"ohne": ("ungeschminkt", "no makeup, natural look", "", "", r"no makeup"), "dezent": ("dezent", "light makeup", "", "", r"light makeup"), "kräftig": ("kräftig", "bold makeup, red lipstick", "makeup, red lips", "", r"bold makeup|red lipstick"), "gothic": ("Gothic", "gothic makeup, black lipstick", "gothic, black lips", "", r"black lipstick")}),
    "ohren": ("Ohren und Hörner", "wmd", True, {"elf": ("Elfenohren", "pointy elf ears", "elf, pointy ears", "", r"elf ears|pointy ears"), "katze": ("Katzenohren", "cat ears", None, "", r"cat ears"), "fuchs": ("Fuchsohren", "fox ears", None, "", r"fox ears"), "wolf": ("Wolfsohren", "wolf ears", None, "", r"wolf ears"), "hörner": ("Hörner", "horns", None, "", r"horns")}),
    "kleidung": ("Kleidungsstil", "wmd", False, {
        "alltag": ("Alltag", "casual clothes", None, "", r"casual clothes"), "schick": ("schick", "elegant formal clothes", "formal clothes", "", r"elegant clothes|formal clothes"), "büro": ("Büro", "business suit", None, "", r"business suit"), "sport": ("Sportkleidung", "tracksuit", "track suit", "", r"tracksuit"),
        "straße": ("Streetwear", "streetwear, oversized hoodie, long pants", "streetwear, hoodie, long pants", "", r"streetwear"), "rock": ("Lederjacke", "leather jacket and jeans", "leather jacket, jeans", "", r"leather jacket"), "gothic": ("Gothic", "black gothic clothes, long coat", "gothic, black coat", "", r"gothic clothes"),
        "winter": ("Winter", "knit sweater and scarf, long pants", "sweater, scarf, long pants", "", r"sweater and scarf"), "rüstung": ("Rüstung", "medieval plate armor", "full armor", "", r"plate armou?r"), "magie": ("Zaubergewand", "wizard robe and cloak", "robe, cloak", "", r"wizard robe"), "kimono": ("Kimono", "traditional kimono", "kimono", "", r"kimono")}),
}
# Davon gehen mehrere zugleich
EXTRAS = {"brille": ("Brille", "glasses", None, r"glasses"), "sommersprossen": ("Sommersprossen", "freckles", None, r"(?:light )?freckles"), "grübchen": ("Grübchen", "dimples", None, r"dimples"), "leberfleck": ("Leberfleck", "small mole on the cheek", "mole under eye", r"mole"),
          "narbe": ("Narbe im Gesicht", "small facial scar", "scar on face", r"facial scar"), "ohrringe": ("Ohrringe", "earrings", None, r"earrings"), "piercing": ("Nasenpiercing", "nose piercing", None, r"nose (?:piercing|ring|stud)"), "tattoo": ("Tattoo am Arm", "arm tattoo", None, r"arm tattoos?"),
          "strähnen": ("bunte Strähnen", "colored streaks in the hair", "streaked hair", ""), "augenringe": ("Augenringe", "dark circles under the eyes", "bags under eyes", r"dark circles")}
# Aufbau des Editors: Reiter → (Name, seine Reihen von oben nach unten)
TABS = {"gesicht": ("Gesicht", ("gesicht", "haarfarbe", "haarlaenge", "haarart", "frisur", "pony", "augen", "haut", "schminke", "bart", "ohren")), "koerper": ("Körper", ("statur", "groesse", "brust", "hintern")),
        "kleidung": ("Kleidung & Extras", ("kleidung", "extras"))}
CARDS = WEB_DIR / "karten"  # <anime|foto>/<w|m>/<card()>.webp, gemalt von karten_malen.py
_HAIR, _BODY = ("haarfarbe", "haarlaenge", "haarart", "frisur"), ("statur", "brust", "hintern", "groesse")
_FILL = {"hair", "eyes", "in", "a", "an", "the", "with", "and", "tied", "tight", "worn", "build", "natural", "her", "his"}


def style(v) -> str | None:
    return v if isinstance(v, str) and v in STYLES else None


def tidy(v, sex: str = "d") -> dict:
    """Nur bekannte Gruppen und Kennungen, und nur, was zu dieser Figur passt."""
    v = v if isinstance(v, dict) else {}
    out = {k: v[k] for k, (_, who, _, opts) in GROUPS.items() if sex in who and isinstance(v.get(k), str) and v[k] in opts}
    more = [k for k in EXTRAS if isinstance(v.get("extras"), list) and k in v["extras"]]
    return out | ({"extras": more} if more else {})


def sort(text: str) -> tuple[str, dict]:
    """Eine englische Beschreibung in Auswahl und Rest zerlegen: Was sich vollständig einordnen lässt, wandert in die Auswahl, alles andere bleibt Text."""
    rest, got = [], {}
    for part in (p.strip() for p in text.split(",")):
        t = part.lower()
        if re.fullmatch(r"(?:young )?(?:adult|elderly) (?:woman|man|person)|(?:\d+|\{alter\}) years? old", t):  # steht schon in Alter und Geschlecht
            continue
        if re.search(r"\beyes\b", t):
            groups = ("augen",)
        elif re.search(r"\b(?:hair|ponytail|braid|bun|bald|shaved head|undercut|dreadlocks|afro|bob cut|buzz ?cut)\b", t):
            groups = ("haarfarbe", "haarlaenge", "haarart", "frisur")
        else:
            groups = tuple(k for k in GROUPS if k not in (*_HAIR, "augen"))
        found, left = {}, t
        for k in groups:
            hits = [(len(m[0]), o, m) for o, x in GROUPS[k][3].items() if x[4] and (m := re.search(rf"\b(?:{x[4]})\b", left))]
            if hits and k not in got:
                _, o, m = max(hits, key=lambda h: h[0])
                found[k], left = o, left[:m.start()] + " " + left[m.end():]
        if groups[0] not in ("augen", "haarfarbe"):
            for o, x in EXTRAS.items():
                if x[3] and (m := re.search(rf"\b(?:{x[3]})\b", left)):
                    found.setdefault("extras", []).append(o)
                    left = left[:m.start()] + " " + left[m.end():]
        if found and not set(re.findall(r"[^\W_]+", left)) - _FILL:
            got["extras"] = got.get("extras", []) + found.pop("extras", [])
            got |= found
        elif part:
            rest.append(part)
    if not got.get("extras"):
        got.pop("extras", None)
    return ", ".join(rest), got


def words(bau: dict, photo: bool, dressed: bool = False) -> list[str]:
    """Stichworte für den Bildauftrag. dressed: Die Kleidung kommt schon woanders her."""
    out = []
    for k, (_, _, drawn, opts) in GROUPS.items():
        if k in bau and not (drawn and photo) and not (dressed and k == "kleidung"):
            out.append(_pick(opts[bau[k]], photo))
    if bau.get("haarlaenge") == "glatze":  # Farbe und Frisur widersprächen dem
        no = {_pick(GROUPS[k][3][bau[k]], photo) for k in ("haarfarbe", "haarart", "frisur", "pony") if k in bau}
        out = [t for t in out if t not in no]
    out += [_pick(EXTRAS[k], photo) for k in bau.get("extras", [])]
    return [t for t in out if t]


def _pick(x: tuple, photo: bool) -> str:
    return x[1] if photo or x[2] is None else x[2]


def body(bau: dict) -> bool:
    """Gibt es etwas zu sehen, das auf einem reinen Kopfbild fehlt?"""
    return any(k in bau for k in (*_BODY, "kleidung"))


def said(bau: dict) -> str:
    """Ein deutscher Satz für das Sprachmodell, damit die Figur ihr eigenes Aussehen kennt. Ohne Brust und Hintern: Darüber redet hier niemand."""
    name = lambda k: GROUPS[k][3][bau[k]][0]  # noqa: E731
    bald, out = bau.get("haarlaenge") == "glatze", []
    if bald:
        out.append("Glatze")
    elif hair := [name(k) for k in ("haarlaenge", "haarfarbe", "haarart") if k in bau]:
        out.append("Haare " + ", ".join(hair) + (f" ({name('frisur')})" if "frisur" in bau else ""))
    elif "frisur" in bau:
        out.append("Frisur " + name("frisur"))
    if "augen" in bau:
        out.append("Augen " + name("augen"))
    if "gesicht" in bau:
        out.append("Gesicht " + name("gesicht"))
    if "statur" in bau:
        out.append("Körperbau " + name("statur"))
    if bau.get("groesse") in ("klein", "groß"):
        out.append("eher " + name("groesse"))
    if bau.get("bart") not in (None, "ohne"):
        out.append(name("bart"))
    if "ohren" in bau:
        out.append(name("ohren"))
    return "; ".join(out + [EXTRAS[k][0] for k in bau.get("extras", [])])


def card(group: str, option: str) -> str:
    """Name der Bildkarte: Gruppe und Platz der Option in ihrer Liste, ab 1 („haarfarbe-3“). Neues kommt darum immer nur hinten an eine Liste, sonst zeigen die Karten etwas anderes."""
    return f"{group}-{list(EXTRAS if group == 'extras' else GROUPS[group][3]).index(option) + 1}"


def cards() -> dict:
    """Welche Bildkarten es gibt: Stil → w oder m → Name → Zeitstempel, damit nach einem Tausch nicht die alte aus dem Zwischenspeicher kommt."""
    known = {card(k, o) for k, g in GROUPS.items() for o in g[3]} | {card("extras", o) for o in EXTRAS}
    return {s: {x: {f.stem: int(f.stat().st_mtime) for f in sorted((CARDS / s / x).glob("*.webp")) if f.stem in known} for x in ("w", "m")} for s in STYLES}


def options() -> dict:
    """Für das Formular auf der Seite."""
    return {"styles": STYLES, "groups": [{"id": k, "name": n, "sex": who, "drawn": drawn, "options": [[o, x[0], x[3], card(k, o)] for o, x in opts.items()]} for k, (n, who, drawn, opts) in GROUPS.items()],
            "extras": [[k, x[0], card("extras", k)] for k, x in EXTRAS.items()], "tabs": [[k, n, list(rows)] for k, (n, rows) in TABS.items()], "cards": cards()}
