"""Find the v255 Lie Detector captcha panel by its layout, and follow its strip.

The panel ("Type in what you see ...", an animated distorted-text strip, a 60 s countdown)
is drawn over the map while the bot keeps farming. Unanswered, it moves the character to the
Room of Truth for 3 hours and flags the account (Maple2, 2026-11-29).

Its colours change on every appearance (blue panel and yellow text, green and red, tan and
purple, red and blue; strips yellow-green, dark green, cyan, white) and so does its position
(centre, top-right, right, bottom). The layout does not: a 240x220 panel with the 196x44
strip at (25, 132) (Maple and Maple2 recordings, 2026-11-29). Since 2026-12-09 the panel has
a countdown row on top: its top side lies 23 px higher, everything else is where it was. So
it is found by its two rectangles:

1. A half-resolution edge map matched against the two outlines: the best spots.
2. A full-resolution check of each spot. Borders: the strip's four sides and three of the
   panel's four must be sharp edges along most of their length. Margins: the panel bands
   beside the strip are flat tint (a wall of damage numbers has sharp "borders" everywhere
   but no flat margins). score = 0.7 * borders + 0.3 * flatness. Real panels >= 0.84
   (borders >= 0.94, flatness >= 0.48 with skill effects behind a translucent panel);
   ordinary frames <= 0.69 (400 frames of the two recordings).

Once found, a panel is followed by its strip alone (``strip_score``): the strip's border is
the part of the layout that has never changed.

Ported from the legacy ``src/detection/lie_detector.py``; the parity tests in
``tests/parity/test_lie_detector_parity.py`` hold it to that code. Positions are client
pixels of the frame given: ``PanelAt`` is the top-left of the classic (countdown-less) box.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import cv2
import numpy as np
from numpy.typing import NDArray

from ..captcha.reader import StripBox

PANEL_W, PANEL_H = 240, 220
TALL_PANEL_EXTRA = 23  # px the panel with the countdown row reaches above the classic one
STRIP = (25, 132, 196, 44)  # x, y, w, h inside the panel
INPUT_DY = 20  # click and typing line under the strip ("Please click and enter.")

SEARCH_SCALE = 0.5
OUTLINE_PX = 2
OUTLINE_PAD = 4  # px of blank around the outlines in the half-resolution template
OUTLINE_BLUR = (5, 5)
PANEL_OUTLINE_WEIGHT = 0.5  # the strip border is the more reliable of the two
REFINE_PX = 2  # full-resolution search around the half-resolution hit
# Frame kept around a checked box. With 2 px the border response of a panel edge 1-2 px
# outside the assumed box was cut off at the crop (0.0-0.12 instead of 0.8-1.0), and one spot
# scored 0.29 where the search scored 0.87 on the same frame (Maple 2026-12-09: the solver gave
# up on a live panel).
CHECK_PAD = 4
CANDIDATES = 3  # half-resolution peaks checked at full resolution
NMS_PX = 20  # half-resolution px suppressed around a taken peak
MARGIN = (5, 21)  # px from the panel side: the flat band beside the strip
MARGIN_ROWS_ABOVE = 40  # the band runs from 40 px above the strip to its bottom
EDGE_THRESHOLD = 60  # Sobel magnitude (max over channels) that counts as a border pixel
BORDER_INSET = 3  # skip rounded corners
BORDER_WEIGHT = 0.7  # score = 0.7 * borders + 0.3 * margin flatness
MATCH_THRESHOLD = 0.78  # panel still there (solver tracking): fading-in panels dip to about 0.77-0.79
# A new sighting must clear a higher bar: settled real panels score 0.85 and more, while the
# Laboratory map's window lattice once lined up at 0.80 (Maple, 2026-11-29).
DETECT_THRESHOLD = 0.82
# strip_score while a panel is followed: 0.90-1.00 on every recorded panel frame (old and new
# look, the cursor on the strip included), 0.53 at most at a spot the panel has left.
STRIP_THRESHOLD = 0.75
STRIP_SLACK_PX = 2  # the search lands a pixel or two off the true spot
CONFIRM_CHECKS = 2  # consecutive positive checks before acting
NOT_FOUND = -1.0  # below every score: a suppressed peak, or no spot tried yet

Picture = NDArray[Any]
PanelAt = tuple[int, int]  # the classic panel box's top-left, client pixels
EdgeMap = NDArray[np.float32]


class PanelMatch(NamedTuple):
    """How panel-like the best spot is (0..1) and the panel's top-left there; ``(0.0, None)`` for nothing."""

    score: float
    at: PanelAt | None


def outline_template(scale: float) -> tuple[EdgeMap, int]:
    """Blurred outlines of the panel and the strip at ``scale`` (float32), and the blank kept around them."""
    pad = OUTLINE_PAD
    w, h = int(PANEL_W * scale), int(PANEL_H * scale)
    sx, sy, sw, sh = (int(v * scale) for v in STRIP)
    template = np.zeros((h + 2 * pad, w + 2 * pad), np.float32)
    cv2.rectangle(template, (pad, pad), (pad + w - 1, pad + h - 1), PANEL_OUTLINE_WEIGHT, OUTLINE_PX)
    cv2.rectangle(template, (pad + sx, pad + sy), (pad + sx + sw - 1, pad + sy + sh - 1), 1.0, OUTLINE_PX)
    return np.asarray(cv2.GaussianBlur(template, OUTLINE_BLUR, 0), np.float32), pad


class PanelFinder:
    """Finds the panel anywhere in a frame. Holds the outline template, made once; safe to share between threads."""

    def __init__(self) -> None:
        self._template, self._pad = outline_template(SEARCH_SCALE)

    def find(self, frame: Picture) -> PanelMatch:
        """The most panel-like spot of ``frame`` (BGR): its score and top-left, or ``(0.0, None)``."""
        best: float = 0.0
        best_at: PanelAt | None = None
        for candidate in self.candidates(frame):
            score, at = best_near(frame, candidate, REFINE_PX)
            if score > best:
                best, best_at = score, at
        return PanelMatch(best, best_at)

    def candidates(self, frame: Picture) -> list[PanelAt]:
        """Up to ``CANDIDATES`` panel top-lefts from the half-resolution outline match."""
        small = cv2.resize(frame, None, fx=SEARCH_SCALE, fy=SEARCH_SCALE, interpolation=cv2.INTER_AREA)
        edges = _edge_magnitude(small)
        if edges.shape[0] < self._template.shape[0] or edges.shape[1] < self._template.shape[1] or not edges.any():
            return []
        result = cv2.matchTemplate(edges, self._template, cv2.TM_CCOEFF_NORMED)
        found: list[PanelAt] = []
        for _ in range(CANDIDATES):
            _, _, _, (x, y) = cv2.minMaxLoc(result)
            found.append((int((x + self._pad) / SEARCH_SCALE), int((y + self._pad) / SEARCH_SCALE)))
            result[max(0, y - NMS_PX) : y + NMS_PX + 1, max(0, x - NMS_PX) : x + NMS_PX + 1] = NOT_FOUND
        return found


class PanelDetector:
    """Confirms a panel over ``confirm`` consecutive checks; says so once per appearance.

    ``last_score`` and ``last_at`` are the latest check's (``last_at`` None when nothing was found).
    """

    def __init__(self, finder: PanelFinder, threshold: float = DETECT_THRESHOLD, confirm: int = CONFIRM_CHECKS) -> None:
        self._finder = finder
        self._threshold = threshold
        self._confirm = confirm
        self._hits = 0
        self._fired = False
        self.last_score: float = 0.0
        self.last_at: PanelAt | None = None

    @property
    def showing(self) -> bool:
        """True from the confirmation of a panel until a check finds none."""
        return self._fired

    def present(self, frame: Picture, at: PanelAt | None = None) -> bool:
        """One check: True when a panel is on ``frame`` (at ``at`` if given)."""
        if at is not None:
            return layout_score(frame, at) >= self._threshold
        return self._finder.find(frame).score >= self._threshold

    def update(self, frame: Picture) -> bool:
        """Look at one frame; True exactly once when the panel is confirmed."""
        self.last_score, self.last_at = self._finder.find(frame)
        if self.last_score < self._threshold:
            self._hits = 0
            self._fired = False  # the panel is gone: the next one is said again
            return False
        self._hits += 1
        if self._hits < self._confirm or self._fired:
            return False
        self._fired = True
        return True


def layout_score(frame: Picture, at: PanelAt) -> float:
    """How well the panel layout sits at ``at``: 0..1."""
    return best_near(frame, at, 0).score


def best_near(frame: Picture, at: PanelAt, radius: int) -> PanelMatch:
    """The best score and top-left within ``radius`` px of ``at``; the edges are computed once.

    ``(0.0, None)`` when the box and its frame of ``CHECK_PAD`` px (or ``radius + 2``) do not fit in ``frame``.
    """
    x, y = at
    height, width = frame.shape[:2]
    pad = max(radius + 2, CHECK_PAD)
    x0, y0 = x - pad, y - pad
    if x0 < 0 or y0 < 0 or x + PANEL_W + pad > width or y + PANEL_H + pad > height:
        return PanelMatch(0.0, None)
    above = min(y0, TALL_PANEL_EXTRA)  # rows kept above the box, for the taller panel's top side
    tall = above >= TALL_PANEL_EXTRA - pad + radius + 1  # ...enough of them for every spot tried
    gx, gy = _directional_edges(frame[y0 - above : y + PANEL_H + pad, x0 : x + PANEL_W + pad])
    best, best_at = NOT_FOUND, (pad, pad + above)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            border = _borders(gx, gy, (pad + dx, pad + above + dy), tall=tall)
            if border > best:
                best, best_at = border, (pad + dx, pad + above + dy)
    flat = _margin_flatness(gx, gy, best_at)
    score = BORDER_WEIGHT * best + (1 - BORDER_WEIGHT) * flat
    return PanelMatch(score, (x0 + best_at[0], y0 - above + best_at[1]))


def strip_score(frame: Picture, at: PanelAt) -> float:
    """How well the strip of a panel at ``at`` shows, 0..1 (the layout score less the outer box).

    The check for a panel that is being read. The outer box changed with the countdown row;
    the strip's border and the flat margins beside it never have (the margins keep a wall of
    damage numbers, sharp edges everywhere, from passing for a strip). The best spot within
    ``STRIP_SLACK_PX`` counts. 0.0 when the strip and its margins do not fit in ``frame``.
    """
    x, y = at
    sx, sy, sw, sh = STRIP
    pad = CHECK_PAD + STRIP_SLACK_PX
    top = y + sy - MARGIN_ROWS_ABOVE - pad  # the margins start above the strip
    height, width = frame.shape[:2]
    if x - pad < 0 or top < 0 or x + PANEL_W + pad > width or y + sy + sh + pad > height:
        return 0.0
    gx, gy = _directional_edges(frame[top : y + sy + sh + pad, x - pad : x + PANEL_W + pad])
    origin_y = pad - (sy - MARGIN_ROWS_ABOVE)  # the panel's top-left row in the crop (above it)
    slack = range(-STRIP_SLACK_PX, STRIP_SLACK_PX + 1)
    best, best_at = NOT_FOUND, (pad, origin_y)
    for dy in slack:
        for dx in slack:
            border = min(_sides(gx, gy, (pad + dx + sx, origin_y + dy + sy, sw, sh)))
            if border > best:
                best, best_at = border, (pad + dx, origin_y + dy)
    flat = _margin_flatness(gx, gy, best_at)
    return BORDER_WEIGHT * best + (1 - BORDER_WEIGHT) * flat


def strip_box(at: PanelAt) -> StripBox:
    """``(x, y, w, h)`` of the captcha strip of a panel at ``at``."""
    sx, sy, sw, sh = STRIP
    return at[0] + sx, at[1] + sy, sw, sh


def input_point(at: PanelAt) -> tuple[int, int]:
    """The point to click to focus the answer box under the strip of a panel at ``at``."""
    x, y, w, h = strip_box(at)
    return x + w // 2, y + h + INPUT_DY


def _edge_magnitude(bgr: Picture) -> EdgeMap:
    gx = cv2.convertScaleAbs(cv2.Sobel(bgr, cv2.CV_16S, 1, 0))
    gy = cv2.convertScaleAbs(cv2.Sobel(bgr, cv2.CV_16S, 0, 1))
    return np.asarray(cv2.max(gx, gy)).max(axis=2).astype(np.float32)


def _directional_edges(bgr: Picture) -> tuple[EdgeMap, EdgeMap]:
    blurred = np.asarray(cv2.GaussianBlur(bgr, (3, 3), 0)).astype(np.float32)
    gx = np.abs(np.asarray(cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3))).max(axis=2)
    gy = np.abs(np.asarray(cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3))).max(axis=2)
    return gx, gy


def _sides(gx: EdgeMap, gy: EdgeMap, box: tuple[int, int, int, int]) -> list[float]:
    """The share of each side (top, bottom, left, right) of ``box`` that is a sharp edge."""
    x, y, w, h = box
    i = BORDER_INSET
    top = gy[y - 1 : y + 2, x + i : x + w - i].max(axis=0)
    bottom = gy[y + h - 2 : y + h + 1, x + i : x + w - i].max(axis=0)
    left = gx[y + i : y + h - i, x - 1 : x + 2].max(axis=1)
    right = gx[y + i : y + h - i, x + w - 2 : x + w + 1].max(axis=1)
    return [float((side > EDGE_THRESHOLD).mean()) for side in (top, bottom, left, right)]


def _margin_flatness(gx: EdgeMap, gy: EdgeMap, at: tuple[int, int]) -> float:
    """1 - the edge density of the panel margins beside the strip (flat tint on a real panel)."""
    x, y = at
    _sx, sy, _sw, sh = STRIP
    m0, m1 = MARGIN
    rows = slice(y + sy - MARGIN_ROWS_ABOVE, y + sy + sh)
    left = np.maximum(gx[rows, x + m0 : x + m1], gy[rows, x + m0 : x + m1])
    right = np.maximum(gx[rows, x + PANEL_W - m1 : x + PANEL_W - m0], gy[rows, x + PANEL_W - m1 : x + PANEL_W - m0])
    busy = np.mean([float((band > EDGE_THRESHOLD).mean()) for band in (left, right)])
    return np.float64(1.0 - busy)  # numpy's float, as legacy: round() on it is numpy's


def _borders(gx: EdgeMap, gy: EdgeMap, at: tuple[int, int], *, tall: bool) -> float:
    """The strip's weakest side and the panel's second weakest (one may sit on a same-colour scene).

    ``tall``: the edge maps reach ``TALL_PANEL_EXTRA`` px above the box, so the panel's top
    side may be the classic one or the taller panel's.
    """
    x, y = at
    sx, sy, sw, sh = STRIP
    strip = _sides(gx, gy, (x + sx, y + sy, sw, sh))
    panel = _sides(gx, gy, (x, y, PANEL_W, PANEL_H))
    if tall:
        panel[0] = max(panel[0], _top_side(gy, (x, y - TALL_PANEL_EXTRA), PANEL_W))
    return min(min(strip), sorted(panel)[1])


def _top_side(gy: EdgeMap, at: tuple[int, int], w: int) -> float:
    """The share of the row at ``at``, ``w`` px long, that is a sharp horizontal edge."""
    x, y = at
    i = BORDER_INSET
    top = gy[y - 1 : y + 2, x + i : x + w - i].max(axis=0)
    return float((top > EDGE_THRESHOLD).mean())
