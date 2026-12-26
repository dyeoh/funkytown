"""Find the Lie Detector's two minigame windows by their title, and say when one is up.

* **Violetta** (UIWindow7.img/lieDetector and lieDetectorStandBy): find the made-up Violetta
  among four, after a 15 s standby.
* **Figure tracking** (UIWindow8.img/figureTrackingLieDetector): keep the mouse on a moving
  shape that fades out, after a standby window.

Every one of their windows has a "LIE DETECTOR" title drawn into its sprite (yellow, on an
opaque or nearly opaque bar), one style for each family. The titles are matched on a picture of
the yellow text alone, so what is behind the window does not matter. Measured 2026-11-30: the
game's sprites pasted over 30 farming frames each scored 0.917 or more; a user's screenshot of
the figure standby window (slightly scaled and soft) 0.66 to 0.74; 269 ordinary frames 0.51 at
most.

Ported from the legacy ``src/detection/lie_detector_variants.py`` and held to it by
``tests/parity/test_watchers_parity.py``. The titles are the caller's, from the asset registry.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any, NamedTuple

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]
TextMask = NDArray[np.float32]
Point = tuple[int, int]

THRESHOLD = 0.62
CONFIRM_CHECKS = 2
# One check this good is enough (real windows: 0.998). Every half second saved goes to the
# solver's lock-on, which came 1 s before play on Maple, 2026-12-09.
SURE = 0.95
YELLOW_HUE = (18, 40)  # OpenCV's HSV ranges
YELLOW_SATURATION = 110
YELLOW_VALUE = 150
COLOURS = 3  # of a sprite's channels: the fourth is its alpha


class Minigame(StrEnum):
    """The two families of windows. The first of two titles that score the same is the one found."""

    VIOLETTA = "violetta"
    FIGURE = "figure"


class WindowPlace(NamedTuple):
    """Where a family's title lies in its window, and how large the window is, in client pixels."""

    title_x: int
    title_y: int
    width: int
    height: int


WINDOWS = MappingProxyType(
    {
        Minigame.FIGURE: WindowPlace(8, 9, 768, 599),  # UIWindow8.img/figureTrackingLieDetector/game/backgrnd
        Minigame.VIOLETTA: WindowPlace(182, 5, 441, 318),  # UIWindow7.img/lieDetector/back1
    }
)


class TitleMatch(NamedTuple):
    """The best title on a frame: its score, whose it is and its top-left; ``(0.0, None, None)`` for nothing."""

    score: float
    family: Minigame | None
    at: Point | None


NOTHING = TitleMatch(0.0, None, None)  # module-state: an immutable tuple


def yellow_mask(bgr: Picture) -> NDArray[np.uint8]:
    """255 where a pixel is the title's yellow, else 0."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    yellow = (hue >= YELLOW_HUE[0]) & (hue <= YELLOW_HUE[1])
    return ((yellow & (saturation >= YELLOW_SATURATION) & (value >= YELLOW_VALUE)) * 255).astype(np.uint8)


def window_box(family: Minigame, title_at: Point, frame: Picture) -> tuple[int, int, int, int]:
    """``(x, y, width, height)`` of the window whose title is at ``title_at``, as much of it as ``frame`` holds."""
    place = WINDOWS[family]
    left, top = max(0, title_at[0] - place.title_x), max(0, title_at[1] - place.title_y)
    return left, top, min(place.width, frame.shape[1] - left), min(place.height, frame.shape[0] - top)


class TitleFinder:
    """Finds the best title on a frame. ``titles``: the title pictures as stored (BGR or BGRA)."""

    def __init__(self, titles: Mapping[Minigame, Picture]) -> None:
        self._titles: dict[Minigame, TextMask] = {
            family: yellow_mask(np.ascontiguousarray(titles[family][..., :COLOURS])).astype(np.float32)
            for family in Minigame
            if family in titles
        }

    def size(self, family: Minigame) -> tuple[int, int]:
        """``(width, height)`` of a family's title."""
        height, width = self._titles[family].shape[:2]
        return width, height

    def find(self, frame: Picture) -> TitleMatch:
        """The best "LIE DETECTOR" title on ``frame`` (BGR), whatever its score."""
        mask = yellow_mask(frame).astype(np.float32)
        best = NOTHING
        for family, title in self._titles.items():
            if mask.shape[0] < title.shape[0] or mask.shape[1] < title.shape[1]:
                continue
            result = np.asarray(cv2.matchTemplate(mask, title, cv2.TM_CCOEFF_NORMED))
            result[~np.isfinite(result)] = 0
            _, score, _, (x, y) = cv2.minMaxLoc(result)
            if score > best.score:
                best = TitleMatch(float(score), family, (x, y))
        return best


class MinigameDetector:
    """Confirms a window over ``confirm`` checks in a row, or one of ``SURE``; says so once per appearance.

    ``last`` is the latest check's match. ``showing`` stays True from the confirmation until a
    check finds no title.
    """

    def __init__(self, finder: TitleFinder, threshold: float = THRESHOLD, confirm: int = CONFIRM_CHECKS) -> None:
        self._finder = finder
        self._threshold = threshold
        self._confirm = confirm
        self._hits = 0
        self.showing = False
        self.last = NOTHING

    def update(self, frame: Picture) -> Minigame | None:
        """Look at one frame; the family exactly once when its window is confirmed, else None."""
        self.last = self._finder.find(frame)
        if self.last.score < self._threshold:
            self._hits = 0
            self.showing = False
            return None
        self._hits += 1
        confirmed = self._hits >= self._confirm or self.last.score >= SURE
        if not confirmed or self.showing:
            return None
        self.showing = True
        return self.last.family
