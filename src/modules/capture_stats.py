"""Capture loop statistics: how many new images the backend delivers, and how old they are.

Once a minute the capture loop logs a ``[Capture] stats`` line and refreshes
``snapshot`` (served read-only by the status server under ``capture``):

* ticks/s    capture loop iterations
* images/s   new images from the backend (a repeated image is not counted)
* samples/s  player positions published (a new image with the player found)
* age p50/p95  ms from the image's capture (WGC arrival time) to our processing
"""

import time

REPORT_EVERY_S = 60.0
AGE_LIMIT = 4000  # ages kept per window (bounded memory at 60 Hz)


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)


class CaptureStats:
    """Counts per reporting window; ``snapshot`` holds the last finished window."""

    def __init__(self, report_every_s=REPORT_EVERY_S, clock=time.perf_counter, log=print):
        self._every = report_every_s
        self._clock = clock
        self._log = log
        self.snapshot = {}
        self._reset(self._clock())

    def _reset(self, now):
        self._started = now
        self._ticks = 0
        self._images = 0
        self._samples = 0
        self._ages = []

    def tick(self):
        """One capture loop iteration."""
        self._ticks += 1

    def image(self, captured_at):
        """A new image from the backend, captured at ``captured_at`` (perf_counter clock)."""
        self._images += 1
        if len(self._ages) < AGE_LIMIT:
            self._ages.append((self._clock() - captured_at) * 1000)

    def sample(self):
        """A player position was published."""
        self._samples += 1

    def maybe_report(self, backend):
        """Log and snapshot the window if it is over; returns True when it reported."""
        now = self._clock()
        span = now - self._started
        if span < self._every:
            return False
        self.snapshot = {
            'backend': backend,
            'window_s': round(span, 1),
            'ticks_per_s': round(self._ticks / span, 1),
            'images_per_s': round(self._images / span, 1),
            'samples_per_s': round(self._samples / span, 1),
            'age_ms_p50': _pct(self._ages, 0.5),
            'age_ms_p95': _pct(self._ages, 0.95),
        }
        s = self.snapshot
        self._log(f"[Capture] stats ({backend}): {s['ticks_per_s']} ticks/s, {s['images_per_s']} images/s, "
                  f"{s['samples_per_s']} samples/s, image age p50 {s['age_ms_p50']} / p95 {s['age_ms_p95']} ms")
        self._reset(now)
        return True
