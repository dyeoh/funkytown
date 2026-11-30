"""Capture loop statistics: how many new images the backend delivers, and how old they are.

Once a minute the capture loop logs a ``[Capture] stats`` line and refreshes
``snapshot`` (served read-only by the status server under ``capture``):

* ticks/s    capture loop iterations
* images/s   new images from the backend (a repeated image is not counted)
* samples/s  player positions published (a new image with the player found)
* age p50/p95  ms from the image's capture (WGC arrival time) to our processing
* torn       images with unwritten tiles (dropped) / pure-black blocks (kept), this window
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
        self._torn_base = None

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

    def maybe_report(self, backend, torn=None):
        """Log and snapshot the window if it is over; returns True when it reported.

        ``torn`` is the camera's running count of torn images ({kind: total});
        the report shows how many arrived during this window.
        """
        now = self._clock()
        if torn is not None and self._torn_base is None:
            self._torn_base = dict(torn)
        span = now - self._started
        if span < self._every:
            return False
        torn_now = self._torn_delta(torn)
        self.snapshot = {
            'backend': backend,
            'window_s': round(span, 1),
            'ticks_per_s': round(self._ticks / span, 1),
            'images_per_s': round(self._images / span, 1),
            'samples_per_s': round(self._samples / span, 1),
            'age_ms_p50': _pct(self._ages, 0.5),
            'age_ms_p95': _pct(self._ages, 0.95),
            'torn': torn_now,
        }
        s = self.snapshot
        self._log(f"[Capture] stats ({backend}): {s['ticks_per_s']} ticks/s, {s['images_per_s']} images/s, "
                  f"{s['samples_per_s']} samples/s, image age p50 {s['age_ms_p50']} / p95 {s['age_ms_p95']} ms"
                  f"{_torn_text(torn_now)}")
        self._reset(now)
        if torn is not None:
            self._torn_base = dict(torn)
        return True

    def _torn_delta(self, torn):
        if torn is None:
            return None
        base = self._torn_base or {}
        return {kind: total - base.get(kind, 0) for kind, total in torn.items()}


def _torn_text(torn):
    if not torn:
        return ''
    return f", torn: {torn.get('alpha', 0)} dropped / {torn.get('black', 0)} black-block kept"
