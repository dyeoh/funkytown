"""The method before the global fit: a greedy pass forwards and one backwards, compared.

Four tracks run forwards from the start slots and four backwards (time reversed) from the end
slots; the mapping is the pairing of forward and backward tracks that agree best, weighted
towards mid-shuffle where both have travelled equally far.

``shuffle.pin_shuffle`` asks it only when the global fit finds no mapping or fails: on
2026-12-09 the two passes disagreed with each other at a merge and the wrong one won. A low
margin of the fit is no reason to go back to them: in 300 simulated shuffles they were right no
more often than the fit where its margin was under 5 (1 of 3 each) and less often everywhere
else (86% against 97% overall).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import permutations

import numpy as np
from numpy.typing import NDArray

from .stage import MIN_SCORE, REST_Y, SLOT_CENTRES, SLOTS, Frame, Mapping, motion_only
from .tracklets import Point, log_size

DEFAULT_DT_S = 0.05
MIN_DT_S = 1e-3  # two frames are taken to be at least this far apart
MIN_VEL_DT_S = 0.02  # two frames closer than this: no velocity from their difference
MIN_SPAN_S = 1e-6  # and a shuffle at least this long
POS_SIGMA_PX = 10.0  # match tolerance at zero time gap
SPEED_PX_S = 260.0  # added tolerance per second since the last frame
LOG_SCALE_SIGMA = 0.18
LOG_SCALE_SIGMA_S = 1.5
GATE = 3.0  # normalised distance beyond which a track does not take a detection
UNMATCHED_COST = GATE  # cost of leaving a track unmatched
VEL_SMOOTH = 0.5
COAST_DAMP = 0.85  # velocity kept per coasting frame
MAX_SPEED = 350.0  # px/s: a bad match must not fling a track off the stage
MAX_LS_SPEED = 1.5  # log scale / s
STAGE_X = (15.0, 426.0)
STAGE_Y = (100.0, 250.0)
LS_RANGE = (float(np.log(0.35)), float(np.log(1.7)))  # module-state: two numbers worked out once


@dataclass
class _Track:
    x: float
    y: float
    ls: float = 0.0  # log scale
    vx: float = 0.0
    vy: float = 0.0
    vls: float = 0.0

    def ahead(self, dt: float) -> Point:
        """Where it would be ``dt`` seconds on."""
        return self.x + self.vx * dt, self.y + self.vy * dt, self.ls + self.vls * dt


def pin_two_pass(frames: Sequence[Frame]) -> tuple[Mapping, float]:
    """(mapping, margin) of one shuffle; the margin is the 2nd best cost - best (px per frame)."""
    frames = motion_only(frames)
    n = len(frames)
    forward = np.array(track_from_rest(frames))  # (n, SLOTS, 2)
    backward = np.array(track_from_rest(frames[::-1]))[::-1]
    times = np.array([t for t, _figures in frames], np.float64)
    span = max(times[-1] - times[0], MIN_SPAN_S)
    w = (times - times[0]) / span  # by time: frame drops do not shift it
    mix = 2.0 * np.minimum(w, 1.0 - w)  # (n,)
    dist = np.linalg.norm(forward[:, :, None, :] - backward[:, None, :, :], axis=3)  # (n, i forward, j backward)
    pair = (mix[:, None, None] * dist).sum(axis=0) / max(n, 1)  # (SLOTS, SLOTS)
    choices = _choices(SLOTS)
    costs = pair[np.arange(SLOTS)[None, :], choices].sum(axis=1)
    order = np.argsort(costs)
    return [int(v) for v in choices[order[0]]], float(costs[order[1]] - costs[order[0]])


def track_from_rest(frames: Sequence[Frame]) -> list[list[tuple[float, float]]]:
    """Four tracks started at the rest slots, run over ``frames``: their positions per frame."""
    tracks = [_Track(float(x), REST_Y) for x in SLOT_CENTRES]
    last_t: float | None = None
    out: list[list[tuple[float, float]]] = []
    choices: dict[int, NDArray[np.int64]] = {}  # by the number of options: each is worked out once
    for t, figures in frames:
        dt = DEFAULT_DT_S if last_t is None else max(MIN_DT_S, abs(t - last_t))
        last_t = t
        detections = [(x, y, log_size(scale)) for x, y, scale, score in figures if score >= MIN_SCORE]
        expected = [track.ahead(dt) for track in tracks]
        for track, place, j in zip(tracks, expected, _assign(expected, detections, dt, choices), strict=True):
            _step(track, place, None if j is None else detections[j], dt)
        out.append([(track.x, track.y) for track in tracks])
    return out


def _choices(options: int) -> NDArray[np.int64]:
    """Every way to give each slot another of ``options``, one a row."""
    return np.array(list(permutations(range(options), SLOTS)), np.int64)


def _assign(
    expected: list[Point], detections: list[Point], dt: float, choices: dict[int, NDArray[np.int64]]
) -> list[int | None]:
    """Track index -> detection index or None: the cheapest gated one-to-one matching."""
    sigma = POS_SIGMA_PX + SPEED_PX_S * dt
    sigma_ls = LOG_SCALE_SIGMA + LOG_SCALE_SIGMA_S * dt
    p = np.asarray(expected, np.float64)[:, None, :]
    d = np.asarray(detections, np.float64).reshape(-1, 3)[None, :, :]
    dist = np.sqrt(
        ((p[..., 0] - d[..., 0]) / sigma) ** 2
        + ((p[..., 1] - d[..., 1]) / sigma) ** 2
        + ((p[..., 2] - d[..., 2]) / sigma_ls) ** 2
    )
    dist = np.where(dist <= GATE, dist, np.inf)
    cost = np.concatenate([dist, np.full((SLOTS, SLOTS), UNMATCHED_COST)], axis=1)
    options = cost.shape[1]
    if options not in choices:
        choices[options] = _choices(options)
    totals = cost[np.arange(SLOTS)[None, :], choices[options]].sum(axis=1)
    best = choices[options][int(np.argmin(totals))]
    return [int(j) if j < len(detections) else None for j in best]


def _step(track: _Track, expected: Point, detection: Point | None, dt: float) -> None:
    """Move a track to its detection (or coast on its prediction), kept on the stage."""
    if detection is None:
        damp = COAST_DAMP ** (dt / DEFAULT_DT_S)  # per time, not per frame
        track.x, track.y, track.ls = expected
        track.vx, track.vy, track.vls = track.vx * damp, track.vy * damp, track.vls * damp
    else:
        if dt >= MIN_VEL_DT_S:
            track.vx = VEL_SMOOTH * (detection[0] - track.x) / dt + (1 - VEL_SMOOTH) * track.vx
            track.vy = VEL_SMOOTH * (detection[1] - track.y) / dt + (1 - VEL_SMOOTH) * track.vy
            track.vls = VEL_SMOOTH * (detection[2] - track.ls) / dt + (1 - VEL_SMOOTH) * track.vls
        track.x, track.y, track.ls = detection
    speed = float(np.hypot(track.vx, track.vy))
    if speed > MAX_SPEED:
        track.vx, track.vy = track.vx * MAX_SPEED / speed, track.vy * MAX_SPEED / speed
    track.vls = float(np.clip(track.vls, -MAX_LS_SPEED, MAX_LS_SPEED))
    track.x = float(np.clip(track.x, *STAGE_X))
    track.y = float(np.clip(track.y, *STAGE_Y))
    track.ls = float(np.clip(track.ls, *LS_RANGE))
