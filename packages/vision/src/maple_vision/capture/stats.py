"""Capture statistics per reporting window: rate, image age, drops.

``CaptureStats`` counts; every ``report_every_s`` it closes the window into a
``CaptureSnapshot``. Nothing is logged per image (docs/standards/logging.md).
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import SYSTEM_CLOCK, Clock

REPORT_EVERY_S = 60.0
SAMPLE_LIMIT = 4000  # values kept per window (bounded memory at 60 images a second)
MS_PER_S = 1000.0
P50 = 0.5
P95 = 0.95


@dataclass(frozen=True, slots=True)
class CaptureSnapshot:
    """One finished reporting window."""

    backend: str
    window_s: float
    images_per_s: float  # frames published
    age_ms_p50: float  # capture -> published
    age_ms_p95: float
    hop_ms_p95: float  # handed over by the backend -> published
    unwritten: int  # images dropped as unwritten
    overrun: int  # images replaced before the worker took them


def percentile(values: list[float], share: float) -> float:
    """The value at ``share`` (0..1) of the sorted ``values``; 0.0 when there are none."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


class CaptureStats:
    """Counts for the window in progress; ``snapshot`` is the last finished one."""

    def __init__(self, report_every_s: float = REPORT_EVERY_S, clock: Clock = SYSTEM_CLOCK) -> None:
        self._every = report_every_s
        self._clock = clock
        self.snapshot: CaptureSnapshot | None = None
        self._started = clock.now()
        self._images = 0
        self._ages: list[float] = []
        self._hops: list[float] = []
        self._unwritten = 0
        self._overrun = 0

    def published(self, captured_at: float, handed_at: float) -> None:
        """A frame was published: it was captured at ``captured_at`` and handed over at ``handed_at``."""
        now = self._clock.now()
        self._images += 1
        if len(self._ages) < SAMPLE_LIMIT:
            self._ages.append((now - captured_at) * MS_PER_S)
            self._hops.append((now - handed_at) * MS_PER_S)

    def dropped(self, *, unwritten: int = 0, overrun: int = 0) -> None:
        """Images that never became frames."""
        self._unwritten += unwritten
        self._overrun += overrun

    def close_window(self, backend: str) -> CaptureSnapshot | None:
        """The finished window as a snapshot if ``report_every_s`` has passed, else None."""
        now = self._clock.now()
        span = now - self._started
        if span < self._every:
            return None
        self.snapshot = CaptureSnapshot(
            backend=backend,
            window_s=round(span, 1),
            images_per_s=round(self._images / span, 1),
            age_ms_p50=round(percentile(self._ages, P50), 1),
            age_ms_p95=round(percentile(self._ages, P95), 1),
            hop_ms_p95=round(percentile(self._hops, P95), 2),
            unwritten=self._unwritten,
            overrun=self._overrun,
        )
        self._started = now
        self._images = 0
        self._ages = []
        self._hops = []
        self._unwritten = 0
        self._overrun = 0
        return self.snapshot
