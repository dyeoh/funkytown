"""The stage of the Violetta window: the four slots, and frames of figures on it.

A figure is ``(x, y, scale, score)`` in window pixels, as the network gives it (``figures``).
A frame is ``(t, figures)``, with ``t`` the capture time in seconds. Everything after the
network works on these, never on a picture.
"""

from __future__ import annotations

from collections.abc import Sequence

Figure = tuple[float, float, float, float]  # x, y, scale (1.0 at rest), score
Frame = tuple[float, Sequence[Figure]]  # capture time (s), the figures seen
Mapping = list[int]  # the figure in start slot s ends in slot mapping[s]

SLOTS = 4
SLOT_CENTRES = (60, 164, 268, 372)  # figure centres at rest, window px (back layout: slots 104 apart)
REST_Y = 168.0  # figure centre height at rest
MIN_SCORE = 0.15  # a detection under this is nothing
FRAME_S = 1.0 / 27.0  # nominal frame period, for weights per detection
STILL_PX = 10  # every figure within this of a slot: still
STILL_Y_PX = 25  # a figure further than this from the rest height is off its slot
MOTION_PAD_S = 0.3  # rest kept either side of the motion when a shuffle is decided


def off_slot(figures: Sequence[Figure]) -> bool:
    """True if a found figure stands away from every rest slot (missing or extra peaks alone are not motion)."""
    for x, y, _scale, score in figures:
        if score < MIN_SCORE:
            continue
        if min(abs(x - centre) for centre in SLOT_CENTRES) > STILL_PX or abs(y - REST_Y) > STILL_Y_PX:
            return True
    return False


def motion_only(frames: Sequence[Frame]) -> Sequence[Frame]:
    """``frames`` trimmed to the motion plus ``MOTION_PAD_S`` of rest either side (all of them if none moved)."""
    moving = [t for t, figures in frames if off_slot(figures)]
    if not moving:
        return frames
    start, end = moving[0] - MOTION_PAD_S, moving[-1] + MOTION_PAD_S
    return [frame for frame in frames if start <= frame[0] <= end]


def in_time_order(frames: Sequence[Frame]) -> list[Frame]:
    """``frames`` with strictly rising times (a repeated or earlier time is dropped)."""
    out: list[Frame] = []
    for frame in frames:
        if not out or frame[0] > out[-1][0]:
            out.append(frame)
    return out
