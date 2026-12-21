"""The entry notice in one frame: where its text matches best, at a tilt, and whether every text line is there.

MapleSEA, 2026-12-01: before the Lie Detector itself, a translucent blob (green or pink,
sometimes two-toned) moves around the screen for 60 s with "<countdown> / Lie Detector Test /
Activated / To enter, first / Click N times", each letter in a random colour. It has to be
clicked N times (one click at a time; the whole box is clickable), or the character goes to
the Room of Truth.

It is found by its letters (``strokes``): the template of the four text lines is matched on
the frame's stroke picture at ``WORK_SCALE`` (``NoticeMatcher.score_frame``). Measured on
2026-12-01 (half scale, ~4 ms a frame, then on the edge picture): 12 notice frames scored
0.69-0.86, including under the game menu and heavy skill effects; 60+ other frames (farming
effects, the jail, the other minigames) at most 0.43.

Maple2, 2026-12-09: a notice drawn turned ~12 degrees clockwise, dim grey text on a blob of
wavy stripes; upright it scored 0.39 and was missed. So the frame is also checked turned back
by a few degrees (``TILTS``). Turning the full-size frame and then matching as usual scored
that notice 0.50-0.71 (13 frames) against at most 0.48 for 153 frames without one; turned
templates (0.38-0.55) and lower edge thresholds were worse (``turned_back``).

Maple 2026-12-18 and Maple2 2026-12-20 (Sunken Ruins 3): an elite boss's banner ("Leader of
the Abyss: The darkness of the abyss will consume you...") under a green rune message scored
0.58-0.60 upright, two checks in a row, and was taken for a notice; nothing was clicked, the
bot stood still for a second. Turned by a degree it scored 0.54-0.57, so the turned check
would have let it in as well. Of the notice's four text lines it had 0.21 at most (0.00 in
most frames): two lines of text match two of the four. So a sighting confirms the notice only
with something of every line (``CONFIRM_LINES``, ``NoticeMatcher.lines_present``). The 414
sightings of the eleven recorded notices that score enough to confirm (lossless crops,
upright and turned) have 0.37 and more; the 124 near misses kept of that banner and of the
buff bar's row 0.11 at most. The game menu has all four lines (0.64-0.77) and still needs its
own check (the notifier's).

JPEG frames score about 0.1 lower than the capture's own: recordings and screenshots
understate it.

The detector and the tracker see the matcher through ``NoticeLook``: ``NoticeMatcher`` is
one, and the legacy adapter gives its module functions as another, so a test that replaces
one of them is heard as it was by legacy.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from .strokes import COLOUR_NDIM, EDGE_MIN, Picture, edge_map, square_kernel, stroke_map

Point = tuple[int, int]
Box = tuple[int, int, int, int]  # x, y, w, h in frame px
Matrix = NDArray[Any]  # a 2 x 3 affine matrix
Band = tuple[int, int]  # rows top (inclusive) to bottom (exclusive) of one text line in the half-size template

WORK_SCALE = 0.5  # matched on half-size frames
MIN_SCORE = 0.58  # TM_CCOEFF_NORMED; notice >= 0.69, everything else <= 0.43
# A notice may be drawn turned. Tilts are degrees clockwise on screen; the score falls ~0.05
# per 2 degrees off, so 3 degree steps lose at most ~0.04.
TILT_STEP, TILT_MAX = 3, 18
TILTS = tuple(tilt for tilt in range(-TILT_MAX, TILT_MAX + 1, TILT_STEP) if tilt)
TILT_FINE = 2  # degrees either side of a tilt that is being followed
TILTED_MIN = 0.52  # a tilted sighting (its text is dimmer than the upright looks')
TILTED_HOLD = 0.49  # a turned notice already confirmed, at its tilt: effects over it must not lose it
SAME_PLACE_PX = 30
# A sighting that confirms the notice, upright or turned, has this share of every text line:
# notices 0.37 and more, a boss banner with a rune message over it 0.21 at most.
CONFIRM_LINES = 0.3
LINE_GAP_ROWS = 2  # template rows without an edge inside one text line
NOTICE_PAD = (90, 90, 90, 60)  # px left, top, right, bottom of the text block: the countdown and the blob
NO_SCORE = 0.0
UPRIGHT = 0.0


@dataclass
class Sighting:
    """One sighting: the text block's box (x, y, w, h) in frame px, its centre, the score.

    ``angle``: degrees the notice is turned clockwise; the box is then upright around the
    centre. The legacy ``Starburst``, field for field.
    """

    score: float
    box: Box
    centre: Point
    angle: float = UPRIGHT


class TemplateMissingError(Exception):
    """A sighting was asked of a matcher that has no template (nothing it matched can have a place)."""


class NoticeLook(Protocol):
    """What the detector and the tracker need of a matcher; ``NoticeMatcher`` is one."""

    def score_frame(self, frame: Picture | None) -> tuple[float, Point | None]:
        """(best score, top-left of the text block in frame px) for the whole frame."""
        ...

    def sighting(self, score: float, top_left: Point, tilt: float = UPRIGHT, back: Matrix | None = None) -> Sighting:
        """The sighting for a match at ``top_left``; ``back`` maps a turned frame's px to the real frame's."""
        ...

    def best_match(self, frame: Picture | None, tilt: float = UPRIGHT) -> Sighting | None:
        """Where ``frame`` looks most like the notice at ``tilt``, whatever the score."""
        ...

    def lines_present(self, frame: Picture | None, found: Sighting | None) -> float:
        """The smallest share, over the notice's text lines, of a line's template edges present at ``found``."""
        ...


def line_bands(small: Picture | None) -> list[Band]:
    """Row ranges (half-scale template rows) of the template's text lines; none without a template."""
    bands: list[list[int]] = []
    if small is None:
        return []
    for row in np.nonzero((small > 0).any(axis=1))[0]:
        if bands and row - bands[-1][1] <= LINE_GAP_ROWS:
            bands[-1][1] = int(row) + 1
        else:
            bands.append([int(row), int(row) + 1])
    return [(top, bottom) for top, bottom in bands]


def turned_back(frame: Picture, tilt: float) -> tuple[Picture, Matrix]:
    """(``frame`` turned so a notice tilted ``tilt`` degrees clockwise stands upright, the matrix back to its px).

    The full-size colour frame is turned, before any edge is taken: turning the half-size
    frame or the template scored the same notice 0.1 lower. The border repeats the frame's
    edge pixels, so it adds no edges of its own.
    """
    height, width = frame.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), tilt, 1.0)  # counter-clockwise by tilt
    turned = cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return turned, cv2.invertAffineTransform(matrix)


class NoticeMatcher:
    """The text template, at full size and at ``WORK_SCALE``, with its text lines; matches frames against it.

    ``template`` is the grey text-edge picture (``detection/lie_detector/starburst_text_edges.png``,
    as the caller loads it) or None: then nothing is ever matched. Safe to share between threads.
    """

    def __init__(self, template: Picture | None) -> None:
        self.full = template
        self.small: Picture | None = None
        if template is not None:
            self.small = cv2.resize(template, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
        self.bands = line_bands(self.small)

    def score_frame(self, frame: Picture | None) -> tuple[float, Point | None]:
        """(best score, top-left of the text block in frame px) for the whole frame; ``(0.0, None)`` for nothing."""
        small_tpl = self.small
        if small_tpl is None or frame is None or frame.ndim != COLOUR_NDIM:
            return NO_SCORE, None
        small = cv2.resize(frame, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
        if small.shape[0] < small_tpl.shape[0] or small.shape[1] < small_tpl.shape[1]:
            return NO_SCORE, None
        result = np.asarray(cv2.matchTemplate(stroke_map(small), small_tpl, cv2.TM_CCOEFF_NORMED))
        result[~np.isfinite(result)] = 0
        _, best, _, loc = cv2.minMaxLoc(result)
        return float(best), (round(loc[0] / WORK_SCALE), round(loc[1] / WORK_SCALE))

    def sighting(self, score: float, top_left: Point, tilt: float = UPRIGHT, back: Matrix | None = None) -> Sighting:
        """The sighting for a match at ``top_left``; ``back`` maps a turned frame's px to the real frame's."""
        if self.full is None:
            raise TemplateMissingError("no template: score_frame never gives a place")
        h, w = self.full.shape[:2]
        x, y = top_left
        if back is None:
            return Sighting(score=score, box=(x, y, w, h), centre=(x + w // 2, y + h // 2))
        centre_x, centre_y = back @ np.array([x + w / 2, y + h / 2, 1.0])
        centre = (round(float(centre_x)), round(float(centre_y)))
        return Sighting(
            score=score, box=(centre[0] - w // 2, centre[1] - h // 2, w, h), centre=centre, angle=float(tilt)
        )

    def best_match(self, frame: Picture | None, tilt: float = UPRIGHT) -> Sighting | None:
        """Where ``frame`` looks most like the notice, whatever the score (None if nothing can be matched)."""
        return match_at_tilt(self, frame, tilt)

    def lines_present(self, frame: Picture | None, found: Sighting | None) -> float:
        """The smallest share, over the notice's text lines, of a line's template edges present at ``found``.

        A match of part of the text (one line of some other text) has lines with nothing; the
        notice has something of every line, also when its score is low. 0.0 when it cannot be
        measured (no template, no frame, no sighting, or the box over the frame's edge).
        """
        small_tpl = self.small
        if small_tpl is None or frame is None or found is None:
            return NO_SCORE
        centre = np.array([found.centre[0], found.centre[1], 1.0])
        if found.angle:
            frame, back = turned_back(frame, found.angle)
            centre = np.append(cv2.invertAffineTransform(back) @ centre, 1.0)
        small = cv2.resize(frame, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
        edges = cv2.dilate((edge_map(small) > EDGE_MIN).astype(np.uint8), square_kernel())
        height, width = small_tpl.shape
        x = round(float(centre[0]) * WORK_SCALE - width / 2)
        y = round(float(centre[1]) * WORK_SCALE - height / 2)
        box = edges[max(0, y) : y + height, max(0, x) : x + width]
        if x < 0 or y < 0 or box.shape != small_tpl.shape:
            return NO_SCORE
        shares = [float(box[top:bottom][small_tpl[top:bottom] > 0].mean()) for top, bottom in self.bands]
        return min(shares) if shares else NO_SCORE


def match_at_tilt(look: NoticeLook, frame: Picture | None, tilt: float = UPRIGHT) -> Sighting | None:
    """Where ``frame`` looks most like the notice, whatever the score (None if nothing can be matched).

    ``tilt``: degrees clockwise the notice is taken to be turned. The frame is turned back by as
    much first; the sighting's centre is in ``frame``'s px. Scored by ``look.score_frame``.
    """
    if not tilt:
        score, top_left = look.score_frame(frame)
        return None if top_left is None else look.sighting(score, top_left)
    if frame is None or frame.ndim != COLOUR_NDIM:
        return None
    turned, back = turned_back(frame, tilt)
    score, top_left = look.score_frame(turned)
    return None if top_left is None else look.sighting(score, top_left, tilt, back)


def min_score(tilt: float) -> float:
    """The score a sighting at ``tilt`` needs to count as the notice."""
    return TILTED_MIN if tilt else MIN_SCORE


def is_notice(found: Sighting | None) -> bool:
    """True when the match ``found`` (or None) scores as the notice at its tilt."""
    return found is not None and found.score >= min_score(found.angle)


def still_notice(found: Sighting | None) -> bool:
    """``is_notice`` for a notice already confirmed at this tilt: a turned one holds from ``TILTED_HOLD``."""
    if found is None:
        return False
    return found.score >= (TILTED_HOLD if found.angle else MIN_SCORE)


def has_every_line(look: NoticeLook, frame: Picture | None, found: Sighting | None) -> bool:
    """True when the match ``found`` in ``frame`` shows enough of each of the notice's text lines to confirm it."""
    return look.lines_present(frame, found) >= CONFIRM_LINES


def same_place(a: Sighting, b: Sighting) -> bool:
    """True when two sightings' centres are within ``SAME_PLACE_PX`` of each other."""
    return abs(a.centre[0] - b.centre[0]) <= SAME_PLACE_PX and abs(a.centre[1] - b.centre[1]) <= SAME_PLACE_PX


def best_of(look: NoticeLook, frame: Picture | None, tilts: Iterable[float]) -> Sighting | None:
    """The match over ``tilts`` that clears its bar by the most (or falls short by the least); None if none."""
    best = None
    for tilt in tilts:
        found = look.best_match(frame, tilt)
        if found is None:
            continue
        if best is None or found.score - min_score(found.angle) > best.score - min_score(best.angle):
            best = found
    return best


def tilts_near(tilt: float) -> tuple[float, ...]:
    """The tilts to check for a notice last seen at ``tilt``: itself, and ``TILT_FINE`` either side when turned."""
    if not tilt:
        return (UPRIGHT,)
    return (tilt, tilt - TILT_FINE, tilt + TILT_FINE)


def find_notice(look: NoticeLook, frame: Picture | None, bar: float = MIN_SCORE) -> Sighting | None:
    """The upright notice in ``frame`` scoring ``bar`` or more, or None. Its centre is the click target."""
    best = look.best_match(frame)
    if best is None or best.score < bar:
        return None
    return best


def notice_crop(frame: Picture, box: Box) -> tuple[Picture, Point]:
    """(copy of ``frame`` around the text block ``box`` with ``NOTICE_PAD``, its top-left in frame px)."""
    x, y, w, h = box
    left, top, right, bottom = NOTICE_PAD
    x0, y0 = max(0, x - left), max(0, y - top)
    return frame[y0 : y + h + bottom, x0 : x + w + right].copy(), (x0, y0)
