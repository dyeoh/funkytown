"""The path tracker: an adapter over maple_solver.figure.paths (ADR-0009).

It keeps the names legacy callers use, some private ones among them (the tests and the research
repository's scripts replace or call ``_expected``, ``_follow``, ``_spread``, ``_wait`` and
``_check_angle`` of the tracker, and use ``_same``). The constants are the package's: changing one
here changes nothing, except ``MIN_UPDATE_S``, read whenever a tracker is made, and
``ANGLE_CHECK``, read at every field.
"""

from maple_solver.figure.field import SCALE, prepare
from maple_solver.figure.field import is_repeat as _same
from maple_solver.figure.paths import (
    ANGLES, APART, APART_ANGLE, BEHIND, BEHIND_LOST, CELL, CELL_ANGLE, EVIDENCE, FINE, FLIP_APART, FLIP_CONFIRM,
    FLIP_GAIN, FLIP_SHIFTS, FLIP_STEP, GRAYS_KEPT, JUMP_COST, JUMP_FAR, KEY_HALF, KEY_SPAN, LOST, LOST_FINE,
    MARGIN, MAX_SPEED, PAIR_MIN_S, PAIR_S, PAIR_TRIES, PATHS, PER_POSE, PER_SPOT, REACH, REACH_CELLS,
    REACH_GROWTH, SAME_VELOCITY, SCAN_ANGLE, SCAN_CELL, SCAN_KEEP, SIDES, SNAP, SPIN_CAP, SPIN_COST, SPIN_FREE,
    SPOT, STEP_S, SYMMETRY_IOU, TURN_CAP, TURN_COST, TURN_FREE, VELOCITY_GAIN, WALL,
)
from maple_solver.figure.paths import MIN_UPDATE_S as _MIN_UPDATE_S
from maple_solver.figure.paths import PathTracker as _PathTracker
from maple_solver.figure.tracker import ROUND_PERIOD
from maple_solver.figure.field import DUP_DIFF, HALF_H, HALF_W
from maple_solver.figure.own_motion import OwnMotion
from maple_solver.figure.template import aim_point, symmetry_period

from src.detection.figure.pose_filter import PoseFilter, _now

__all__ = ['ANGLES', 'ANGLE_CHECK', 'APART', 'APART_ANGLE', 'BEHIND', 'BEHIND_LOST', 'CELL', 'CELL_ANGLE', 'DUP_DIFF',
           'EVIDENCE', 'FINE', 'FLIP_APART', 'FLIP_CONFIRM', 'FLIP_GAIN', 'FLIP_SHIFTS', 'FLIP_STEP', 'GRAYS_KEPT',
           'HALF_H', 'HALF_W', 'JUMP_COST', 'JUMP_FAR', 'KEY_HALF', 'KEY_SPAN', 'LOST', 'LOST_FINE', 'MARGIN',
           'MAX_SPEED', 'MIN_UPDATE_S', 'PAIR_MIN_S', 'PAIR_S', 'PAIR_TRIES', 'PATHS', 'PER_POSE', 'PER_SPOT',
           'REACH', 'REACH_CELLS', 'REACH_GROWTH', 'ROUND_PERIOD', 'SAME_VELOCITY', 'SCALE', 'SCAN_ANGLE',
           'SCAN_CELL', 'SCAN_KEEP', 'SIDES', 'SNAP', 'SPIN_CAP', 'SPIN_COST', 'SPIN_FREE', 'SPOT', 'STEP_S',
           'SYMMETRY_IOU', 'TURN_CAP', 'TURN_COST', 'TURN_FREE', 'VELOCITY_GAIN', 'WALL', 'OwnMotion', 'PathTracker',
           'PoseFilter', '_same', 'aim_point', 'prepare', 'symmetry_period']

MIN_UPDATE_S = _MIN_UPDATE_S
ANGLE_CHECK = 1                      # 1: look at every other angle where the cheapest path is, each field (0: never)


class PathTracker(_PathTracker):
    """Lock-on shape -> cursor point, frame by frame (the package's path tracker, timed)."""

    def __init__(self, lock_xy, lock_mask, t0):
        super().__init__(lock_xy, lock_mask, t0, min_update_s=MIN_UPDATE_S, make_filter=PoseFilter, stopwatch=_now)

    def _check_angle(self):
        if ANGLE_CHECK:
            super()._check_angle()
