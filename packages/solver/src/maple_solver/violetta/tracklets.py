"""Tracklets: chains of detections that follow each other without doubt.

The four figures look alike, and the network misses figures and reports two that stand
together as one. So detections are chained only while there is no doubt whose they are. A
chain ends where two figures come within reach of one detection (a merge), where one figure
has two detections within reach (a split), or where the best frame-to-frame pairing is not
clearly better than the swapped one. ``paths`` and ``fit`` join the chains into whole walks.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .stage import FRAME_S, MIN_SCORE, Frame

LINK_PX = 12.0  # reach of a link between frames at zero time gap
LINK_PX_S = 150.0  # added reach per second since the tracklet's last detection
LINK_SIZE = 0.5  # log-size jump a link may have
SIZE_PX = 20.0  # px that one unit of log size counts for when pairing
SWAP_MARGIN_PX = 8.0  # the best pairing must beat the swapped one by this much
BRIDGE_S = 0.12  # a tracklet survives this long without a detection (~3 frames)
VEL_POINTS = 6  # detections used for a tracklet's speed at either end
MIN_VEL_S = 0.05  # a shorter stretch gives no speed
MIN_VEL_POINTS = 2  # and so do fewer detections
MIN_SIZE = 1e-3  # a size under this counts as this: the logarithm needs more than 0

Floats = NDArray[np.float64]
Point = tuple[float, float, float]  # x, y, log size
Detection = tuple[float, float, float, float]  # x, y, log size, score
Velocity = tuple[float, float]  # px/s


@dataclass
class Tracklet:
    """One chain of detections. ``close`` works out its ends once no more are added."""

    times: list[float] = field(default_factory=list[float])
    points: list[Point] = field(default_factory=list[Point])
    scores: list[float] = field(default_factory=list[float])
    t0: float = 0.0
    t1: float = 0.0
    p0: tuple[float, float] = (0.0, 0.0)
    p1: tuple[float, float] = (0.0, 0.0)
    v0: Velocity | None = None  # px/s at the start, None if too short
    v1: Velocity | None = None
    size0: float = 0.0  # log size at the start (it changes depth on the way)
    size1: float = 0.0
    weight: float = 0.0  # seconds of confident detection

    def add(self, t: float, detection: Detection) -> None:
        """Take ``detection``, seen at ``t``."""
        self.times.append(t)
        self.points.append(detection[:3])
        self.scores.append(detection[3])

    def close(self) -> Tracklet:
        """Work out both ends (time, place, speed, size) and the weight; returns itself."""
        points = np.asarray(self.points, np.float64)
        times = np.asarray(self.times, np.float64)
        self.t0, self.t1 = float(times[0]), float(times[-1])
        self.p0 = (float(points[0, 0]), float(points[0, 1]))
        self.p1 = (float(points[-1, 0]), float(points[-1, 1]))
        self.v0 = slope(times[:VEL_POINTS], points[:VEL_POINTS, :2])
        self.v1 = slope(times[-VEL_POINTS:], points[-VEL_POINTS:, :2])
        self.size0 = float(np.median(points[:VEL_POINTS, 2]))
        self.size1 = float(np.median(points[-VEL_POINTS:, 2]))
        self.weight = float(np.sum(self.scores)) * FRAME_S
        return self

    def predict(self, t: float) -> tuple[float, float]:
        """Where the tracklet's tip would be at time ``t``."""
        tip = self.points[-1]
        recent = np.asarray(self.points[-VEL_POINTS:])[:, :2]
        velocity = slope(np.asarray(self.times[-VEL_POINTS:]), recent)
        if velocity is None:
            return tip[0], tip[1]
        dt = t - self.times[-1]
        return tip[0] + velocity[0] * dt, tip[1] + velocity[1] * dt


def slope(times: NDArray[Any], points: NDArray[Any]) -> Velocity | None:
    """Least-squares velocity (px/s) of ``points`` over ``times``, None if the stretch is too short."""
    if len(times) < MIN_VEL_POINTS or times[-1] - times[0] < MIN_VEL_S:
        return None
    centred = times - times.mean()
    denom = float((centred**2).sum())
    return (
        float((centred * (points[:, 0] - points[:, 0].mean())).sum() / denom),
        float((centred * (points[:, 1] - points[:, 1].mean())).sum() / denom),
    )


def log_size(scale: float) -> float:
    """The logarithm of a figure's size, as every cost takes it."""
    return float(np.log(max(scale, MIN_SIZE)))


def build_tracklets(frames: Sequence[Frame]) -> list[Tracklet]:
    """The tracklets of ``frames``, by start time: detections chained while there is no doubt."""
    growing: list[Tracklet] = []
    done: list[Tracklet] = []
    for t, figures in frames:
        detections = [(x, y, log_size(scale), score) for x, y, scale, score in figures if score >= MIN_SCORE]
        links, broken = _links(growing, detections, t)
        survivors: list[Tracklet] = []
        for index, tracklet in enumerate(growing):
            if index in links:
                tracklet.add(t, detections[links[index]])
                survivors.append(tracklet)
            elif index in broken or t - tracklet.times[-1] > BRIDGE_S:
                done.append(tracklet)
            else:
                survivors.append(tracklet)
        growing = survivors + _started(detections, set(links.values()), t)
    return sorted((tracklet.close() for tracklet in done + growing), key=lambda each: (each.t0, each.p0[0]))


def _started(detections: list[Detection], taken: set[int], t: float) -> list[Tracklet]:
    """A new tracklet for every detection no tracklet took."""
    fresh: list[Tracklet] = []
    for index, detection in enumerate(detections):
        if index not in taken:
            tracklet = Tracklet()
            tracklet.add(t, detection)
            fresh.append(tracklet)
    return fresh


def _links(growing: list[Tracklet], detections: list[Detection], t: float) -> tuple[dict[int, int], set[int]]:
    """({tracklet index: detection index}, tracklets to end now) for one frame.

    The cheapest one-to-one pairing within reach, minus every pair that is in
    doubt: another tracklet could as well take the detection (a merge), the
    tracklet could as well take another detection (a split), or swapping two
    pairs costs nearly the same.
    """
    if not growing or not detections:
        return {}, set()
    cost = np.full((len(growing), len(detections)), np.inf)
    for i, tracklet in enumerate(growing):
        px, py = tracklet.predict(t)
        reach = LINK_PX + LINK_PX_S * (t - tracklet.times[-1])
        for j, detection in enumerate(detections):
            away = float(np.hypot(detection[0] - px, detection[1] - py))
            size_jump = abs(detection[2] - tracklet.points[-1][2])
            if away <= reach and size_jump <= LINK_SIZE:
                cost[i, j] = away + SIZE_PX * size_jump
    pairs = _pairing(cost)
    broken: set[int] = set()
    for i, j in pairs.items():
        broken |= _merges(cost, pairs, i, j)
        if _splits(cost, pairs, i, j):
            broken.add(i)
    for i in broken:
        pairs.pop(i, None)
    return pairs, broken


def _pairing(cost: Floats) -> dict[int, int]:
    """Greedy cheapest-first one-to-one pairing over the finite entries of ``cost``."""
    pairs: dict[int, int] = {}
    used: set[int] = set()
    order = np.dstack(np.unravel_index(np.argsort(cost, axis=None), cost.shape))[0]
    for i, j in order:
        if not np.isfinite(cost[i, j]):
            break
        if int(i) in pairs or int(j) in used:
            continue
        pairs[int(i)] = int(j)
        used.add(int(j))
    return pairs


def _merges(cost: Floats, pairs: dict[int, int], i: int, j: int) -> set[int]:
    """Tracklets to end because another one could as well take pair (i, j)'s detection."""
    mine = cost[i, j]
    out: set[int] = set()
    for other in range(cost.shape[0]):
        if other == i or not np.isfinite(cost[other, j]):
            continue
        if other not in pairs:  # it has none of its own: the two have merged
            if cost[other, j] - mine < SWAP_MARGIN_PX:
                out.update((i, other))
            continue
        swapped = cost[other, j] + cost[i, pairs[other]]
        if swapped - (mine + cost[other, pairs[other]]) < SWAP_MARGIN_PX:
            out.add(i)
    return out


def _splits(cost: Floats, pairs: dict[int, int], i: int, j: int) -> bool:
    """True if tracklet ``i`` could as well take a free detection as its own, ``j``."""
    taken = set(pairs.values())
    for rival in range(cost.shape[1]):
        if rival == j or rival in taken or not np.isfinite(cost[i, rival]):
            continue
        if cost[i, rival] - cost[i, j] < SWAP_MARGIN_PX:
            return True
    return False
