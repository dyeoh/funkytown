"""The motion tracker and the step clock: an adapter over maple_solver.figure (ADR-0009).

They are in the package's ``motion`` and ``step_clock``; the grey field in ``field``, the second
background layer in ``background``, the target's look in ``appearance``. It keeps the names legacy
callers use. The constants are the package's: changing one here changes nothing.
"""

from maple_solver.figure.appearance import TMPL_MIN, TMPL_PAD, TMPL_RATE
from maple_solver.figure.background import (
    BORDER_PX, CROSSHAIR_GROW, DISOCC_MARGIN, FIT_BORDER_PX, FIT_EXCLUDE, FIT_STEP, HUBER_PX, IRLS_ROUNDS,
    LAYER2_AGREE, LAYER2_CELLS, LAYER2_EXCLUDE, LAYER2_MIN_PX, LAYER2_MIN_RES, LAYER2_TOL, remove_layer2,
)
from maple_solver.figure.field import (
    COUNTDOWN_BAND, DUP_DIFF, GREEN_MARGIN, SCALE, WHITE_TINT_MAX, field_shift, prepare,
)
from maple_solver.figure.motion import (
    ACCEL_SIGMA, BLEND_S, COAST_DAMP, COUNTDOWN_AFTER_S, CROSS_KEEP_R, EDGE_COVER_MIN, GATE_CHI2, GATE_MAX,
    LAUNCH_OVERLAP, LAUNCH_TIMEOUT_S, LOCK_ZONE_GROW, MEAS_SIGMA, MOTION_MIN, MOTION_MIN_RATE, MOVE_FALLBACK_S,
    MOVE_PX, P_INIT, REACQ_BEAT, REACQ_CONFIRM, REACQ_DOMINATE, REACQ_DOMINATE_FRAMES, REACQ_RATIO, REACQ_S,
    RIM_IN, RIM_INTERIOR, RIM_OUT, R_WEAK, SMOOTH_SIGMA, TIE_RATIO, TMPL_S, VALID_COVER_MIN, WHITE_BG_MARGIN,
    WHITE_BG_PCT, WHITE_FROM, WHITE_FROM_RANGE, WHITE_GONE, WHITE_MEAS_R, WHITE_MEAS_SHARE, WHITE_SCORE_GAIN,
    WHITE_SPAN, MotionTracker,
)
from maple_solver.figure.step_clock import STEP_DISP_MIN, STEP_FRAMES, STEP_MAX, STEP_ROUND, STEP_SLACK, StepClock

__all__ = ['ACCEL_SIGMA', 'BLEND_S', 'BORDER_PX', 'COAST_DAMP', 'COUNTDOWN_AFTER_S', 'COUNTDOWN_BAND',
           'CROSSHAIR_GROW', 'CROSS_KEEP_R', 'DISOCC_MARGIN', 'DUP_DIFF', 'EDGE_COVER_MIN', 'FIT_BORDER_PX',
           'FIT_EXCLUDE', 'FIT_STEP', 'GATE_CHI2', 'GATE_MAX', 'GREEN_MARGIN', 'HUBER_PX', 'IRLS_ROUNDS',
           'LAUNCH_OVERLAP', 'LAUNCH_TIMEOUT_S', 'LAYER2_AGREE', 'LAYER2_CELLS', 'LAYER2_EXCLUDE', 'LAYER2_MIN_PX',
           'LAYER2_MIN_RES', 'LAYER2_TOL', 'LOCK_ZONE_GROW', 'MEAS_SIGMA', 'MOTION_MIN', 'MOTION_MIN_RATE',
           'MOVE_FALLBACK_S', 'MOVE_PX', 'P_INIT', 'REACQ_BEAT', 'REACQ_CONFIRM', 'REACQ_DOMINATE',
           'REACQ_DOMINATE_FRAMES', 'REACQ_RATIO', 'REACQ_S', 'RIM_IN', 'RIM_INTERIOR', 'RIM_OUT', 'R_WEAK', 'SCALE',
           'SMOOTH_SIGMA', 'STEP_DISP_MIN', 'STEP_FRAMES', 'STEP_MAX', 'STEP_ROUND', 'STEP_SLACK', 'TIE_RATIO',
           'TMPL_MIN', 'TMPL_PAD', 'TMPL_RATE', 'TMPL_S', 'VALID_COVER_MIN', 'WHITE_BG_MARGIN', 'WHITE_BG_PCT',
           'WHITE_FROM', 'WHITE_FROM_RANGE', 'WHITE_GONE', 'WHITE_MEAS_R', 'WHITE_MEAS_SHARE', 'WHITE_SCORE_GAIN',
           'WHITE_SPAN', 'WHITE_TINT_MAX', 'MotionTracker', 'StepClock', 'field_shift', 'prepare', 'remove_layer2']
