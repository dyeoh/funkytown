"""Log lines a client could cause as often as it likes, held to one a minute of each kind."""

from __future__ import annotations

import threading

from maple_core.timing import Clock

INTERVAL_S = 60.0


class Throttle:
    """Counts what happens under a key, and says when it is time to log it.

    The keys come from the agent's own code (a route, a kind of refusal), never from a client.
    """

    def __init__(self, clock: Clock, interval_s: float = INTERVAL_S) -> None:
        self._clock = clock
        self._interval_s = interval_s
        self._lock = threading.Lock()
        self._logged_at: dict[str, float] = {}
        self._counts: dict[str, int] = {}

    def count(self, key: str) -> int:
        """Count one more; returns how many there were since the last line when one is due, else 0."""
        now = self._clock.now()
        with self._lock:
            waiting = self._counts.get(key, 0) + 1
            logged_at = self._logged_at.get(key)
            if logged_at is not None and now - logged_at < self._interval_s:
                self._counts[key] = waiting
                return 0
            self._logged_at[key] = now
            self._counts[key] = 0
            return waiting
