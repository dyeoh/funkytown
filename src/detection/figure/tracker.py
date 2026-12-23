"""The filter tracker: an adapter over maple_solver.figure.tracker (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes nothing.
The pose filter is this folder's: this module's own name ``PoseFilter`` is read whenever a tracker is
made, so replacing it here is heard. Replacing ``pose_filter.PoseFilter`` once this module is imported
is not, as in legacy.
"""

from maple_solver.figure.tracker import (
    BASE_EMA, BASE_KEEP, LOGGED_CUES, PAIR_MIN_S, PAIR_TRIES, PROPOSE_APART, PROPOSE_MAX_SPEED, PROPOSE_SETTLE,
    PROPOSE_SHARE, RECOVER, RESTART_APART, RESTART_FRAMES, ROUND_PERIOD, VISIBLE,
)
from maple_solver.figure.tracker import FigureTracker as _FigureTracker
from maple_solver.figure.field import DUP_DIFF, SCALE, prepare
from maple_solver.figure.motion import MotionTracker
from maple_solver.figure.template import aim_point

from src.detection.figure.pose_filter import PoseFilter, _now

__all__ = ['BASE_EMA', 'BASE_KEEP', 'DUP_DIFF', 'LOGGED_CUES', 'PAIR_MIN_S', 'PAIR_TRIES', 'PROPOSE_APART',
           'PROPOSE_MAX_SPEED', 'PROPOSE_SETTLE', 'PROPOSE_SHARE', 'RECOVER', 'RESTART_APART', 'RESTART_FRAMES',
           'ROUND_PERIOD', 'SCALE', 'VISIBLE', 'FigureTracker', 'MotionTracker', 'PoseFilter', 'aim_point', 'prepare']


class FigureTracker(_FigureTracker):
    """Lock-on shape -> cursor point, frame by frame (the package's filter tracker, timed)."""

    def __init__(self, lock_xy, lock_mask, t0):
        super().__init__(lock_xy, lock_mask, t0, make_filter=PoseFilter, stopwatch=_now)
