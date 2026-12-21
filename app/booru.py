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

# Sexualisierte Minderjährige werden nicht importiert und im Booru-Browser nicht angezeigt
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


def blocked(names: list[str], rating: str) -> bool:
    keys = {_key(n) for n in names}
    return bool(keys & _NEVER or (keys & _CHILD and (rating in ("questionable", "explicit") or any(_SEXUAL.search(k) for k in keys))))


def _check(names: list[str], rating: str):
    if blocked(names, rating):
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


# ------------------------------------------------------------------ Booru-Browser: auf den Seiten suchen
SITES = {
    "danbooru": "Danbooru", "gelbooru": "Gelbooru", "safebooru": "Safebooru",
    "konachan": "Konachan", "yandere": "Yande.re", "rule34": "Rule34",
}
IMG_HOSTS = ("donmai.us", "gelbooru.com", "safebooru.org", "konachan.com", "konachan.net", "yande.re", "rule34.xxx")
BROWSER_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0 Safari/537.36"}
_MOE_RATING = {"s": "general", "q": "questionable", "e": "explicit"}
PER_PAGE = 40


def _rating(r: str) -> str:
    r = (r or "").lower()
    return RATING.get(r) or _MOE_RATING.get(r) or ("general" if r == "safe" else r)


def _query(text: str) -> list[str]:
    """Suchtext → Booru-Tags. Mit Komma: „long hair, blue eyes“; ohne: wie auf der Seite „long_hair blue_eyes“."""
    t = (text or "").strip()
    parts = [p.strip() for p in t.split(",")] if "," in t else t.split()
    tags = [re.sub(r"\s+", "_", p) for p in parts if p]
    if any(_key(x) in _NEVER for x in tags):
        raise ValueError("Nach diesem Begriff wird nicht gesucht.")
    return tags


def _sget(url: str, ua=None, **params):
    try:
        r = requests.get(url, params=params or None, headers=ua or UA, timeout=20)
    except requests.RequestException as e:
        raise ValueError("Seite nicht erreichbar – Internetverbindung prüfen.") from e
    return r


def _post(pid, thumb, sample, tags, rating, url, groups=None, w=0, h=0) -> dict:
    return {"id": str(pid), "thumb": thumb, "sample": sample or thumb, "tags": tags, "rating": _rating(rating),
            "url": url, "groups": groups, "w": w or 0, "h": h or 0}


def _s_danbooru(tags, page, sfw, auth=None):
    host = "safebooru.donmai.us" if sfw else "danbooru.donmai.us"
    r = _sget(f"https://{host}/posts.json", tags=" ".join(tags), page=page, limit=PER_PAGE, **(auth or {}))
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else None
    if r.status_code != 200:
        msg = (data or {}).get("message") if isinstance(data, dict) else ""
        if msg and "more than" in msg and "tags" in msg:
            n = re.search(r"more than (\d+) tags", msg)
            raise ValueError(f"Danbooru erlaubt mit {'deinem Konto' if auth else 'ohne Konto'} höchstens {n.group(1) if n else 2} Tags pro Suche"
                             + ("." if auth else " – mehr geht nur mit einem Gold-Konto."))
        if r.status_code == 401:
            raise ValueError("Danbooru: Benutzername oder API-Key falsch (Einstellungen → LoRA-Browser → Booru-Zugänge).")
        raise ValueError(f"Danbooru: {msg or f'HTTP {r.status_code}'}")
    out = []
    for p in data or []:
        if not p.get("id") or not (p.get("preview_file_url") or p.get("media_asset")):
            continue
        var = {v.get("type"): v.get("url") for v in (p.get("media_asset") or {}).get("variants", [])}
        thumb = var.get("360x360") or p.get("preview_file_url")
        if not thumb:
            continue
        groups = {c: p.get(f"tag_string_{c}", "").split() for c in CATS}
        out.append(_post(p["id"], thumb, p.get("large_file_url") or var.get("sample") or var.get("720x720"),
                         p.get("tag_string", "").split(), p.get("rating"), f"https://{host}/posts/{p['id']}", groups,
                         p.get("image_width"), p.get("image_height")))
    return out, len(data or []) >= PER_PAGE


def _s_dapi(base, site_url, tags, page, sfw, extra=None, sfw_tag="rating:safe"):
    """Gelbooru-artige API (Safebooru, Rule34, Gelbooru mit Schlüssel)."""
    r = _sget(base, page="dapi", s="post", q="index", json="1", tags=" ".join(tags + ([sfw_tag] if sfw and "safebooru" not in base else [])),
              limit=PER_PAGE, pid=page - 1, **(extra or {}))
    if r.status_code == 401:
        raise ValueError("Die Seite hat den API-Schlüssel abgelehnt – bitte unter Einstellungen → LoRA-Browser → Booru-Zugänge prüfen.")
    if r.status_code != 200:
        raise ValueError(f"Die Seite hat die Anfrage abgelehnt (HTTP {r.status_code}).")
    try:
        data = r.json() if r.text.strip() else []
    except ValueError:
        t = r.text.strip().strip('"')
        raise ValueError(t[:200] or "Unerwartete Antwort der Seite.")
    if isinstance(data, dict):
        data = data.get("post") or []
    if isinstance(data, str):
        raise ValueError(data[:200])
    out = []
    for p in data:
        tg = html.unescape(p.get("tags", "")).split()
        out.append(_post(p.get("id"), p.get("preview_url"), p.get("sample_url") or p.get("file_url"), tg, p.get("rating"),
                         f"{site_url}/index.php?page=post&s=view&id={p.get('id')}", None, p.get("width"), p.get("height")))
    return out, len(data) >= PER_PAGE


def _s_moe(host, tags, page, sfw, auth=None):
    r = _sget(f"https://{host}/post.json", ua=BROWSER_UA, tags=" ".join(tags + (["rating:s"] if sfw else [])), page=page, limit=PER_PAGE,
              **(auth or {}))
    if r.status_code != 200:
        raise ValueError(f"Die Seite hat die Anfrage abgelehnt (HTTP {r.status_code}).")
    data = r.json()
    out = []
    for p in data:
        if not p.get("preview_url"):
            continue
        out.append(_post(p["id"], p["preview_url"], p.get("sample_url") or p.get("jpeg_url"), p.get("tags", "").split(), _MOE_RATING.get(p.get("rating"), ""),
                         f"https://{host}/post/show/{p['id']}", None, p.get("width"), p.get("height")))
    return out, len(data) >= PER_PAGE


def _s_gelbooru(tags, page, sfw):
    # Die Gelbooru-API braucht einen Schlüssel – die normale Suchseite enthält Vorschaubild, Tags und Einstufung
    r = _sget("https://gelbooru.com/index.php", ua=BROWSER_UA, page="post", s="list",
              tags=" ".join(tags + (["rating:general"] if sfw else [])), pid=(page - 1) * 42)
    if r.status_code != 200:
        raise ValueError(f"Gelbooru hat die Anfrage abgelehnt (HTTP {r.status_code}).")
    out = []
    for pid, src, title in re.findall(r'<a id="p(\d+)"[^>]*>\s*<img src="([^"]+)" title="([^"]*)"', r.text):
        title = html.unescape(title)
        m = re.search(r"rating:(\w+)", title)
        tg = [t for t in title.split() if not re.match(r"(score|rating):", t)]
        out.append(_post(pid, src, None, tg, m.group(1) if m else "", f"https://gelbooru.com/index.php?page=post&s=view&id={pid}"))
    return out, len(out) >= 42


# ---- Zugänge (API-Schlüssel / Anmeldung) – gespeichert in config.json unter "booru_auth": {site: {...}}
AUTH_SITES = ("danbooru", "gelbooru", "rule34", "konachan", "yandere")
MOE_HOST = {"konachan": "konachan.com", "yandere": "yande.re"}
# Moebooru-Seiten erwarten statt des Passworts dessen SHA1 mit seitenspezifischem Zusatz
_MOE_SALT = {"konachan": "So-I-Heard-You-Like-Mupkids-?--{}--", "yandere": "choujin-steiner--{}--"}


def auth_params(site: str, a: dict | None) -> dict:
    """Gespeicherter Zugang → Parameter für die Anfragen der Seite ({} = ohne Anmeldung)."""
    a = a or {}
    if not a.get("user"):
        return {}
    if site == "danbooru" and a.get("key"):
        return {"login": a["user"], "api_key": a["key"]}
    if site in ("gelbooru", "rule34") and a.get("key"):
        return {"user_id": a["user"], "api_key": a["key"]}
    if site in MOE_HOST and a.get("hash"):
        return {"login": a["user"], "password_hash": a["hash"]}
    return {}


def make_auth(site: str, user: str, key: str = "", password: str = "") -> dict:
    """Neuen Zugang prüfen und das zu Speichernde zurückgeben (Passwörter nur als Hash)."""
    user, key = (user or "").strip(), (key or "").strip()
    if site not in AUTH_SITES:
        raise ValueError("Diese Seite braucht keinen Zugang.")
    if not user:
        raise ValueError("Bitte Benutzername bzw. User-ID eintragen.")
    if site in MOE_HOST:
        if not password:
            raise ValueError("Bitte das Passwort eintragen.")
        import hashlib
        stored = {"user": user, "hash": hashlib.sha1(_MOE_SALT[site].format(password).encode("utf-8")).hexdigest()}
        r = _sget(f"https://{MOE_HOST[site]}/user.json", ua=BROWSER_UA, name=user)
        if r.status_code == 200 and isinstance(r.json(), list) and not r.json():
            raise ValueError(f"Den Benutzer „{user}“ gibt es auf {SITES[site]} nicht.")
        return stored
    if not key:
        raise ValueError("Bitte den API-Key eintragen.")
    if site in ("gelbooru", "rule34") and not user.isdigit():
        raise ValueError("Die User-ID ist eine Zahl – sie steht zusammen mit dem API-Key unter My Account → Options → API Access Credentials.")
    stored = {"user": user, "key": key}
    p = auth_params(site, stored)
    if site == "danbooru":
        r = _sget("https://danbooru.donmai.us/profile.json", **p)
        if r.status_code != 200:
            raise ValueError("Danbooru hat Benutzername oder API-Key abgelehnt.")
    else:
        base = "https://gelbooru.com/index.php" if site == "gelbooru" else "https://api.rule34.xxx/index.php"
        r = _sget(base, page="dapi", s="post", q="index", json="1", limit=1, **p)
        ok = r.status_code == 200
        if ok:
            try:
                ok = not isinstance(r.json(), str)
            except ValueError:
                ok = False
        if not ok:
            raise ValueError(f"{SITES[site]} hat User-ID oder API-Key abgelehnt.")
    return stored


def _fav_tag(site: str, user: str) -> list[str]:
    """Suchbegriff für die Favoriten des angemeldeten Kontos."""
    if site == "danbooru":
        return [f"ordfav:{user}"]  # neueste Favoriten zuerst
    if site in ("gelbooru", "rule34"):
        return [f"fav:{user}"]     # user = User-ID
    if site in MOE_HOST:
        return [f"vote:3:{user}", "order:vote"]  # Moebooru: Favorit = Bewertung 3
    raise ValueError(f"{SITES[site]} hat keine Favoriten-Funktion für Konten.")


FAV_SITES = ("danbooru", "konachan", "yandere")  # Favorisieren über die Schnittstelle der Seite
_FAV_WEB = ("gelbooru", "rule34")                  # nur auf der Seite selbst (keine Schnittstelle mit API-Key)


def _fav_auth(site: str, auth: dict | None) -> tuple[dict, str]:
    if not re.fullmatch(r"[a-z0-9]+", site or "") or site not in SITES:
        raise ValueError("Unbekannte Seite.")
    if site not in FAV_SITES:
        raise ValueError(f"{SITES[site]} erlaubt Favorisieren nur auf der Seite selbst.")
    a = (auth or {}).get(site) or {}
    ap = auth_params(site, a)
    if not ap:
        raise ValueError(f"Zum Favorisieren auf {SITES[site]} bitte erst unter „🔑 Zugänge“ anmelden.")
    return ap, a["user"]


def fav_state(site: str, pid: str, auth: dict | None) -> dict:
    """Ist der Beitrag in den Favoriten des angemeldeten Kontos? supported=False: nur auf der Seite möglich."""
    if site not in FAV_SITES:
        return {"supported": False, "web": site in _FAV_WEB}
    if not re.fullmatch(r"\d{1,12}", str(pid)):
        raise ValueError("Unbekannter Beitrag.")
    if not auth_params(site, (auth or {}).get(site)):
        return {"supported": True, "login": False, "on": False}
    ap, user = _fav_auth(site, auth)
    if site == "danbooru":
        r = _sget("https://danbooru.donmai.us/favorites.json", **ap, **{"search[user_name]": user, "search[post_id]": pid})
        data = r.json() if r.status_code == 200 else None
        if not isinstance(data, list):
            raise ValueError("Danbooru hat den Favoriten-Status nicht geliefert.")
        return {"supported": True, "login": True, "on": bool(data)}
    r = _sget(f"https://{MOE_HOST[site]}/post.json", ua=BROWSER_UA, tags=f"id:{pid} vote:3:{user}", limit=1, **ap)
    data = r.json() if r.status_code == 200 else None
    if not isinstance(data, list):
        raise ValueError(f"{SITES[site]} hat den Favoriten-Status nicht geliefert.")
    return {"supported": True, "login": True, "on": bool(data)}


def set_fav(site: str, pid: str, on: bool, auth: dict | None) -> dict:
    """Beitrag im Konto der Seite favorisieren bzw. entfernen."""
    if not re.fullmatch(r"\d{1,12}", str(pid)):
        raise ValueError("Unbekannter Beitrag.")
    ap, _ = _fav_auth(site, auth)
    try:
        if site == "danbooru":
            if on:
                r = requests.post("https://danbooru.donmai.us/favorites.json", params=ap, data={"post_id": pid},
                                  headers=UA, timeout=20)
                # 422: schon favorisiert – Ziel erreicht
                ok = r.status_code in (200, 201) or (r.status_code == 422 and "already" in r.text.lower())
            else:
                r = requests.delete(f"https://danbooru.donmai.us/favorites/{pid}.json", params=ap, headers=UA, timeout=20)
                ok = r.status_code in (200, 204, 404)  # 404: war kein Favorit
        else:
            # Moebooru: Favorit = Bewertung 3, entfernen = Bewertung 0
            r = requests.post(f"https://{MOE_HOST[site]}/post/vote.json", data={"id": pid, "score": 3 if on else 0, **ap},
                              headers=BROWSER_UA, timeout=20)
            try:
                ok = r.status_code == 200 and r.json().get("success") is not False
            except ValueError:
                ok = False
    except requests.RequestException as e:
        raise ValueError("Seite nicht erreichbar – Internetverbindung prüfen.") from e
    if not ok:
        if r.status_code in (401, 403):
            raise ValueError(f"{SITES[site]} hat die Anmeldung abgelehnt – Zugang unter „🔑 Zugänge“ prüfen.")
        raise ValueError(f"{SITES[site]} hat das Favorisieren abgelehnt (HTTP {r.status_code}).")
    return {"on": bool(on)}


def search(site: str, text: str, page: int = 1, sfw: bool = False, auth: dict | None = None, fav: bool = False) -> dict:
    if site not in SITES:
        raise ValueError("Unbekannte Seite.")
    tags, page = _query(text), max(1, min(int(page or 1), 500))
    ap = auth_params(site, (auth or {}).get(site))
    if fav:
        if site == "safebooru":
            raise ValueError("Safebooru hat keine Konten – Favoriten gibt es bei Danbooru, Gelbooru, Rule34, Konachan und Yande.re.")
        if not ap:
            raise ValueError(f"Für deine {SITES[site]}-Favoriten bitte erst unter „🔑 Zugänge“ anmelden.")
        tags = _fav_tag(site, (auth or {})[site]["user"]) + tags
    if site == "danbooru":
        posts, more = _s_danbooru(tags, page, sfw, ap)
    elif site == "gelbooru":
        if ap and not fav:  # mit Schlüssel über die offizielle API, sonst (und für Favoriten: fav:ID) die Suchseite
            posts, more = _s_dapi("https://gelbooru.com/index.php", "https://gelbooru.com", tags, page, sfw, ap, "rating:general")
        else:
            posts, more = _s_gelbooru(tags, page, sfw)
    elif site == "safebooru":
        posts, more = _s_dapi("https://safebooru.org/index.php", "https://safebooru.org", tags, page, sfw)
    elif site == "rule34":
        if not ap:
            raise ValueError("Rule34 verlangt einen kostenlosen API-Schlüssel – unter Einstellungen → LoRA-Browser → „Booru-Zugänge“ eintragen.")
        posts, more = _s_dapi("https://api.rule34.xxx/index.php", "https://rule34.xxx", tags, page, sfw, ap)
    else:
        posts, more = _s_moe(MOE_HOST[site], tags, page, sfw, ap)
    shown = [p for p in posts if not blocked(p["tags"], p["rating"])
             and not (sfw and p["rating"] not in ("general", "sensitive", ""))]
    return {"site": SITES[site], "posts": shown, "more": more, "hidden": len(posts) - len(shown),
            "user": (auth or {}).get(site, {}).get("user", "") if fav else ""}


_BAD_SUGGEST = re.compile(r"(^|[_\-])(loli(?!ta)|shota|toddlercon)")  # auch Zusammensetzungen wie „…-loli“, „loli…“
_DAN_CAT = {0: "general", 1: "artist", 3: "copyright", 4: "character", 5: "meta"}
_MOE_CAT = {0: "general", 1: "artist", 3: "copyright", 4: "character", 5: "meta", 6: "meta"}
_sug_cache: dict = {}


def suggest(site: str, q: str) -> list[dict]:
    """Tag-Vorschläge beim Tippen – von der jeweiligen Seite, wie in ihrem eigenen Suchfeld."""
    q = (q or "").strip().lower().replace(" ", "_")
    if site not in SITES or not q or len(q) > 60:
        return []
    key = (site, q)
    if key in _sug_cache:
        return _sug_cache[key]
    out = []
    try:
        if site == "danbooru":
            r = _sget("https://danbooru.donmai.us/autocomplete.json", **{"search[query]": q, "search[type]": "tag_query", "limit": 12})
            for t in r.json():
                out.append({"value": t.get("value", ""), "count": t.get("post_count") or 0, "cat": _DAN_CAT.get(t.get("category"), "general"),
                            "alias": t.get("antecedent") or ""})
        elif site == "gelbooru":
            r = _sget("https://gelbooru.com/index.php", ua=BROWSER_UA, page="autocomplete2", term=q, type="tag_query", limit=12)
            for t in r.json():
                c = t.get("category", "tag")
                out.append({"value": t.get("value", ""), "count": int(t.get("post_count") or 0),
                            "cat": {"tag": "general", "metadata": "meta"}.get(c, c)})
        elif site in ("rule34", "safebooru"):
            base = "https://api.rule34.xxx/autocomplete.php" if site == "rule34" else "https://safebooru.org/autocomplete.php"
            r = _sget(base, ua=BROWSER_UA, q=q)
            for t in r.json()[:12]:
                m = re.search(r"\((\d+)\)\s*$", t.get("label", ""))
                out.append({"value": t.get("value", ""), "count": int(m.group(1)) if m else 0, "cat": "general"})
        else:
            r = _sget(f"https://{MOE_HOST[site]}/tag.json", ua=BROWSER_UA, name=q + "*", order="count", limit=12)
            for t in r.json():
                out.append({"value": t.get("name", ""), "count": t.get("count") or 0, "cat": _MOE_CAT.get(t.get("type"), "general")})
    except (ValueError, requests.RequestException, AttributeError, TypeError):
        return []
    out = [t for t in out if t["value"] and not _BAD_SUGGEST.search(_key(t["value"]))]
    if len(_sug_cache) > 2000:
        _sug_cache.clear()
    _sug_cache[key] = out
    return out


def detail(site: str, pid: str, tags: list[str] | None = None, rating: str = "", sample: str = "") -> dict:
    """Tags eines Beitrags nach Kategorien (für den Import). Danbooru liefert sie selbst, sonst die lokale Tagliste."""
    if site not in SITES or not re.fullmatch(r"\d{1,12}", str(pid)):
        raise ValueError("Unbekannter Beitrag.")
    if site == "danbooru":
        groups, rating, _ = _danbooru("danbooru.donmai.us", pid)
    elif site == "gelbooru":
        groups, rating, _ = _gelbooru(pid)
        t = _sget("https://gelbooru.com/index.php", ua=BROWSER_UA, page="post", s="view", id=pid).text
        m = re.search(r'<img[^>]*id="image"[^>]*>', t)
        src = re.search(r'src="([^"]+)"', m.group(0)) if m else None
        sample = html.unescape(src.group(1)) if src else sample
    else:
        groups, rating = _grouped(list(tags or [])[:500]), _rating(rating)
    _check([t for l in groups.values() for t in l], rating)
    return {"site": SITES[site], "rating": rating, "sample": sample,
            "groups": {c: list(dict.fromkeys(_nice(t) for t in groups[c])) for c in CATS}}


def image(url: str) -> tuple[bytes, str]:
    """Vorschaubild über den Server laden (manche Seiten blocken eingebettete Bilder fremder Seiten)."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in IMG_HOSTS):
        raise ValueError("Nicht erlaubte Bildadresse.")
    site = next(h for h in IMG_HOSTS if host == h or host.endswith("." + h))
    try:
        # Danbooru lässt nur eine ehrliche Programm-Kennung durch, die anderen wollen Browser + Herkunftsseite
        hdr = dict(UA) if site == "donmai.us" else {**BROWSER_UA, "Referer": f"https://{site}/"}
        r = requests.get(url, headers=hdr, timeout=25, stream=True)
    except requests.RequestException as e:
        raise ValueError("Bild nicht erreichbar.") from e
    if r.status_code != 200:
        raise ValueError(f"Bild nicht verfügbar (HTTP {r.status_code}).")
    data = b""
    for chunk in r.iter_content(65536):
        data += chunk
        if len(data) > 25 * 1024 * 1024:
            raise ValueError("Bild zu groß.")
    return data, r.headers.get("content-type", "image/jpeg").split(";")[0]
