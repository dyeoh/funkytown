"""The path tracker's evidence: an adapter over maple_solver.figure.own_motion (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes nothing.
Replacing ``fit_background`` here is not heard either.
"""

from maple_solver.figure.background import fit_background
from maple_solver.figure.own_motion import (
    CROSSHAIR_PAD, DIRECTIONS, DISTANCES, EDGE_CAP, EDGE_FLOOR, EDGE_WEIGHT, EDGE_WINDOW, FLOW_PRESET,
    HIDDEN_EDGE, HIDDEN_MOTION, HIDDEN_NEW, MOTION_CAP, MOTION_SPAN, MOTION_WEIGHT, NEW_EDGE_WEIGHT,
    OUTLINE_POINTS, OUTLINE_SMOOTH, SOURCE_MARGIN, UNSEEN, OwnMotion, outline,
)
from maple_solver.figure.background import FIT_EXCLUDE, TEXT_GLOW_TINT, TEXT_GLOW_V, TEXT_GROW, bg_field
from maple_solver.figure.cursor import cursor_disc
from maple_solver.figure.field import HALF_H, HALF_W, SCALE

__all__ = ['CROSSHAIR_PAD', 'DIRECTIONS', 'DISTANCES', 'EDGE_CAP', 'EDGE_FLOOR', 'EDGE_WEIGHT', 'EDGE_WINDOW',
           'FIT_EXCLUDE', 'FLOW_PRESET', 'HALF_H', 'HALF_W', 'HIDDEN_EDGE', 'HIDDEN_MOTION', 'HIDDEN_NEW',
           'MOTION_CAP', 'MOTION_SPAN', 'MOTION_WEIGHT', 'NEW_EDGE_WEIGHT', 'OUTLINE_POINTS', 'OUTLINE_SMOOTH',
           'SCALE', 'SOURCE_MARGIN', 'TEXT_GLOW_TINT', 'TEXT_GLOW_V', 'TEXT_GROW', 'UNSEEN', 'OwnMotion', 'bg_field',
           'cursor_disc', 'fit_background', 'outline']
