"""Weltuhr. Normalerweise ist Weltzeit = echte Zeit. Der Knopf „Zeit vorspulen“ springt voraus: Solange der Nutzer dabei
ist, läuft die Welt von dort weiter. Geht er, bleibt sie stehen, bis die echte Uhr sie eingeholt hat.

Gerechnet wird immer in Sekunden seit 1970 (UTC). Nur Anzeige und „morgen früh“ gehen über die Zeitzone Berlin –
so gibt es bei der Zeitumstellung weder doppelte noch fehlende Stunden."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import db


class _Berlin(tzinfo):
    """Ersatz, falls die Zeitzonendaten fehlen (Windows hat keine, das Paket tzdata ist noch nicht nachinstalliert):
    Sommerzeit nach der EU-Regel. Ohne ihn würde das ganze Programm nicht starten."""

    @staticmethod
    def _summer(utc: datetime) -> bool:
        a, b = (d - timedelta(days=(d.weekday() + 1) % 7) for d in (datetime(utc.year, 3, 31, 1), datetime(utc.year, 10, 31, 1)))
        return a <= utc < b  # vom letzten Sonntag im März bis zum letzten im Oktober, je 1 Uhr UTC

    def utcoffset(self, dt):
        wall = dt.replace(tzinfo=None, fold=0)
        return timedelta(hours=1 + self._summer(wall - timedelta(hours=1 if dt.fold else 2)))

    def dst(self, dt):
        return self.utcoffset(dt) - timedelta(hours=1)

    def tzname(self, dt):
        return "CEST" if self.dst(dt) else "CET"

    def fromutc(self, dt):
        utc = dt.replace(tzinfo=None)
        summer = self._summer(utc)
        return (dt + timedelta(hours=1 + summer)).replace(fold=int(not summer and self._summer(utc - timedelta(hours=1))))


try:
    TZ = ZoneInfo("Europe/Berlin")
except ZoneInfoNotFoundError:
    TZ = _Berlin()
ACTIVE = 300          # so lange läuft die vorausgeeilte Welt nach der letzten Aktion des Nutzers weiter
MAX_LEAD = 24 * 3600  # weiter als einen Tag springt nur die Testwelt
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]
real = time.time  # im Test austauschbar


# ------------------------------------------------------------------ Uhr einer Welt
def _state(c) -> dict:
    return db.meta(c, "clock") or {"w": 0, "r": 0, "paused": None}


def _now(s: dict) -> int:
    if s.get("paused") is not None:
        return int(s["paused"])
    r = real()
    if s.get("own"):  # Testwelt: ganz eigene Uhr. Sie läuft nur, solange der Nutzer dabei ist
        return int(s["w"] + min(max(0, r - s["r"]), ACTIVE))
    if s.get("speed"):  # Testwelt mit eigener, schnellerer Uhr
        return int(s["w"] + max(0, r - s["r"]) * s["speed"])
    # max: Eine zurückgestellte Windows-Uhr dreht die Welt nicht zurück, sie steht nur, bis die Zeit stimmt
    return int(max(r, s["w"] + min(max(0, r - s["r"]), ACTIVE)))


def now(c) -> int:
    return _now(_state(c))


def touch(c) -> int:
    """Der Nutzer ist da (schreibt, liest): Weltzeit festhalten."""
    s = _state(c)
    if s.get("paused") is None:
        n = _now(s)
        if not s.get("speed") and not s.get("own") and n - real() > MAX_LEAD + 7200:  # die Windows-Uhr ging einmal weit vor
            n = int(real())
        s.update(w=n, r=real())
        db.set_meta(c, "clock", s)
    return _now(s)


def lead(c) -> int:
    """Wie viele Sekunden die Welt der echten Uhr voraus ist."""
    s = _state(c)
    return 0 if s.get("paused") is not None or s.get("speed") or s.get("own") else max(0, int(_now(s) - real()))


def jump(c, target: int) -> tuple[int, int]:
    s = _state(c)
    if s.get("paused") is not None:
        raise ValueError("Die Welt ist angehalten.")
    old = _now(s)
    if target <= old:
        raise ValueError("Die Zeit läuft nur vorwärts.")
    if not s.get("speed") and db.meta(c, "kind") != "test" and target - real() > MAX_LEAD:
        raise ValueError("Weiter als einen Tag kann die Welt nicht voraus sein.")
    s.update(w=int(target), r=real())
    db.set_meta(c, "clock", s)
    return old, int(target)


def options(c) -> list[dict]:
    """Knöpfe zum Vorspulen, mit Ziel und Beschriftung. Was zu weit wäre, fehlt."""
    s = _state(c)
    if s.get("paused") is not None:
        return []
    n = _now(s)
    d = local(n)
    evening = stamp(d.date(), 19)
    morning = stamp(d.date() + timedelta(days=0 if d.hour < 4 else 1), 8, 10)
    out = [("2h", "2 Stunden später", n + 7200), ("abend", "Heute Abend", evening), ("morgen", "Nächster Morgen", morning)]
    test = bool(s.get("speed")) or db.meta(c, "kind") == "test"
    return [{"id": i, "label": t, "target": int(x), "text": label(int(x))} for i, t, x in out
            if x - n >= 1800 and (test or x - real() <= MAX_LEAD)]


def pause(c):
    s = _state(c)
    if s.get("paused") is None:
        s["paused"] = _now(s)
        db.set_meta(c, "clock", s)


def resume(c):
    """Weiter ab jetzt. Die Pause selbst hat es in der Welt nie gegeben, nur das Datum ist ein anderes."""
    s = _state(c)
    if s.get("paused") is not None:
        s.update(w=int(s["paused"] if s.get("own") else max(s["paused"], real())), r=real(), paused=None)
        db.set_meta(c, "clock", s)


def paused(c) -> bool:
    return _state(c).get("paused") is not None


def set_speed(c, speed: float | None):
    s = _state(c)
    s.update(w=_now(s), r=real(), speed=speed)
    db.set_meta(c, "clock", s)


# ------------------------------------------------------------------ Berliner Zeit
def local(t: float) -> datetime:
    return datetime.fromtimestamp(t, TZ)


def stamp(d: date, hour: int = 0, minute: int = 0) -> int:
    """Berliner Datum und Uhrzeit → Sekunden. Eine Uhrzeit, die es wegen der Umstellung nicht gibt, rückt eine Stunde vor."""
    return int(datetime(d.year, d.month, d.day, hour, minute, tzinfo=TZ).timestamp())


def day(t: float) -> str:
    return local(t).date().isoformat()


def label(t: float) -> str:
    """„Donnerstag, 13:05“"""
    d = local(t)
    return f"{DAYS[d.weekday()]}, {d:%H:%M}"


def long_label(t: float) -> str:
    """„Donnerstag, 27. Dezember, 13:05“"""
    d = local(t)
    return f"{DAYS[d.weekday()]}, {d.day}. {MONTHS[d.month - 1]}, {d:%H:%M}"


def date_label(t: float) -> str:
    """„27. Dezember“"""
    d = local(t)
    return f"{d.day}. {MONTHS[d.month - 1]}"


def since(then: float, n: float) -> str:
    """„seit drei Wochen“, für die Beschreibung, wie lange sich zwei schon schreiben"""
    d = max(0, (n - then) / 86400)
    num = ["", "einem", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf"]
    if d < 2:
        return "erst seit gestern"
    if d < 12:
        return "seit ein paar Tagen" if d < 7 else "seit gut einer Woche"
    if d < 60:
        return f"seit {num[round(d / 7)]} Wochen"
    if d < 345:
        return f"seit {num[min(11, round(d / 30.4))]} Monaten"
    return "seit einem Jahr" if d < 550 else f"seit {num[min(11, round(d / 365))]} Jahren"


def gap(before: float | None, after: float) -> str | None:
    """Zeitmarke zwischen zwei Nachrichten für das Sprachmodell: kurze Pausen bekommen keine."""
    if before is None:
        return f"({long_label(after)})"
    if after < before:  # die Uhr ging einmal vor
        return f"({long_label(after)})" if before - after > 3600 else None
    a, b = local(before), local(after)
    days = (b.date() - a.date()).days
    if days == 0 or (days == 1 and b.hour < 4 and after - before < 4 * 3600):
        if after - before < 3000:
            return None
        return f"(später, {b:%H:%M})"
    if days == 1:
        return f"(nächster Tag, {label(after)})"
    if days < 7:
        return f"({days} Tage später, {label(after)})"
    return f"({'eine Woche' if days < 11 else f'{round(days / 7)} Wochen'} später, {long_label(after)})"


def ago(then: float, n: float) -> str:
    """„gestern“, „vor drei Tagen“ – so, wie man es sagt."""
    d = (local(n).date() - local(then).date()).days
    words = ["", "", "", "drei", "vier", "fünf", "sechs"]
    if d <= 0:
        return "heute"
    if d <= 2:
        return ["heute", "gestern", "vorgestern"][d]
    if d < 7:
        return f"vor {words[d]} Tagen"
    if d < 12:
        return "vor einer Woche"
    if d < 50:
        return f"vor {round(d / 7)} Wochen"
    return f"vor {round(d / 30)} Monaten" if d < 340 else f"vor {'einem Jahr' if d < 550 else str(round(d / 365)) + ' Jahren'}"


# ------------------------------------------------------------------ Feiertage in Nordrhein-Westfalen
@lru_cache(maxsize=32)
def holidays(year: int) -> dict[date, str]:
    a, b, c_ = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c_ // 4) - h - c_ % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, dd = divmod(h + k - 7 * m + 114, 31)
    easter = date(year, month, dd + 1)
    add = lambda n: easter + timedelta(days=n)  # noqa: E731
    return {date(year, 1, 1): "Neujahr", add(-2): "Karfreitag", add(1): "Ostermontag", date(year, 5, 1): "Tag der Arbeit",
            add(39): "Christi Himmelfahrt", add(50): "Pfingstmontag", add(60): "Fronleichnam", date(year, 10, 3): "Tag der Deutschen Einheit",
            date(year, 11, 1): "Allerheiligen", date(year, 12, 25): "1. Weihnachtstag", date(year, 12, 26): "2. Weihnachtstag"}


def holiday(t: float) -> str | None:
    d = local(t).date()
    return holidays(d.year).get(d)


def feast(t: float) -> str | None:
    """Feiertag oder Festtag, der kein Feiertag ist"""
    d = local(t).date()
    return {(12, 24): "Heiligabend", (12, 31): "Silvester"}.get((d.month, d.day)) or holiday(t)


def free_day(t: float) -> bool:
    return local(t).weekday() >= 5 or holiday(t) is not None
