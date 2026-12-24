"""How long the bot loop's turns take, for the metrics."""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import Clock
from maple_vision.capture.stats import P50, P95, percentile

WINDOW_S = 10.0
SAMPLES = 2000  # a window's turns at 10 ms each, twice over
MS_PER_S = 1000.0


@dataclass(frozen=True, slots=True)
class TurnFigures:
    """One finished window. The wait between two turns is not in it."""

    turns_per_s: float = 0.0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    longest_ms: float = 0.0


class TurnTimes:
    """Written by the bot thread. ``figures`` is replaced whole, so any thread may read it without a lock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._started = clock.now()
        self._times: list[float] = []
        self._turns = 0
        self.figures = TurnFigures()

    def add(self, seconds: float) -> None:
        """A turn has ended."""
        self._turns += 1
        if len(self._times) < SAMPLES:
            self._times.append(seconds * MS_PER_S)
        now = self._clock.now()
        span = now - self._started
        if span < WINDOW_S:
            return
        self.figures = TurnFigures(
            turns_per_s=round(self._turns / span, 1),
            p50_ms=round(percentile(self._times, P50), 3),
            p95_ms=round(percentile(self._times, P95), 3),
            longest_ms=round(max(self._times), 3),
        )
        self._started, self._times, self._turns = now, [], 0
