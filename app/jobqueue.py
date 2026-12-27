"""Auftrags-Warteschlange der Engine mit drei Stufen.

0  Antwort im Chat, auf die jemand wartet (und das Bild dazu)
1  alles andere: Bilder, Videos, Training, Entladen – untereinander streng in der Reihenfolge des Eingangs
2  Hintergrund des Chats (Figuren melden sich von selbst, Zusammenfassungen)

Stufe 2 beginnt erst, wenn seit dem letzten Auftrag der Stufe 1 ein paar Sekunden Ruhe war: Endlos-Modus und
Comic-Seiten reichen ihre Bilder einzeln nach, dazwischen würde sonst jedes Mal das Modell gewechselt."""
from __future__ import annotations

import threading
import time
from collections import deque

QUIET = 5.0
HIGH, NORMAL, LOW = 0, 1, 2


class JobQueue:
    def __init__(self, quiet: float = QUIET):
        self._cond = threading.Condition()
        self._items = (deque(), deque(), deque())
        self._quiet = quiet
        self._last = float("-inf")  # Ende des letzten Auftrags der Stufe 1

    def put(self, item, prio: int = NORMAL, front: bool = False):
        with self._cond:
            (self._items[prio].appendleft if front else self._items[prio].append)(item)
            self._cond.notify_all()

    def get(self):
        """Nächster Auftrag, der jetzt beginnen darf: (Auftrag, Stufe). Wartet, bis es einen gibt."""
        with self._cond:
            while True:
                for prio in (HIGH, NORMAL):
                    if self._items[prio]:
                        return self._items[prio].popleft(), prio
                wait = None
                if self._items[LOW]:
                    wait = self._last + self._quiet - time.monotonic()
                    if wait <= 0:
                        return self._items[LOW].popleft(), LOW
                self._cond.wait(wait)

    def done(self, prio: int):
        """Ein Auftrag dieser Stufe ist zu Ende."""
        if prio == NORMAL:
            with self._cond:
                self._last = time.monotonic()
                self._cond.notify_all()

    def remove(self, item) -> bool:
        with self._cond:
            for q in self._items:
                try:
                    q.remove(item)
                    return True
                except ValueError:
                    continue
        return False

    def qsize(self, prio: int | None = None) -> int:
        with self._cond:
            return len(self._items[prio]) if prio is not None else sum(map(len, self._items))
