# ruff: noqa: E501 (verbatim legacy lines)
"""Frozen copy of the legacy capture's pure rules, for parity tests only.

Copied verbatim from ``legacy-baseline`` (main @ c59e09e6): ``src/modules/capture.py``
(the torn-image rules) and ``src/modules/capture_stats.py``. The legacy copies were
deleted when the legacy bot adopted ``maple_vision`` (ADR-0009); this file keeps what
they did, so ``test_capture_parity.py`` can go on comparing the new code with it.
Do not edit it and do not import it outside ``tests/parity``.
"""

import time

import numpy as np

TORN_STRIDE = 4          # alpha check: every 4th pixel in x and y
TILE_W, TILE_H = 16, 8   # GPU tile, aligned to the window image's top-left
TILE_CONTENT_MIN = 16    # brightest channel in a tile that counts as content
FADE_SHARE = 0.5         # more than this share of content tiles black at once: a fade, keep it
TORN_MAX_STREAK = 10     # this many dropped in a row: let one through (never starve the bot)
DROP_BLACK_TILES = False


def has_unwritten_pixels(client):
    """True if some, not all, pixels of the BGRA image have zero alpha."""
    grid = client[::TORN_STRIDE, ::TORN_STRIDE]
    if grid.size == 0:
        return False
    unwritten = (grid[..., 3] == 0).mean()
    return 0 < unwritten < 1


def tile_centres(client, x, y):
    """Brightest channel at the centre pixel of each whole TILE_W x TILE_H tile (rows x cols).

    The tiles sit on the window image's grid; the client starts at (x, y) in it.
    A torn tile is black all over, so its centre is too: only those are checked in full.
    """
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    rows = (client.shape[0] - oy) // TILE_H
    cols = (client.shape[1] - ox) // TILE_W
    centres = client[oy + TILE_H // 2:oy + rows * TILE_H:TILE_H, ox + TILE_W // 2:ox + cols * TILE_W:TILE_W, :3]
    return centres.max(axis=2)


def torn_tiles(client, x, y, centres, previous):
    """Number of tiles exactly black now that had content in ``previous`` (0 for a fade or no history)."""
    if previous is None or previous.shape != centres.shape:
        return 0
    had_content = previous > TILE_CONTENT_MIN
    candidates = np.argwhere((centres == 0) & had_content)
    if len(candidates) > FADE_SHARE * max(1, int(had_content.sum())):
        return 0
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    went_black = 0
    for row, col in candidates:
        top, left = oy + row * TILE_H, ox + col * TILE_W
        if not client[top:top + TILE_H, left:left + TILE_W, :3].any():
            went_black += 1
    return went_black


class LegacyCamera:
    """The drop decision of ``_WGCWindowCamera`` without the capture session around it."""

    def __init__(self):
        self.torn = {'alpha': 0, 'tiles': 0}
        self._torn_streak = 0
        self._tiles = None
        self._last_client = None

    def _sample_torn(self, client, category='torn'):
        """Legacy saved a debug picture here; the decision does not depend on it."""

    def _skip_torn(self, client, x, y):
        """True if the image is torn and should be dropped (counted in ``torn``)."""
        tiles = tile_centres(client, x, y)
        kind = None
        if has_unwritten_pixels(client):
            kind = 'alpha'
            self._sample_torn(client, 'torn_alpha')
        elif torn_tiles(client, x, y, tiles, self._tiles):
            kind = 'tiles'
        if kind == 'tiles' and not DROP_BLACK_TILES:
            self.torn['tiles'] += 1
            self._sample_torn(client)
            kind = None
        if kind is not None and self._torn_streak < TORN_MAX_STREAK:
            self.torn[kind] += 1
            self._torn_streak += 1
            return True
        self._torn_streak = 0
        self._tiles = tiles
        self._last_client = client
        return False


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
    return f", torn: {torn.get('alpha', 0)} zero-alpha dropped / {torn.get('tiles', 0)} black-tile seen"
