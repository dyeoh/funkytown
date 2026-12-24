"""How long the bot loop's turns take, for the metrics."""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import Clock
from maple_vision.capture.stats import P50, P95, percentile

WINDOW_S = 10.0
SAMPLES = 2000  # of one window, for the two percentiles; at a turn every 10 ms it has 1000
MS_PER_S = 1000.0


@dataclass(frozen=True, slots=True)
class TurnFigures:
    """One finished window. The wait between two turns is not in it."""

    turns_per_s: float = 0.0
    p50_ms: float = 0.0  # both of the window's first ``SAMPLES`` turns
    p95_ms: float = 0.0
    longest_ms: float = 0.0  # of all its turns


class TurnTimes:
    """Written by the bot thread. ``figures`` is replaced whole, so any thread may read it without a lock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._begin(clock.now())
        self.figures = TurnFigures()

    def _begin(self, now: float) -> None:
        self._started = now
        self._times: list[float] = []
        self._turns = 0
        self._longest = 0.0

    def add(self, seconds: float) -> None:
        """A turn has ended, well or not."""
        took_ms = seconds * MS_PER_S
        self._turns += 1
        self._longest = max(self._longest, took_ms)
        if len(self._times) < SAMPLES:
            self._times.append(took_ms)
        now = self._clock.now()
        span = now - self._started
        if span < WINDOW_S:
            return
        self.figures = TurnFigures(
            turns_per_s=round(self._turns / span, 1),
            p50_ms=round(percentile(self._times, P50), 3),
            p95_ms=round(percentile(self._times, P95), 3),
            longest_ms=round(self._longest, 3),
        )
        self._begin(now)
