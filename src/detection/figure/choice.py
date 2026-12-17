"""Which figure tracker plays: 'filter' (tracker.py) or 'paths' (paths.py).

The setting ``lie_detector.figure_tracker`` decides; anything unknown means
'filter'. Should the path tracker raise in the middle of a round, the filter
goes on from its last point: a round has one try.
"""

from __future__ import annotations

from src.common.local_settings import local_settings
from src.detection.figure.paths import PathTracker
from src.detection.figure.tracker import FigureTracker

SETTING = 'lie_detector.figure_tracker'
FILTER, PATHS = 'filter', 'paths'
KINDS = (FILTER, PATHS)


def chosen_kind():
    """The configured tracker's name."""
    kind = local_settings.get(SETTING, FILTER)
    return kind if kind in KINDS else FILTER


def make_tracker(lock_xy, lock_mask, t0, kind=None):
    """The tracker of KIND (default: the configured one) for a fresh lock-on."""
    if (kind or chosen_kind()) == PATHS:
        return SafeTracker(lock_xy, lock_mask, t0)
    return FigureTracker(lock_xy, lock_mask, t0)


class SafeTracker:
    """The path tracker, and the filter from the moment the path tracker fails."""

    def __init__(self, lock_xy, lock_mask, t0):
        self._mask, self._state, self._state_at, self._fields = lock_mask, None, t0, 0
        self.error = None
        try:
            self.active = PathTracker(lock_xy, lock_mask, t0)
        except Exception as error:  # any failure: the round goes on
            self.active = FigureTracker(lock_xy, lock_mask, t0)
            self._note(error)

    def __getattr__(self, name):
        return getattr(self.__dict__['active'], name)

    @property
    def fields(self):
        """Distinct fields consumed, by both trackers together."""
        return self._fields + self.active.fields

    def update(self, play_bgr, t, earlier=()):
        """One frame -> the cursor point (play px)."""
        if self.error is not None:
            return self.active.update(play_bgr, t, earlier)
        try:
            point = self.active.update(play_bgr, t, earlier)
            if self.active.launched:
                self._state, self._state_at = self.active.aim_state(), self.active.t
            return point
        except Exception as error:  # any failure: the round goes on
            self._note(error)
            return self._hand_over(t).update(play_bgr, t, earlier)

    def counters(self):
        """The active tracker's, and why the path tracker gave up."""
        return {**self.active.counters(), 'fallback': self.error}

    def _hand_over(self, t):
        failed = self.active
        self._fields = failed.fields
        if self._state is None:                    # the target has not moved yet: the filter's own start
            lock = failed.start.lock_xy
            self.active = FigureTracker((lock[0] * 2, lock[1] * 2), self._mask, t)
        else:
            self.active = FigureTracker.taking_over(self._mask, self._state, t, t - self._state_at)
        return self.active

    def _note(self, error):
        self.error = f'{type(error).__name__}: {error}'
        print(f'[FigureSolver] path tracker failed ({self.error}): the filter goes on')
