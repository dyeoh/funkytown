"""The background's motion between two fields: an adapter over maple_solver.figure.background (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes nothing.
The node grid is made here, at import, as legacy's was: made later, the first lock-on after a start would wait some 20 ms for it.
"""

from maple_solver.figure.background import (
    BORDER_PX, CROSSHAIR_GROW, DISOCC_MARGIN, FIT_BORDER_PX, FIT_EXCLUDE, FIT_STEP, GRID_LAMBDA, GRID_NODES,
    GRID_NX, GRID_NY, HUBER_PX, IRLS_ROUNDS, LAYER2_EXCLUDE, RES_CLIP, TEXT_GLOW_TINT, TEXT_GLOW_V, TEXT_GROW,
    TEXT_ZONE, WHITE_MIN_SPAN, FieldMotion, bg_field, fit_background, node_grid, sourced,
)
from maple_solver.figure.field import DUP_DIFF, HALF_H, HALF_W
from maple_solver.figure.background import remove_layer2
from maple_solver.figure.field import COUNTDOWN_BAND, SCALE, prepare

__all__ = ['BORDER_PX', 'COUNTDOWN_BAND', 'CROSSHAIR_GROW', 'DISOCC_MARGIN', 'DUP_DIFF', 'FIT_BORDER_PX',
           'FIT_EXCLUDE', 'FIT_STEP', 'GRID_BASIS', 'GRID_D', 'GRID_LAMBDA', 'GRID_NODES', 'GRID_NX', 'GRID_NY',
           'HALF_H', 'HALF_W', 'HUBER_PX', 'IRLS_ROUNDS', 'LAYER2_EXCLUDE', 'RES_CLIP', 'SCALE', 'TEXT_GLOW_TINT',
           'TEXT_GLOW_V', 'TEXT_GROW', 'TEXT_ZONE', 'WHITE_MIN_SPAN', 'FieldMotion', 'bg_field', 'fit_background',
           'prepare', 'remove_layer2', 'sourced']

GRID_BASIS = node_grid().basis
GRID_D = node_grid().differences
