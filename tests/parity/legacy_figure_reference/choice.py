"""Which figure tracker plays: 'paths' (paths.py) or 'filter' (tracker.py).

The path tracker plays unless the setting ``lie_detector.paths_tracker`` is
false (the owner's word, 2026-12-18). Three live rounds of that day, all
played by the filter: one failed, and replayed with live timing the filter
lost the figure in every run of it and of a second round that had passed,
while the path tracker stayed on; the owner watched both replays. Should the
path tracker raise in the middle of a round, the filter goes on from its last
point: a round has one try.

The earlier setting ``lie_detector.figure_tracker`` is no longer read. Its
default 'filter' was among the defaults that are written into every config
file, where it would have outlived a new default.
"""

from __future__ import annotations

from src.common.local_settings import local_settings
from .paths import PathTracker  # reference: was `from src.detection.figure.paths`
from .tracker import FigureTracker  # reference: was `from src.detection.figure.tracker`

SETTING = 'lie_detector.paths_tracker'
PATHS_DEFAULT = True
FILTER, PATHS = 'filter', 'paths'
KINDS = (FILTER, PATHS)


def chosen_kind():
    """The name of the tracker that plays the rounds."""
    if local_settings.get(SETTING, PATHS_DEFAULT):
        return PATHS
    return FILTER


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
