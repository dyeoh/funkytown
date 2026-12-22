"""One global fit of one move: which start slot ends in which slot.

The four figures look alike, start in the four slots and end in them. The old pinning ran one
greedy tracker forwards and one backwards and compared them (``two_pass``); each made its own
choice at a merge and the two could disagree (Maple 2026-12-09, the failed round's last turn).

Here the move is decided once: detections are chained into tracklets (``tracklets``), tracklets
are joined into the cheapest paths from every start slot to every end slot (``paths``), and for
each of the 24 mappings the cheapest choice of one path per figure is taken, with a price for
confident detections nobody explains and for two figures riding the same tracklet. The margin
is the distance to the next best mapping (px, low = unsure).

A shuffle of several moves is ``moves.fit_moves``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import permutations

import numpy as np
from numpy.typing import NDArray

from .paths import REST_DT_S, WALK_S, Path, best_paths, links_between, momentum_costs, slot_ends, walk_misfit
from .stage import FRAME_S, SLOTS, Frame, Mapping, in_time_order
from .tracklets import Floats, Tracklet, build_tracklets

MAX_TRACKLETS = 90  # more than this (real shuffles: 12-47): the weakest are dropped to stay in time
UNUSED_COST_S = 100.0  # px per second of confident detections left unexplained
SHARE_COST_S = 15.0  # px per second two figures ride one tracklet (cheaper than a gap)
SHARED_BY = 2  # figures on one tracklet that make it a shared one

Option = tuple[float, Path, Floats]  # a path's cost, the path, its momentum costs per tracklet
Options = list[list[list[Option]]]  # [start slot][end slot] -> the paths between them


@dataclass
class Fit:
    """The answer for one move, with everything it was decided on."""

    mapping: Mapping  # start slot s ends in slot mapping[s]
    margin: float  # px to the next best mapping
    cost: float
    paths: list[Path]  # per start slot: tracklet indexes
    tracklets: list[Tracklet]
    shared: list[int]  # tracklet indexes ridden by two figures in the chosen fit
    ranking: list[tuple[float, Mapping]]  # cheapest first


def fit_shuffle(
    frames: Sequence[Frame], slots: Sequence[float], rest_y: float, walk_s: tuple[float, float] = WALK_S
) -> Fit | None:
    """The cheapest mapping of start slots to end slots for one move's ``frames`` (None: no frames)."""
    frames = in_time_order(frames)
    if not frames:
        return None
    nodes = _strongest(build_tracklets(frames))
    options = _options(nodes, slots, rest_y, (frames[0][0], frames[-1][0]), walk_s)
    unused = np.array([UNUSED_COST_S * node.weight for node in nodes])
    share = np.array([SHARE_COST_S * max(node.t1 - node.t0, FRAME_S) for node in nodes])
    ranking: list[tuple[float, Mapping]] = []
    chosen: dict[tuple[int, ...], list[Path]] = {}
    for mapping in permutations(range(SLOTS)):
        best = _cheapest(mapping, options, unused, share)
        if best is None:
            continue
        ranking.append((best[0], list(mapping)))
        chosen[mapping] = best[1]
    if not ranking:
        return None
    ranking.sort(key=lambda item: item[0])
    cost, winner = ranking[0]
    margin = ranking[1][0] - cost if len(ranking) > 1 else float("inf")
    paths = chosen[tuple(winner)]
    return Fit(winner, float(margin), float(cost), paths, nodes, _shared(paths, len(nodes)), ranking)


def _options(
    nodes: list[Tracklet],
    slots: Sequence[float],
    rest_y: float,
    span: tuple[float, float],
    walk_s: tuple[float, float],
) -> Options:
    """The cheapest paths from every slot to every slot, each with its cost off the walk added."""
    first, last = span
    sources, sinks = slot_ends(slots, rest_y, first, last)
    between = links_between(nodes)
    options: Options = []
    for start, source in enumerate(sources):
        per_end: list[list[Option]] = []
        for end, paths in enumerate(best_paths(source, nodes, sinks, between)):
            per_end.append(
                [
                    (
                        cost + walk_misfit(path, nodes, slots[start], slots[end], first, last, walk_s),
                        path,
                        momentum_costs(path, nodes),
                    )
                    for cost, path in paths
                ]
            )
        options.append(per_end)
    return options


def _strongest(nodes: list[Tracklet]) -> list[Tracklet]:
    """At most ``MAX_TRACKLETS`` tracklets, the weakest dropped, still sorted by start time."""
    if len(nodes) <= MAX_TRACKLETS:
        return nodes
    keep = sorted(nodes, key=lambda node: node.weight, reverse=True)[:MAX_TRACKLETS]
    return sorted(keep, key=lambda node: (node.t0, node.p0[0]))


def _shared(paths: list[Path], count: int) -> list[int]:
    """The tracklets more than one of ``paths`` uses."""
    riders = np.zeros(count, int)
    for path in paths:
        for index in path:
            riders[index] += 1
    return [int(i) for i in np.nonzero(riders >= SHARED_BY)[0]]


def _cheapest(
    mapping: tuple[int, ...], options: Options, unused: Floats, share: Floats
) -> tuple[float, list[Path]] | None:
    """(cost, [path per start slot]) of the cheapest choice of one path per figure for ``mapping``, or None."""
    lists = [options[start][mapping[start]] for start in range(SLOTS)]
    if any(not paths for paths in lists):
        return None
    nodes = len(unused)
    total = np.zeros([len(paths) for paths in lists])
    count = np.zeros([len(paths) for paths in lists] + [nodes], np.int16)
    momentum: list[Floats] = []
    for axis, paths in enumerate(lists):
        shape = [1] * SLOTS
        shape[axis] = len(paths)
        total = total + np.array([cost for cost, _path, _turn in paths]).reshape(shape)
        count = count + _used(paths, nodes).reshape([*shape, nodes])
        momentum.append(np.array([turn for _cost, _path, turn in paths]).reshape([*shape, nodes]))
    total = total + ((count == 0) * unused).sum(axis=-1) + (np.maximum(count - 1, 0) * share).sum(axis=-1)
    shared = count >= SHARED_BY
    for turn in momentum:
        total = total + (turn * shared).sum(axis=-1)
    best = np.unravel_index(int(np.argmin(total)), total.shape)
    return float(total[best]), [lists[axis][int(k)][1] for axis, k in enumerate(best)]


def _used(paths: list[Option], nodes: int) -> NDArray[np.int16]:
    """(paths, nodes): 1 where the path goes through the tracklet."""
    used = np.zeros((len(paths), nodes), np.int16)
    for row, (_cost, path, _turn) in enumerate(paths):
        for index in path:
            used[row, index] = 1
    return used


def observed(fit: Fit, frames: Sequence[Frame]) -> NDArray[np.bool_]:
    """(n frames, ``SLOTS``) bool: the figure has a detection of its own in that frame (not a shared one)."""
    times = np.array([t for t, _figures in frames], np.float64)
    out = np.zeros((len(times), SLOTS), np.bool_)
    for start, path in enumerate(fit.paths):
        for index in path:
            if index in fit.shared:
                continue
            out[np.isin(times, fit.tracklets[index].times), start] = True
    return out


def tracks(fit: Fit, frames: Sequence[Frame], slots: Sequence[float], rest_y: float) -> Floats:
    """(n frames, ``SLOTS``, 3) positions (x, y, log size) of the fitted figures, filled in across gaps."""
    times = np.array([t for t, _figures in frames], np.float64)
    out = np.zeros((len(times), SLOTS, 3))
    for start, path in enumerate(fit.paths):
        knots_t = [times[0] - REST_DT_S]
        knots_p = [(float(slots[start]), float(rest_y), 0.0)]
        for index in path:
            node = fit.tracklets[index]
            knots_t.extend(node.times)
            knots_p.extend(node.points)
        knots_t.append(times[-1] + REST_DT_S)
        knots_p.append((float(slots[fit.mapping[start]]), float(rest_y), 0.0))
        places = np.asarray(knots_p, np.float64)
        for dim in range(3):
            out[:, start, dim] = np.interp(times, knots_t, places[:, dim])
    return out
