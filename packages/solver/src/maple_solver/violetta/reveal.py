"""Which slot is the made-up Violetta's before the shuffles start.

Two cues, added up over frames:

* the orange arrow of the emphasis ring (gameEffect/emphasis) above her: real KMS footage
  234-355 orange px over her slot against 0-49 elsewhere, and a cursor over her face does not
  hide it;
* her face: masked match of the made-up sprite (npcSpecial) minus the plain one (simulator
  +0.003 vs -0.019; a cursor over the face can flip it).

The arrow decides when it clearly dominates, the face otherwise. The sprites are the caller's.
"""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

from .stage import SLOTS
from .window import Picture

REVEAL_STRIP = (120, 260)  # rows searched for the made-up / plain faces
REVEAL_HALF = 65  # px either side of a slot
ARROW_ROWS = (80, 135)  # where the emphasis ring's orange arrow is drawn above a figure
ARROW_HALF = 40
ARROW_DOMINANCE = 2.5  # the arrow decides when its slot has this many times the next one's
ORANGE_HUE = (5, 20)  # OpenCV's HSV ranges
ORANGE_SATURATION = 150
ORANGE_VALUE = 150
NO_FIT = -1.0  # the score of a sprite larger than the region


def masked_score(region: Picture, sprite: Picture) -> float:
    """Best masked ``TM_CCORR_NORMED`` of ``sprite`` (BGRA) in ``region`` (``NO_FIT`` if it does not fit)."""
    template = np.ascontiguousarray(sprite[..., :3])
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
        return NO_FIT
    mask = cv2.merge([sprite[..., 3]] * 3)
    result = cv2.matchTemplate(region, template, cv2.TM_CCORR_NORMED, mask=mask)
    result[~np.isfinite(result)] = 0
    return float(result.max())


class RevealReader:
    """Adds up both cues over the frames of the reveal; ``slot`` is what they say so far."""

    def __init__(self, special: Picture, plain: Picture, strip: tuple[int, int] = REVEAL_STRIP) -> None:
        self.special = special
        self.plain = plain
        self.strip = strip
        self.totals = np.zeros(SLOTS)  # per slot: the made-up face's score minus the plain one's
        self.arrow = np.zeros(SLOTS)  # per slot: orange pixels
        self.frames = 0

    def update(self, window: Picture, slot_xs: Sequence[float]) -> None:
        """Add one window crop, the slots' centres at ``slot_xs``."""
        y0, y1 = self.strip
        if len(slot_xs) != SLOTS:
            return
        a0, a1 = ARROW_ROWS
        hsv = cv2.cvtColor(window[a0:a1], cv2.COLOR_BGR2HSV)
        hue, saturation, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        orange = (hue >= ORANGE_HUE[0]) & (hue <= ORANGE_HUE[1])
        orange = orange & (saturation >= ORANGE_SATURATION) & (value >= ORANGE_VALUE)
        for i, x in enumerate(slot_xs):
            region = window[y0:y1, max(0, int(x) - REVEAL_HALF) : int(x) + REVEAL_HALF]
            self.totals[i] += masked_score(region, self.special) - masked_score(region, self.plain)
            self.arrow[i] += float(orange[:, max(0, int(x) - ARROW_HALF) : int(x) + ARROW_HALF].sum())
        self.frames += 1

    def slot(self) -> int | None:
        """The slot read so far, or None before any frame."""
        if self.frames == 0:
            return None
        order = np.argsort(self.arrow)[::-1]
        if self.arrow[order[0]] >= ARROW_DOMINANCE * max(self.arrow[order[1]], 1.0):
            return int(order[0])
        return int(np.argmax(self.totals))
