"""The particle filter of poses: an adapter over maple_solver.figure.pose_filter (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes
nothing, except ``SEED``, which is read whenever a ``PoseFilter`` is made (the research repository
replays rounds with several seeds). The updates are timed here: the package has no clock of its own.
"""

import time

from maple_solver.figure.cues import FILL_CUES, LETTER_FLAT, LETTER_WHITE, RIM_CUES
from maple_solver.figure.pose_filter import (
    ANG_JITTER, CRUISE, FADED_GAIN, FIELD_S, HOLD_GAIN, HOLD_SHIFT, HOLD_SPAN, INIT_ANG, INIT_POS, INIT_SPIN,
    INIT_V, LATCH_EMA, LATCH_FRAMES, LATCH_RIM, LAUNCH_MOVE, LAUNCH_OVERLAP, LAUNCH_TIMEOUT_S, LEAD_S,
    LITE_FRAMES, LITE_FULL, LITE_NONE, MOTION_REF_S, N_PARTICLES, OUTLIER_DAMP, OUTLIER_EMA, OUTLIER_X,
    PROPOSE_POS, PROPOSE_V, RESAMPLE_BELOW, RIM_INSIDE, RING_CUES, STALL_PENALTY, STALL_SPEED, TURN, TURN_SHARE,
    VEL_DAMP, VISIBLE_BELOW, WALL, WALL_NUDGE, WALL_V, WHITE_REL,
)
from maple_solver.figure.pose_filter import SEED as _SEED
from maple_solver.figure.pose_filter import W_FADED as _W_FADED
from maple_solver.figure.pose_filter import W_FADED_THIN as _W_FADED_THIN
from maple_solver.figure.pose_filter import W_WHITE as _W_WHITE
from maple_solver.figure.pose_filter import W_WHITE_THIN as _W_WHITE_THIN
from maple_solver.figure.pose_filter import PoseFilter as _PoseFilter
from maple_solver.figure.background import FieldMotion
from maple_solver.figure.cues import DiscSampler, Maps, Sampler, cues, difference
from maple_solver.figure.cursor import CursorFilter, cursor_disc
from maple_solver.figure.field import HALF_H, HALF_W, SCALE, field_shift
from maple_solver.figure.step_clock import StepClock
from maple_solver.figure.template import Template, edge_map, symmetry_period

from src.detection.figure import background  # noqa: F401 (makes the node grid at import, not at the lock-on)

__all__ = ['ANG_JITTER', 'CRUISE', 'FADED_GAIN', 'FIELD_S', 'FILL_CUES', 'HALF_H', 'HALF_W', 'HOLD_GAIN',
           'HOLD_SHIFT', 'HOLD_SPAN', 'INIT_ANG', 'INIT_POS', 'INIT_SPIN', 'INIT_V', 'LATCH_EMA', 'LATCH_FRAMES',
           'LATCH_RIM', 'LAUNCH_MOVE', 'LAUNCH_OVERLAP', 'LAUNCH_TIMEOUT_S', 'LEAD_S', 'LETTER_FLAT', 'LETTER_WHITE',
           'LITE_FRAMES', 'LITE_FULL', 'LITE_NONE', 'MOTION_REF_S', 'N_PARTICLES', 'OUTLIER_DAMP', 'OUTLIER_EMA',
           'OUTLIER_X', 'PROPOSE_POS', 'PROPOSE_V', 'RESAMPLE_BELOW', 'RIM_CUES', 'RIM_INSIDE', 'RING_CUES', 'SCALE',
           'SEED', 'STALL_PENALTY', 'STALL_SPEED', 'TURN', 'TURN_SHARE', 'VEL_DAMP', 'VISIBLE_BELOW', 'WALL',
           'WALL_NUDGE', 'WALL_V', 'WHITE_REL', 'W_FADED', 'W_FADED_THIN', 'W_WHITE', 'W_WHITE_THIN', 'CursorFilter',
           'DiscSampler', 'FieldMotion', 'Maps', 'PoseFilter', 'Sampler', 'StepClock', 'Template', 'cues',
           'cursor_disc', 'difference', 'edge_map', 'field_shift', 'symmetry_period']

SEED = _SEED
W_WHITE, W_WHITE_THIN = dict(_W_WHITE), dict(_W_WHITE_THIN)
W_FADED, W_FADED_THIN = dict(_W_FADED), dict(_W_FADED_THIN)


def _now():
    """(wall s, this thread's CPU s): what every tracker's updates are timed with."""
    return time.perf_counter(), time.thread_time()


class PoseFilter(_PoseFilter):
    """Lock-on shape -> cursor point, field by field (the package's filter with this module's seed)."""

    def __init__(self, lock_xy, lock_mask, t0):
        super().__init__(lock_xy, lock_mask, t0, seed=SEED, stopwatch=_now)
