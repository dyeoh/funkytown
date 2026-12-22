"""A run of sightings over time, and whether it wanders the way the notice does.

Maple2, 2026-12-13 (jailed): on a busy map many letters had the blob's own colour and the
monsters and damage numbers behind the blob filled the box with edges. The notice scored
0.52-0.58 over scenery and about 0.40 over monsters, and was lost after its first jump. The
best match's place stayed right all the same: for 6 s it sat on the notice, a few px from
frame to frame, at 0.30-0.50, while a static piece of UI text scored 0.43 on one pixel for 380
frames. So a notice that is known to be there is followed at lower scores
(``tracker.NoticeTracker``), and a dim match that keeps its place confirms the notice
(``detector.NoticeDetector``), when it drifts the way the notice does: what this module
judges.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

import numpy as np

from .matching import Sighting

Track = list[tuple[float, Sighting]]  # (time in s, sighting), oldest first

TRACK_STEP_PX = 25  # each sighting this close to the one before (the notice: 96% under 20 px)
TRACK_S = 0.5  # kept up this long
TRACK_FRAMES = 4  # over at least this many frames
TRACK_PATH_PX = 12  # having moved this far in all (UI text does not move)
TRACK_RISE_PX = 4  # and this far up or down (scrolling text moves along x only)
TRACK_GAP_S = 0.25  # with no hole longer than this (one frame hidden by an effect does not end it)
TRACK_WINDOW = 1.5  # only the last TRACK_WINDOW x the wanted time counts: old jitter must not add up
TRACK_EXTENT_PX = 80  # all of it within this many px across and down (a panning screen moves text more)


def distance(a: Sequence[int], b: Sequence[int]) -> float:
    """The distance in px between two points."""
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def better(a: Sighting | None, b: Sighting | None) -> Sighting | None:
    """The higher scoring of two matches (either may be None; ``a`` on a tie)."""
    if a is None or (b is not None and b.score > a.score):
        return b
    return a


def extended(track: Track, found: Sighting | None, now: float, score_min: float, span: float) -> Track:
    """``track`` with ``found`` at ``now`` added, if ``found`` goes on from it; the track to keep.

    A match under ``score_min``, or one too far from the track's last place, is left out: the
    track goes on if the next one fits again within ``TRACK_GAP_S``, and starts anew (from
    ``found``, if it is good enough) after that. Sightings older than ``TRACK_WINDOW`` x
    ``span`` are dropped. The track given is not changed.
    """
    good = found is not None and found.score >= score_min
    if track and now - track[-1][0] > TRACK_GAP_S:
        track = []
    if good and found is not None and (not track or distance(found.centre, track[-1][1].centre) <= TRACK_STEP_PX):
        track = [*track, (now, found)]
    return [(at, sighting) for at, sighting in track if now - at <= TRACK_WINDOW * span]


def drifts_like_the_notice(track: Track, span: float = TRACK_S, rise_min: float = TRACK_RISE_PX) -> bool:
    """True for a run of sightings of ``span`` seconds that wandered as the notice does.

    It moved, and not only sideways (UI text does not move, a banner scrolls along x), but
    stayed within ``TRACK_EXTENT_PX`` (text on a panning screen, or damage numbers floating
    up, travel further).
    """
    if len(track) < TRACK_FRAMES or track[-1][0] - track[0][0] < span:
        return False
    centres = [sighting.centre for _time, sighting in track]
    path = sum(distance(a, b) for a, b in pairwise(centres))
    width = max(x for x, _y in centres) - min(x for x, _y in centres)
    rise = max(y for _x, y in centres) - min(y for _x, y in centres)
    return path >= TRACK_PATH_PX and rise_min <= rise <= TRACK_EXTENT_PX and width <= TRACK_EXTENT_PX
