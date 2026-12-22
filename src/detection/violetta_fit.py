"""One global fit of a Violetta shuffle: an adapter over maple_solver.violetta (ADR-0009).

The fit, and why it is so, are in the package: the tracklets in ``maple_solver.violetta.tracklets``,
the paths and the walk from slot to slot in ``paths``, the mapping of one move in ``fit``, shuffles
of two moves in ``moves``. This module keeps the names legacy callers use (the tracker, the tests
and the research repository's scripts).

``fit_moves`` looks up this module's ``fit_shuffle`` at every call, as legacy's did, so a test that
replaces it is heard. The constants are the package's: changing one here changes nothing.
"""

from maple_solver.violetta.fit import (
    MAX_TRACKLETS,
    SHARE_COST_S,
    UNUSED_COST_S,
    Fit,
    fit_shuffle,
    observed,
    tracks,
)
from maple_solver.violetta.moves import (
    MOVE_MIN_S,
    MOVED_S,
    REST_DETECTIONS,
    REST_DRIFT_PX,
    REST_PX,
    REST_S,
    REST_SCORE,
    REST_SPAN_S,
    SPLIT_COST,
    Moves,
)
from maple_solver.violetta.moves import fit_moves as _fit_moves
from maple_solver.violetta.moves import rests_between_moves as _rests_between_moves
from maple_solver.violetta.paths import (
    GAP_COST_S,
    GAP_MAX_S,
    K_PATHS,
    MOMENTUM_COST_S,
    REACH_PX,
    REACH_PX_S,
    REST_DT_S,
    SIZE_COST,
    STAY_FREE_PX,
    VEL_COST_S,
    WALK_CAP_PX,
    WALK_COST,
    WALK_FREE_PX,
    WALK_S,
    WALK_S_SPLIT,
    WALK_STEP_S,
    link_cost,
    walk_misfit,
)
from maple_solver.violetta.stage import FRAME_S, MIN_SCORE, SLOTS
from maple_solver.violetta.stage import in_time_order as _in_time_order
from maple_solver.violetta.tracklets import (
    BRIDGE_S,
    LINK_PX,
    LINK_PX_S,
    LINK_SIZE,
    MIN_VEL_S,
    SIZE_PX,
    SWAP_MARGIN_PX,
    VEL_POINTS,
    Tracklet,
    build_tracklets,
)

__all__ = ['BRIDGE_S', 'FRAME_S', 'GAP_COST_S', 'GAP_MAX_S', 'K_PATHS', 'LINK_PX', 'LINK_PX_S', 'LINK_SIZE',
           'MAX_TRACKLETS', 'MIN_SCORE', 'MIN_VEL_S', 'MOMENTUM_COST_S', 'MOVED_S', 'MOVE_MIN_S', 'REACH_PX',
           'REACH_PX_S', 'REST_DETECTIONS', 'REST_DRIFT_PX', 'REST_DT_S', 'REST_PX', 'REST_S', 'REST_SCORE',
           'REST_SPAN_S', 'SHARE_COST_S', 'SIZE_COST', 'SIZE_PX', 'SLOTS', 'SPLIT_COST', 'STAY_FREE_PX',
           'SWAP_MARGIN_PX', 'UNUSED_COST_S', 'VEL_COST_S', 'VEL_POINTS', 'WALK_CAP_PX', 'WALK_COST', 'WALK_FREE_PX',
           'WALK_S', 'WALK_STEP_S', 'WALK_S_SPLIT', 'Fit', 'Moves', 'Tracklet', '_in_time_order',
           '_rests_between_moves', 'build_tracklets', 'fit_moves', 'fit_shuffle', 'link_cost', 'observed', 'tracks',
           'walk_misfit']


def fit_moves(frames, slots, rest_y):
    """The mapping of one shuffle's FRAMES, made of one move or of several: a Moves (None: no mapping)."""
    return _fit_moves(frames, slots, rest_y, fit=lambda *move: fit_shuffle(*move))
