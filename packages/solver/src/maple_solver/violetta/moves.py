"""A whole shuffle: one move, or several with a rest in the slots between them.

In some shuffles the figures change slots, stand in the slots for about a second and change
slots again (6 of 56 known ones; Maple failed a round on one on 2026-12-16). One straight walk
cannot explain that, so ``fit_moves`` also cuts the shuffle where all four stand still in the
slots, fits each move on its own and joins the mappings, and takes that answer where it
explains the detections better.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from .fit import Fit, fit_shuffle
from .paths import WALK_S_SPLIT
from .stage import FRAME_S, SLOTS, Figure, Frame, Mapping, in_time_order
from .tracklets import Floats

# A rest between two moves: every slot holds a figure that stands still
REST_PX = 17.0  # a resting figure is this near its slot
REST_SCORE = 0.3  # and detected at least this well
REST_S = 0.28  # window in which the four must stand still (the rests measured last ~1.1 s)
REST_SPAN_S = 0.18  # a slot's figure is seen over this much of the window
REST_DETECTIONS = 3  # and this often: 30% missing detections leave 5 or 6 of 8
REST_DRIFT_PX = 12.0  # and moves no further than this (a walker: 25 px and more)
DRIFT_PERCENTILES = (10, 90)  # one wild detection does not end a rest
MOVED_S = 0.5  # on either side of it a slot is empty this long: a move, not more of the same rest
MOVE_MIN_S = 0.9  # a rest nearer the shuffle's start or end than this is not between two moves
SPLIT_COST = 25.0  # px: a cut must explain the shuffle this much better than one move does

FitOneMove = Callable[..., Fit | None]  # fit_shuffle, or a stand-in: (frames, slots, rest_y[, walk_s])


@dataclass
class Moves:
    """The answer for a whole shuffle."""

    mapping: Mapping  # start slot s ends in slot mapping[s] after every move
    margin: float  # px, the least certain move's
    cost: float
    fits: list[Fit]  # one Fit per move


def fit_moves(
    frames: Sequence[Frame], slots: Sequence[float], rest_y: float, *, fit: FitOneMove = fit_shuffle
) -> Moves | None:
    """The mapping of one shuffle's ``frames``, made of one move or of several (None: no mapping).

    ``fit`` decides one move: the legacy adapter gives its own name for it.
    """
    frames = in_time_order(frames)
    whole = fit(frames, slots, rest_y)
    one_move = None if whole is None else Moves(whole.mapping, whole.margin, whole.cost, [whole])
    cuts = rests_between_moves(frames, slots)
    if not cuts:
        return one_move
    edges = [float("-inf"), *cuts, float("inf")]
    parts = [fit([f for f in frames if a <= f[0] < b], slots, rest_y, WALK_S_SPLIT) for a, b in pairwise(edges)]
    fits = [part for part in parts if part is not None]
    if len(fits) < len(parts):
        return one_move
    cost = sum(part.cost for part in fits)
    if one_move is not None and cost + SPLIT_COST * len(cuts) >= one_move.cost:
        return one_move
    mapping = list(range(SLOTS))
    for part in fits:
        mapping = [part.mapping[slot] for slot in mapping]
    return Moves(mapping, min(part.margin for part in fits), cost, fits)


def rests_between_moves(frames: Sequence[Frame], slots: Sequence[float]) -> list[float]:
    """Times at which all four figures stand still in the slots, the first and last rest of ``frames`` left out.

    Each slot is judged on its own over a window of ``REST_S``, so a missed
    detection does not end a rest. Of all such windows the stillest counts,
    and no second one within ``MOVE_MIN_S`` of it.
    """
    times: Floats = np.array([t for t, _figures in frames])
    held: Floats = np.array([_in_slots(figures, slots) for _t, figures in frames]).reshape(
        len(frames), SLOTS
    )  # x, NaN: empty
    found: list[tuple[float, float]] = []  # (drift, middle of the window)
    for k, begin in enumerate(float(t) for t in times):
        if begin - times[0] < MOVE_MIN_S or times[-1] - (begin + REST_S) < MOVE_MIN_S:
            continue
        stop = int(np.searchsorted(times, begin + REST_S, side="right"))
        if not (_moved(held[:k]) and _moved(held[stop:])):
            continue  # still the first rest, or already the last one
        drift = max(_drift(times[k:stop], held[k:stop, slot]) for slot in range(SLOTS))
        if drift <= REST_DRIFT_PX:
            found.append((drift, begin + REST_S / 2))
    cuts: list[float] = []
    for _drift_px, middle in sorted(found):
        if all(abs(middle - cut) >= MOVE_MIN_S for cut in cuts):
            cuts.append(middle)
    return sorted(cuts)


def _in_slots(figures: Sequence[Figure], slots: Sequence[float]) -> list[float]:
    """Per slot the x of the figure nearest to it, NaN where none is within ``REST_PX``."""
    xs: list[float] = []
    for slot in slots:
        away = [
            (abs(x - slot), x) for x, _y, _scale, score in figures if score >= REST_SCORE and abs(x - slot) <= REST_PX
        ]
        xs.append(min(away, key=lambda item: item[0])[1] if away else float("nan"))
    return xs


def _moved(held: Floats) -> bool:
    """True if some slot stood empty for ``MOVED_S`` in all: the figures were on their way."""
    return bool(np.isnan(held).any(axis=1).sum() * FRAME_S >= MOVED_S)


def _drift(times: Floats, xs: Floats) -> float:
    """How far (px) one slot's figure moves in a window; inf when it was not there for ``REST_SPAN_S`` of it."""
    seen = ~np.isnan(xs)
    if seen.sum() < REST_DETECTIONS or times[seen][-1] - times[seen][0] < REST_SPAN_S:
        return float("inf")
    low, high = np.percentile(xs[seen], DRIFT_PERCENTILES)
    return float(high - low)
