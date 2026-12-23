"""The target's silhouette at any angle: an adapter over maple_solver.figure.template (ADR-0009).

It keeps the names legacy callers use (the solver, the tests and the research repository's
scripts). The constants are the package's: changing one here changes nothing.
"""

from maple_solver.figure.field import HALF_H, HALF_W
from maple_solver.figure.template import (
    ANGLE_STEP, DEEP_SHARE, SYM_IOU, SYM_PERIODS, W_DIST, W_IN, W_RIM, Template, aim_point, edge_map,
    symmetry_period,
)

__all__ = ['ANGLE_STEP', 'DEEP_SHARE', 'HALF_H', 'HALF_W', 'SYM_IOU', 'SYM_PERIODS', 'W_DIST', 'W_IN', 'W_RIM',
           'Template', 'aim_point', 'edge_map', 'symmetry_period']
