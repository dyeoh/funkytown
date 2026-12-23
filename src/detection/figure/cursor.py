"""The cursor point and our crosshair in the picture: an adapter over maple_solver.figure.cursor (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes nothing.
"""

from maple_solver.figure.cursor import (
    ACCEL_SIGMA, CURSOR_GREEN, CURSOR_MAX_R, CURSOR_MIN_PX, CURSOR_PAD, EDGE_MIN, EURO_BETA, EURO_D_CUTOFF,
    EURO_MIN_CUTOFF, FAST_BETA, FAST_MIN_CUTOFF, INSIDE_SHARE, LEAD_S, MEAS_SIGMA, PLAY_HALF, CursorFilter,
    OneEuro, cursor_disc,
)

__all__ = ['ACCEL_SIGMA', 'CURSOR_GREEN', 'CURSOR_MAX_R', 'CURSOR_MIN_PX', 'CURSOR_PAD', 'EDGE_MIN', 'EURO_BETA',
           'EURO_D_CUTOFF', 'EURO_MIN_CUTOFF', 'FAST_BETA', 'FAST_MIN_CUTOFF', 'INSIDE_SHARE', 'LEAD_S', 'MEAS_SIGMA',
           'PLAY_HALF', 'CursorFilter', 'OneEuro', 'cursor_disc']
