"""One frame of the play area as the trackers see it: half size, grey, our own crosshair painted out.

Units everywhere in this package: "play px" are pixels of the play area at the client's 1:1
scale (758 x 508), "half px" the same area at half size (``HALF_W`` x ``HALF_H``), in which the
trackers work. A "field" is a frame that shows something new: the capture repeats pictures when
the game draws slowly, and a repeat says nothing about motion.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Any, TypedDict

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]
Mask = NDArray[np.bool_]
Point = tuple[float, float]
Pose = tuple[float, float, float]  # x, y (half px), angle (degrees)
Earlier = Sequence[tuple[Picture, float]]  # (play area, capture time) of frames captured shortly before
Stopwatch = Callable[[], tuple[float, float]]  # (wall s, this thread's CPU s), from any start
Took = tuple[float, float]  # (wall ms, thread CPU ms)

SCALE = 0.5
HALF_W, HALF_H = 379, 254
COUNTDOWN_BAND = (250, 70, 510, 180)  # play px (x0, y0, x1, y1): where the digits and START are drawn
GREEN_MARGIN = 40  # our crosshair: green this far above red and blue
WHITE_TINT_MAX = 24  # "white" is colourless: the START glow is light blue
DUP_DIFF = 0.5  # mean grey difference below which a field is a repeat
SHIFT_STEP = 6  # every so many pixels go into the field's shift
MS = 1000.0


class SharedField(TypedDict):
    """A field one tracker has prepared, for the other: the grey, the crosshair, and the flow to ``prev``."""

    gray: Picture
    cross: Mask
    flow: Picture | None
    prev: Picture | None


class AimState(TypedDict):
    """What the cursor needs to follow the shape between frames (play px, degrees, seconds)."""

    xy: Point  # the cursor point
    angle: float  # of the pose it was aimed at
    vel: Point
    spin: float
    aim_off: Point  # the aim point's offset from the shape's centre at angle 0


def no_stopwatch() -> tuple[float, float]:
    """The default stopwatch, which stands still: the updates are not timed."""
    return 0.0, 0.0


def since(stopwatch: Stopwatch, started: tuple[float, float]) -> Took:
    """(wall ms, thread CPU ms) since ``started``, an earlier reading of ``stopwatch``."""
    wall, cpu = stopwatch()
    return (wall - started[0]) * MS, (cpu - started[1]) * MS


def grown(mask: Picture, times: int) -> Picture:
    """``mask`` (uint8 0/1) grown by ``times`` pixels to every side."""
    return cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=times)


@lru_cache(maxsize=4)
def pixel_grid(shape: tuple[int, int] = (HALF_H, HALF_W)) -> tuple[Picture, Picture]:
    """(y, x) of every pixel of a field of ``shape`` (float32), made once per shape (read-only)."""
    yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]].astype(np.float32)
    yy.setflags(write=False)
    xx.setflags(write=False)
    return yy, xx


def tint_of(blue: Picture, green: Picture, red: Picture) -> Picture:
    """How far a pixel is from grey: the largest difference of two channels (uint8, exact)."""
    return cv2.max(cv2.max(cv2.absdiff(blue, red), cv2.absdiff(green, red)), cv2.absdiff(blue, green))


def prepare(play_bgr: Picture) -> tuple[Picture, Mask, Mask]:
    """(half-size grey with our crosshair painted out, the crosshair mask, the colourless pixels).

    uint8 all the way (int16 copies took 1 ms of every frame): a saturated negative difference is
    0, never above the margin.
    """
    half = cv2.resize(play_bgr, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(half, cv2.COLOR_BGR2GRAY)
    b, g, r = cv2.split(half)
    cross = (cv2.subtract(g, r) > GREEN_MARGIN) & (cv2.subtract(g, b) > GREEN_MARGIN)
    if cross.any():
        gray = cv2.inpaint(gray, grown(cross.astype(np.uint8), 2), 3, cv2.INPAINT_TELEA)
    return gray, cross, tint_of(b, g, r) <= WHITE_TINT_MAX


def flow_between(dis: cv2.DISOpticalFlow, gray: Picture, prev: Picture) -> Picture:
    """The optical flow from a grey field to an earlier one (current -> previous), at the current one's pixels."""
    no_guess: Any = None  # the stubs ask for a first guess, OpenCV does not
    return dis.calc(gray, prev, no_guess)


def is_repeat(gray: Picture, other: Picture) -> bool:
    """True when two grey fields show the same picture."""
    return float(cv2.absdiff(gray, other).mean()) < DUP_DIFF


def field_shift(flow: Picture) -> float:
    """How far the field moved between two fields: the median flow, which the background dominates."""
    step = SHIFT_STEP
    return float(np.hypot(np.median(flow[::step, ::step, 0]), np.median(flow[::step, ::step, 1])))


def peak_offset(surface: Picture, ix: int, iy: int) -> Point:
    """(dx, dy): the sub-pixel offset of the peak at (``ix``, ``iy``), by a parabola through its neighbours."""
    dx = dy = 0.0
    if 0 < ix < surface.shape[1] - 1:
        a, b, c = surface[iy, ix - 1], surface[iy, ix], surface[iy, ix + 1]
        den = a - 2 * b + c
        if den < 0:
            dx = 0.5 * (a - c) / den
    if 0 < iy < surface.shape[0] - 1:
        a, b, c = surface[iy - 1, ix], surface[iy, ix], surface[iy + 1, ix]
        den = a - 2 * b + c
        if den < 0:
            dy = 0.5 * (a - c) / den
    return dx, dy
