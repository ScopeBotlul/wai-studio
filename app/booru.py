"""Tag-Import: Tags eines Booru-Beitrags (Link oder Danbooru-Nummer) oder einer kopierten Tag-Liste."""
from __future__ import annotations

import html
import re
from urllib.parse import parse_qs, unquote, urlparse

import requests

from . import tags

DANBOORU_LIKE = {"danbooru.donmai.us": "Danbooru", "safebooru.donmai.us": "Danbooru",
                 "aibooru.online": "AIBooru"}
UA = {"User-Agent": "tag-import/1.0"}
RATING = {"g": "general", "s": "sensitive", "q": "questionable", "e": "explicit"}
CATS = ("character", "copyright", "artist", "general", "meta")

# Sexualisierte Minderjährige werden nicht importiert
_NEVER = {"loli", "shota", "toddlercon", "lolidom", "shotadom", "lolicon", "shotacon"}
_CHILD = {"child", "female_child", "male_child", "toddler", "baby", "aged_down", "kindergarten_uniform",
          # Umgebung/Dinge, die auf ein Kind hindeuten (nur zusammen mit sexualisierten Tags ein Ausschluss)
          "playground", "swing_set", "randoseru", "kindergarten", "elementary_school", "elementary_school_student",
          "sandbox", "jungle_gym", "school_swimsuit", "bib", "pacifier", "diaper", "stuffed_animal_hug"}
_SEXUAL = re.compile(r"(^|_)(nude|naked|topless|bottomless|nipples?|pussy|penis|sex|cum|anus|vaginal|fellatio|"
                     r"masturbation|orgasm|erection|cameltoe|areolae?|ass|panties|panty|lingerie|completely_nude|"
                     r"pantyshot|upskirt|underwear|crotch|spread_legs|wardrobe_malfunction|bra|"
                     r"undressing|groping|bdsm|bondage)(_|$)")


def _key(t: str) -> str:
    return re.sub(r"\\([()])", r"\1", t).strip().lower().replace(" ", "_")


def _check(names: list[str], rating: str):
    keys = {_key(n) for n in names}
    if keys & _NEVER or (keys & _CHILD and (rating in ("questionable", "explicit") or any(_SEXUAL.search(k) for k in keys))):
        raise ValueError("Dieser Beitrag wird nicht importiert (sexualisierte Darstellung Minderjähriger).")


def _get(url: str, **params):
    try:
        r = requests.get(url, params=params or None, headers=UA, timeout=20, allow_redirects=False)
    except requests.RequestException as e:
        raise ValueError("Seite nicht erreichbar – Internetverbindung prüfen.") from e
    if r.status_code in (404, 410):
        raise ValueError("Beitrag nicht gefunden.")
    if r.status_code != 200:
        raise ValueError(f"Die Seite hat die Anfrage abgelehnt (HTTP {r.status_code}).")
    return r


def _json(r):
    try:
        return r.json()
    except ValueError as e:
        raise ValueError("Beitrag nicht gefunden.") from e


def _grouped(names: list[str]) -> dict[str, list[str]]:
    """Tags ohne Kategorie-Angabe über die lokale Danbooru-Tagliste einteilen."""
    known: dict[str, str] = {}
    for i in range(0, len(names), 300):
        known.update(tags.categories(names[i:i + 300]))
    out: dict[str, list[str]] = {c: [] for c in CATS}
    for n in names:
        out[known.get(n) if known.get(n) in CATS else "general"].append(n)
    return out


def _danbooru(host: str, pid: str) -> tuple[dict, str, str]:
    p = _json(_get(f"https://{host}/posts/{pid}.json"))
    if "tag_string" not in p:
        raise ValueError("Beitrag nicht gefunden oder nicht öffentlich.")
    return {c: p.get(f"tag_string_{c}", "").split() for c in CATS}, RATING.get(p.get("rating"), ""), DANBOORU_LIKE[host]


def _safebooru(pid: str) -> tuple[dict, str, str]:
    p = _json(_get("https://safebooru.org/index.php", page="dapi", s="post", q="index", json="1", id=pid))
    if not isinstance(p, list) or not p:
        raise ValueError("Beitrag nicht gefunden.")
    return _grouped(html.unescape(p[0].get("tags", "")).split()), str(p[0].get("rating", "")), "Safebooru"


def _gelbooru(pid: str) -> tuple[dict, str, str]:
    # die API verlangt inzwischen einen Schlüssel – die Tag-Leiste der Beitragsseite enthält dieselben Angaben
    t = _get("https://gelbooru.com/index.php", page="post", s="view", id=pid).text
    out: dict[str, list[str]] = {c: [] for c in CATS}
    for cat, name in re.findall(r'class="tag-type-([a-z]+)".*?s=list&(?:amp;)?tags=([^"&]+)"', t, re.S):
        name = html.unescape(unquote(name)).replace("+", "_")
        cat = "meta" if cat == "metadata" else cat
        out[cat if cat in CATS else "general"].append(name)
    if not any(out.values()):
        raise ValueError("Auf der Seite wurden keine Tags gefunden.")
    m = re.search(r"Rating:\s*(\w+)", t)
    return out, (m.group(1).lower() if m else ""), "Gelbooru"


_COUNT = re.compile(r"\s+\d+(?:[.,]\d+)?\s*[kKmM]?$")


def _clean(t: str) -> str:
    """Eine Zeile aus der Booru-Seitenleiste: „? 1girl 8.8M“, „+ - long hair 6.5M“, „• solo (7.4M)“ → Tag."""
    t = t.strip()
    t = re.sub(r"^(?:[?+\-–•·*]\s*)+", "", t)          # Wiki-/Plus-/Minus-Zeichen vorn
    t = re.sub(r"\s*\(\s*\d+(?:[.,]\d+)?\s*[kKmM]?\s*\)$", "", t)  # „(7.4M)“
    if " " in t:
        t = _COUNT.sub("", t)                          # Beitragszahl hinten: 8.8M, 199k, 424
    return t.strip()


def _nice(t: str) -> str:
    return t.replace("_", " ") if len(t) > 3 else t  # kurze Smileys wie o_o behalten ihren Unterstrich


def load(source: str) -> dict:
    s = (source or "").strip()
    if not s:
        raise ValueError("Bitte einen Link, eine Danbooru-Nummer oder Tags einfügen.")
    url = None
    if re.fullmatch(r"#?\d{1,10}", s):
        url = f"https://danbooru.donmai.us/posts/{s.lstrip('#')}"
    elif re.match(r"https?://\S+$", s, re.I):
        url = s
    elif re.match(r"(www\.)?(danbooru|safebooru|aibooru|gelbooru)\.\S+/\S*$", s, re.I):
        url = "https://" + s
    if url:
        u = urlparse(url)
        host = (u.hostname or "").lower().removeprefix("www.")
        path = re.match(r"/posts/(\d+)", u.path)
        qid = (parse_qs(u.query).get("id") or [""])[0]
        if host in DANBOORU_LIKE and path:
            groups, rating, site = _danbooru(host, path.group(1))
        elif host == "safebooru.org" and qid.isdigit():
            groups, rating, site = _safebooru(qid)
        elif host == "gelbooru.com" and qid.isdigit():
            groups, rating, site = _gelbooru(qid)
        else:
            raise ValueError("Diesen Link kenne ich nicht. Unterstützt: Beiträge von Danbooru, AIBooru, Safebooru und Gelbooru.")
    else:
        # kopierte Liste: mit Kommas/Zeilen getrennt, sonst (Danbooru-Suchfeld) mit Leerzeichen
        names = [_clean(t) for t in (re.split(r"[,\n]", s) if re.search(r"[,\n]", s) else s.split())]
        groups, rating, site = _grouped([t for t in names if t][:500]), "", "Tag-Liste"
    _check([t for l in groups.values() for t in l], rating)
    return {"site": site, "rating": rating, "url": url,
            "groups": {c: list(dict.fromkeys(_nice(t) for t in groups[c])) for c in CATS}}
