"""Paths: chains of tracklets that could be one figure's way from a start slot to an end slot.

* **Links.** Every start slot is joined to every end slot by its ``K_PATHS`` cheapest chains of
  tracklets. A link costs the time it leaves unobserved, how badly a steady walk from one
  tracklet's end misses the next one's start, and the change of speed and size across it.
* **The walk.** In every recorded shuffle (11 known turns, 2026-12-09) a figure that changes
  slot walks in a straight line in x from its slot to the new one, in 1.65-2.72 s, so one going
  two slots walks twice as fast as one going one slot; a figure that keeps its slot steps aside
  by 33 px at most. A path from slot a to slot b pays for every detection of its tracklets that
  lies off the best such walk (``walk_misfit``).
* **Momentum.** A figure that rides a tracklet shared with another also pays for the change of
  speed from before it to after it: a walker keeps walking the same way after a pause.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from .stage import FRAME_S
from .tracklets import Floats, Tracklet

GAP_MAX_S = 1.6  # longest stretch a figure may go unobserved
REACH_PX = 25.0
REACH_PX_S = 350.0  # a figure walks at most this fast
GAP_COST_S = 30.0  # px per second unobserved
VEL_COST_S = 0.1  # px per px/s of speed change across a link
SIZE_COST = 40.0  # px per unit of log size across a link: front row to back row is ~0.9
REST_DT_S = 0.05  # the slots are taken to be occupied this long before / after the frames

# The walk from slot to slot (measured on the 11 known real shuffles)
WALK_S = (1.4, 3.1)  # a walk takes this long (1.65-2.72 s measured)
WALK_S_SPLIT = (0.8, 3.1)  # the same where a shuffle has two moves: those walks take ~1.1 s
WALK_STEP_S = 0.1  # grid step for a walk's start and its length
WALK_EARLY_S = 0.3  # a walk may have begun this long before the first frame
WALK_FREE_PX = 8.0  # a detection this near its figure's walk costs nothing
WALK_CAP_PX = 40.0  # no detection costs more than this
STAY_FREE_PX = 40.0  # a figure that keeps its slot may step aside this far (33 px measured)
WALK_COST = 3.0  # px of cost per px off the walk, per second of detections

K_PATHS = 10  # cheapest paths kept per start slot and end slot
MOMENTUM_COST_S = 0.1  # px per px/s between a figure's speed before and after a shared tracklet
GRID_END = 1e-6  # so a grid's last step is not lost to rounding

Path = list[int]  # tracklet indexes, in time order
CostedPath = tuple[float, Path]
LinkCosts = list[list[float | None]]


def slot_ends(
    slots: Sequence[float], rest_y: float, t_first: float, t_last: float
) -> tuple[list[Tracklet], list[Tracklet]]:
    """The slots before the first frame (sources) and after the last (sinks), as point tracklets."""
    sources = [_standing(x, rest_y, t_first - REST_DT_S) for x in slots]
    return sources, [_standing(x, rest_y, t_last + REST_DT_S) for x in slots]


def _standing(x: float, y: float, t: float) -> Tracklet:
    """A figure at rest at (x, y), as a tracklet of one point without weight."""
    tracklet = Tracklet()
    tracklet.add(t, (float(x), float(y), 0.0, 1.0))
    tracklet.close()
    tracklet.v0 = tracklet.v1 = (0.0, 0.0)
    tracklet.weight = 0.0
    return tracklet


def link_cost(a: Tracklet, b: Tracklet) -> float | None:
    """Cost (px) of a figure going from tracklet ``a``'s end to tracklet ``b``'s start, None if it cannot."""
    gap = b.t0 - a.t1
    if gap <= 0 or gap > GAP_MAX_S:
        return None
    dx, dy = b.p0[0] - a.p1[0], b.p0[1] - a.p1[1]
    if math.hypot(dx, dy) > REACH_PX + REACH_PX_S * gap:
        return None
    chord = (dx / gap, dy / gap)
    va = a.v1 if a.v1 is not None else chord
    vb = b.v0 if b.v0 is not None else chord
    miss = math.hypot(dx - 0.5 * (va[0] + vb[0]) * gap, dy - 0.5 * (va[1] + vb[1]) * gap)
    turn = math.hypot(va[0] - vb[0], va[1] - vb[1])
    return GAP_COST_S * gap + miss + VEL_COST_S * turn + SIZE_COST * abs(a.size1 - b.size0)


def links_between(nodes: Sequence[Tracklet]) -> LinkCosts:
    """[before][after] -> link cost or None, for every pair of ``nodes`` (sorted by t0), worked out once."""
    count = len(nodes)
    return [
        [link_cost(nodes[before], nodes[after]) if before < after else None for after in range(count)]
        for before in range(count)
    ]


def best_paths(
    source: Tracklet, nodes: Sequence[Tracklet], sinks: Sequence[Tracklet], between: LinkCosts
) -> list[list[CostedPath]]:
    """Per sink: up to ``K_PATHS`` cheapest (cost, path) from ``source`` through ``nodes`` (sorted by t0)."""
    reach = _reached(source, nodes, between)
    out: list[list[CostedPath]] = []
    for sink in sinks:
        found: list[CostedPath] = []
        for index, node in enumerate(nodes):
            step = link_cost(node, sink)
            if step is None:
                continue
            found.extend((cost + step, path) for cost, path in reach[index])
        direct = link_cost(source, sink)
        if direct is not None:
            found.append((direct, []))
        out.append(_cheapest_first(found))
    return out


def _reached(source: Tracklet, nodes: Sequence[Tracklet], between: LinkCosts) -> list[list[CostedPath]]:
    """Per node: the ``K_PATHS`` cheapest (cost, path) from ``source`` that end there."""
    reach: list[list[CostedPath]] = []
    for index, node in enumerate(nodes):
        found: list[CostedPath] = []
        first = link_cost(source, node)
        if first is not None:
            found.append((first, [index]))
        for before in range(index):
            step = between[before][index]
            if step is None:
                continue
            found.extend((cost + step, [*path, index]) for cost, path in reach[before])
        reach.append(_cheapest_first(found))
    return reach


def _cheapest_first(found: list[CostedPath]) -> list[CostedPath]:
    """The ``K_PATHS`` cheapest; of equal costs the one found first."""
    return sorted(found, key=lambda item: item[0])[:K_PATHS]


def walk_misfit(  # the walk: from where to where, between which times, how long it may take
    path: Path,
    nodes: Sequence[Tracklet],
    x_start: float,
    x_end: float,
    t_first: float,
    t_last: float,
    walk_s: tuple[float, float] = WALK_S,
) -> float:
    """Cost (px) of ``path``'s detections lying off the best straight walk from ``x_start`` to ``x_end``."""
    if not path:
        return 0.0
    times = np.concatenate([nodes[i].times for i in path]).astype(np.float64)
    xs = np.concatenate([[point[0] for point in nodes[i].points] for i in path]).astype(np.float64)
    if x_start == x_end:
        off = np.maximum(np.abs(xs - x_start) - STAY_FREE_PX, 0.0)
        return float(WALK_COST * np.minimum(off, WALK_CAP_PX).sum() * FRAME_S)
    starts = np.arange(t_first - WALK_EARLY_S, max(t_last - walk_s[0], t_first) + GRID_END, WALK_STEP_S)
    lengths = np.arange(walk_s[0], walk_s[1] + GRID_END, WALK_STEP_S)
    begin, length = (grid.reshape(-1, 1) for grid in np.meshgrid(starts, lengths, indexing="ij"))
    way = np.clip((times[None, :] - begin) / length, 0.0, 1.0)
    off = np.maximum(np.abs(xs[None, :] - (x_start + (x_end - x_start) * way)) - WALK_FREE_PX, 0.0)
    return float(WALK_COST * np.minimum(off, WALK_CAP_PX).sum(axis=1).min() * FRAME_S)


def momentum_costs(path: Path, nodes: Sequence[Tracklet]) -> Floats:
    """Per node on ``path``: ``MOMENTUM_COST_S`` x the speed change from the tracklet before it to the one after.

    The first and last tracklet of a path have a slot on one side, where the
    figure stands still by definition: no momentum to keep there.
    """
    out = np.zeros(len(nodes))
    for position in range(1, len(path) - 1):
        before, after = nodes[path[position - 1]].v1, nodes[path[position + 1]].v0
        if before is None or after is None:
            continue
        out[path[position]] = MOMENTUM_COST_S * math.hypot(before[0] - after[0], before[1] - after[1])
    return out
