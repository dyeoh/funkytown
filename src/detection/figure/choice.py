"""Which figure tracker plays, 'paths' or 'filter': an adapter over maple_solver.figure.choice (ADR-0009).

This module reads the setting (``lie_detector.paths_tracker``: the path tracker plays unless it is
false) and prints the line that says the path tracker failed and the filter goes on. The trackers
are this folder's, looked up whenever one is made.

The earlier setting ``lie_detector.figure_tracker`` is no longer read. Its default 'filter' was
among the defaults that are written into every config file, where it would have outlived a new
default.
"""

from maple_solver.figure.choice import FILTER, KINDS, PATHS, PATHS_DEFAULT, kind_for
from maple_solver.figure.choice import SafeTracker as _SafeTracker
from maple_solver.figure.choice import make_tracker as _make_tracker

from src.common.local_settings import local_settings
from src.detection.figure.paths import PathTracker
from src.detection.figure.tracker import FigureTracker

__all__ = ['FILTER', 'KINDS', 'PATHS', 'PATHS_DEFAULT', 'SETTING', 'FigureTracker', 'PathTracker', 'SafeTracker',
           'chosen_kind', 'make_tracker']

SETTING = 'lie_detector.paths_tracker'


def chosen_kind():
    """The name of the tracker that plays the rounds."""
    return kind_for(paths_tracker=local_settings.get(SETTING, PATHS_DEFAULT))


def make_tracker(lock_xy, lock_mask, t0, kind=None):
    """The tracker of KIND (default: the configured one) for a fresh lock-on."""
    return _make_tracker(lock_xy, lock_mask, t0, kind or chosen_kind(), safe=SafeTracker, alone=FigureTracker)


class SafeTracker(_SafeTracker):
    """The path tracker, and the filter from the moment the path tracker fails."""

    def __init__(self, lock_xy, lock_mask, t0):
        super().__init__(lock_xy, lock_mask, t0, first=PathTracker, fallback=FigureTracker, on_failure=_say_failed)


def _say_failed(error):
    print(f'[FigureSolver] path tracker failed ({error}): the filter goes on')
