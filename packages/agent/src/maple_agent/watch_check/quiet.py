"""The baseline: one whole minute of undisturbed farming, before the agent begins."""

from __future__ import annotations

from collections.abc import Callable

from maple_core.timing import Clock

from .guard import Windows
from .legacy import LegacyStatus

WANTED = 2  # healthy minutes seen to end: the first may have begun before the check did, the second did not


class QuietMinute:
    """Fed with each look at the legacy bot, it gives the rate of the first whole healthy minute of farming."""

    def __init__(self, healthy_rate: float, clock: Clock, say: Callable[[str], None]) -> None:
        self._healthy_rate = healthy_rate
        self._clock = clock
        self._say = say
        self._state = ""
        self._begin()

    def _begin(self) -> None:
        self._windows = Windows(self._clock)
        self._healthy = 0  # minutes in a row

    def look(self, status: LegacyStatus | None) -> float | None:
        """The rate, once there is one; None until then. ``status`` is None when the page did not answer."""
        self._tell("not answering" if status is None else status.state)
        if status is None or not status.farming:
            self._begin()
            return None
        rate = self._windows.new_rate(status.capture)
        if rate is None:
            return None
        self._say(f"it captured {rate:.1f} images a second in its last minute")
        self._healthy = self._healthy + 1 if rate >= self._healthy_rate else 0
        return rate if self._healthy >= WANTED else None

    def _tell(self, state: str) -> None:
        if state != self._state:
            self._say(f"the legacy bot is {state}")
        self._state = state
