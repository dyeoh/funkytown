"""Finding the minimap's border in the top-left of the client image.

The minimap panel is a rounded rectangle with a light stroke around a darker
picture. Two methods, tried in this order:

1. **A closed ring.** Threshold the brightness, find outlines that have a hole
   in them, take the largest that fills its bounding box. Fixed corner
   templates were tried first and matched the world-map icon after a client
   update; the shape does not have that problem.
2. **Straight sides.** When the mouse cursor lies on the border its dark
   outline cuts the ring open. The left and right sides are still two long
   bright columns, with most of a bright line across their ends.

Every threshold is a field of ``FinderSettings`` and each one exists because
of a wrong box that was once found; the comments say which.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import astuple, dataclass
from typing import cast

import cv2
import numpy as np
import numpy.typing as npt

from ..frames import Image, as_image
from .box import Box

Mask = npt.NDArray[np.bool_]
Side = tuple[int, int, int]  # column, first row, row after the last
FINGERPRINT_CHARS = 12
NO_CHILD = -1  # OpenCV's hierarchy entry for "this outline has no hole"
FIRST_CHILD = 2  # its index within a hierarchy row


@dataclass(frozen=True, slots=True)
class FinderSettings:
    """Every number the finder uses. Lengths are client-area pixels at 1366x768."""

    # Where to look: wide maps (368 px) do not fit in a quarter of the width.
    search_height_div: int = 3
    search_width_div: int = 2

    # The ring.
    brightness_min: int = 190
    ring_min_extent: float = 0.9  # outline area / bounding-box area
    ring_min_size_px: int = 30  # rejects icon-sized rings
    ring_aspect_min: float = 0.1  # only degenerate shapes: corridor maps are long and thin
    ring_aspect_max: float = 10.0

    # The straight sides.
    side_min_px: int = 40  # a side is a bright column run at least this long
    side_align_px: int = 3  # the two sides end within this of each other ...
    side_top_slack_px: int = 20  # ... and start within this: the cursor may cover the top of one
    line_reach_px: int = 3  # the top or bottom line starts within this beyond the sides' ends (rounded corners)
    line_cover_min: float = 0.6  # share of a top or bottom line that must be bright

    # The picture inside the border.
    border_px: int = 3
    picture_min_px: int = 10  # never smaller than the player's marker

    # What can be a minimap: real ones measure 166x71 and up, sit under the map-name
    # header (top at 68 to 71) and are docked at the left edge (border at x 7).
    min_width_px: int = 120
    min_height_px: int = 50
    max_height_px: int = 220
    min_top_px: int = 40  # a box reaching the top of the screen is a login panel or another window
    max_left_px: int = 40  # scenery in mid-screen was once taken for it

    def fingerprint(self) -> str:
        """A short hash of the values: a cached box measured with other settings is not trusted."""
        return hashlib.sha256(repr(astuple(self)).encode()).hexdigest()[:FINGERPRINT_CHARS]


DEFAULT_SETTINGS = FinderSettings()


def search_area(image: Image, settings: FinderSettings = DEFAULT_SETTINGS) -> Image:
    """The top-left part of a client image in which the minimap is looked for (a view)."""
    height, width = image.shape[:2]
    return image[: height // settings.search_height_div, : width // settings.search_width_div]


def plausible(box: Box, settings: FinderSettings = DEFAULT_SETTINGS) -> bool:
    """True if ``box`` has a minimap's size and place."""
    if box.width < settings.min_width_px:
        return False
    if not settings.min_height_px <= box.height <= settings.max_height_px:
        return False
    return box.top >= settings.min_top_px and box.left <= settings.max_left_px


def picture_box(border: Box, settings: FinderSettings = DEFAULT_SETTINGS) -> Box:
    """The minimap picture inside a border whose outer edge is ``border``."""
    left, top = border.left + settings.border_px, border.top + settings.border_px
    return Box(
        left,
        top,
        max(left + settings.picture_min_px, border.right - settings.border_px),
        max(top + settings.picture_min_px, border.bottom - settings.border_px),
    )


def find_border(
    search_image: Image, settings: FinderSettings = DEFAULT_SETTINGS, *, plausible_only: bool = False
) -> Box | None:
    """The outer edge of the largest minimap-like border in ``search_image``, or None.

    With ``plausible_only`` a box that cannot be a minimap is never returned,
    so the map emblem or scenery does not win while the real border is covered.
    """
    if search_image.size == 0:
        return None
    gray = cv2.cvtColor(search_image, cv2.COLOR_BGR2GRAY)
    mask = cv2.inRange(gray, settings.brightness_min, 255)
    ring = _largest_ring(as_image(mask), settings, plausible_only=plausible_only)
    if ring is not None:
        return ring
    return find_by_sides(as_image(mask) > 0, settings, plausible_only=plausible_only)


def measure(image: Image, settings: FinderSettings = DEFAULT_SETTINGS) -> Box | None:
    """The minimap picture's box on a client image, only if it can be a minimap; else None."""
    border = find_border(search_area(image, settings), settings, plausible_only=True)
    if border is None:
        return None
    return picture_box(border, settings)


# --- the closed ring ----------------------------------------------------------------------


def _largest_ring(mask: Image, settings: FinderSettings, *, plausible_only: bool) -> Box | None:
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)
    contours, hierarchy = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    rows = cast("npt.NDArray[np.int32]", hierarchy)[0]
    best: Box | None = None
    for index, contour in enumerate(cast("Sequence[npt.NDArray[np.int32]]", contours)):
        if int(rows[index][FIRST_CHILD]) == NO_CHILD:
            continue
        box = _ring_box(contour, settings)
        if box is None or (plausible_only and not plausible(box, settings)):
            continue
        if best is None or box.area > best.area:
            best = box
    return best


def _ring_box(contour: npt.NDArray[np.int32], settings: FinderSettings) -> Box | None:
    """The bounding box of an outline that fills it as a border does, else None."""
    x, y, width, height = cv2.boundingRect(contour)
    if width < settings.ring_min_size_px or height < settings.ring_min_size_px:
        return None
    if not settings.ring_aspect_min <= width / height <= settings.ring_aspect_max:
        return None
    if cv2.contourArea(contour) / (width * height) < settings.ring_min_extent:
        return None
    return Box(x, y, x + width, y + height)


# --- the straight sides -------------------------------------------------------------------


def find_by_sides(
    bright: Mask, settings: FinderSettings = DEFAULT_SETTINGS, *, plausible_only: bool = False
) -> Box | None:
    """The largest box whose left and right sides and most of whose top and bottom lines are bright.

    For a border that is not a closed ring because something lies on one of
    its lines. It gives the same outer-edge box as the ring method. Only for
    the docked minimap: the left side is within ``max_left_px``. A side
    covered in its middle, with neither part ``side_min_px`` long, is not found.
    """
    sides = _sides(bright, settings)
    best: Box | None = None
    for left in sides:
        if left[0] > settings.max_left_px:
            break  # sides are in column order: no docked left side further right
        for right in sides:
            box = _box_for(bright, left, right, settings)
            if box is None or (plausible_only and not plausible(box, settings)):
                continue
            if best is None or box.area > best.area:
                best = box
    return best


def _sides(bright: Mask, settings: FinderSettings) -> list[Side]:
    """Every bright column run long enough to be a side, in column order."""
    return [
        (column, top, bottom)
        for column in range(bright.shape[1])
        for top, bottom in _runs(bright[:, column])
        if bottom - top >= settings.side_min_px
    ]


def _box_for(bright: Mask, left: Side, right: Side, settings: FinderSettings) -> Box | None:
    """The box between two sides if they pair up and both lines are there, else None."""
    left_x, left_top, left_bottom = left
    right_x, right_top, right_bottom = right
    if right_x - left_x < settings.min_width_px or abs(left_bottom - right_bottom) > settings.side_align_px:
        return None
    if abs(left_top - right_top) > settings.side_top_slack_px:
        return None
    span = (left_x, right_x)
    top_line = _line_edge(bright, min(left_top, right_top) - 1, -1, span, settings)
    bottom_line = _line_edge(bright, max(left_bottom, right_bottom), 1, span, settings)
    if top_line is None or bottom_line is None:
        return None
    return Box(left_x, top_line, right_x + 1, bottom_line + 1)


def _line_edge(bright: Mask, start: int, step: int, span: tuple[int, int], settings: FinderSettings) -> int | None:
    """The outermost row of the bright line met going from ``start`` by ``step``, or None if none begins in reach.

    The line is the bright rows that begin within ``line_reach_px`` beyond the
    sides' ends, out to the last such row in a row: a bright row further out
    that is not part of the line is not taken.
    """
    row = start
    for _ in range(settings.line_reach_px):
        if _covered(bright, row, span, settings):
            break
        row += step
    else:
        return None
    while _covered(bright, row + step, span, settings):
        row += step
    return row


def _covered(bright: Mask, row: int, span: tuple[int, int], settings: FinderSettings) -> bool:
    if not 0 <= row < bright.shape[0]:
        return False
    return float(bright[row, span[0] : span[1] + 1].mean()) >= settings.line_cover_min


def _runs(line: Mask) -> list[tuple[int, int]]:
    """``(start, end)`` of each run of True in a 1-D mask (end exclusive)."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))
