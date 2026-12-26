"""The baseline: undisturbed farming, before the agent begins."""

from __future__ import annotations

from collections.abc import Callable

from maple_core.timing import Clock

from .guard import Windows, said_state
from .legacy import LegacyStatus

WANTED = 2  # healthy minutes seen to end, one after the other, whose figures differ


class QuietMinutes:
    """Fed with each look at the legacy bot, it gives its usual rate once two healthy minutes of farming have ended.

    The first of them may have begun before the check did; the second did not. The baseline is the
    lower of the two (the lower-middle of more): the guard's floors come from it.
    """

    def __init__(self, healthy_rate: float, clock: Clock, say: Callable[[str], None]) -> None:
        self._healthy_rate = healthy_rate
        self._clock = clock
        self._say = say
        self._state = ""
        self._begin()

    def _begin(self) -> None:
        self._windows = Windows(self._clock)
        self._healthy: list[float] = []

    def look(self, status: LegacyStatus | None) -> float | None:
        """The rate, once there is one. ``status`` is None when the page did not answer, which costs that look only."""
        self._tell("not answering" if status is None else said_state(status))
        if status is None:
            return None
        if not status.farming:
            self._begin()
            return None
        rate = self._windows.new_rate(status.capture)
        if rate is None:
            return None
        self._say(f"it captured {rate:.1f} images a second in its last minute")
        self._healthy = [*self._healthy, rate] if rate >= self._healthy_rate else []
        if len(self._healthy) < WANTED:
            return None
        return sorted(self._healthy)[(len(self._healthy) - 1) // 2]

    def _tell(self, state: str) -> None:
        if state != self._state:
            self._say(f"the legacy bot is {state}")
        self._state = state
