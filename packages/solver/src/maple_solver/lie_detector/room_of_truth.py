"""Recognise the Room of Truth: the jail a failed or missed Lie Detector sends the character to.

The map is dark (0.9 of the frame and more below grey 40) with a "Time Remaining" board fixed at
the top centre: its pink label sits at (612, 140) of the 1366x768 client on both Maple and
Maple2 (2026-11-30) and matches across them at 0.99; ordinary frames score 0.52 at most. "Time
Remaining" boards exist elsewhere (party quests, bosses), so the dark scene is required too.

Ported from the legacy ``src/detection/room_of_truth.py`` and held to it by
``tests/parity/test_watchers_parity.py``. The label is the caller's, from the asset registry.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]
Point = tuple[int, int]

LABEL_AT = (612, 140)  # the label's top-left in the 1366x768 client
SEARCH_PAD = 40  # px searched around it
LABEL_THRESHOLD = 0.85
DARK_GREY = 40
DARK_SHARE = 0.7  # the jail about 0.92, farming maps 0.31 at most
SAMPLE_EVERY = 4  # the darkness is measured on every 4th pixel of every 4th row
CONFIRM_CHECKS = 3
GONE_CHECKS = 120  # misses in a row before a new stay can be said (about 60 s at 2 checks a second)


def label_score(frame: Picture, label: Picture) -> float:
    """The best match of the "Time Remaining" ``label`` around its fixed place; 0 where it does not fit."""
    return find_label(frame, label)[0]


def find_label(frame: Picture, label: Picture) -> tuple[float, Point | None]:
    """The label's best match around its fixed place and its top-left there; ``(0.0, None)`` where it does not fit."""
    x, y = LABEL_AT
    height, width = label.shape[:2]
    region = frame[
        max(0, y - SEARCH_PAD) : y + height + SEARCH_PAD,
        max(0, x - SEARCH_PAD) : x + width + SEARCH_PAD,
    ]
    if region.shape[0] < height or region.shape[1] < width:
        return 0.0, None
    result = np.asarray(cv2.matchTemplate(region, label, cv2.TM_CCOEFF_NORMED))
    result[~np.isfinite(result)] = 0
    _, score, _, (left, top) = cv2.minMaxLoc(result)
    return float(score), (max(0, x - SEARCH_PAD) + left, max(0, y - SEARCH_PAD) + top)


def dark_share(frame: Picture) -> float:
    """The share of the frame darker than ``DARK_GREY``."""
    grey = np.asarray(cv2.cvtColor(frame[::SAMPLE_EVERY, ::SAMPLE_EVERY], cv2.COLOR_BGR2GRAY))
    return float((grey < DARK_GREY).mean())


class RoomOfTruthDetector:
    """Says once per stay that this is the jail: after ``confirm`` hits in a row, again only after ``gone`` misses.

    ``last_score`` and ``last_at`` are the label's score and place at the latest check. ``showing`` is True while a stay
    that was said goes on: the latest check was a hit too.
    """

    def __init__(self, label: Picture, confirm: int = CONFIRM_CHECKS, gone: int = GONE_CHECKS) -> None:
        self._label = label
        self._confirm = confirm
        self._gone = gone
        self._hits = 0
        self._misses = 0
        self._fired = False
        self.last_score = 0.0
        self.last_at: Point | None = None

    @property
    def showing(self) -> bool:
        """True while the jail that was said is on screen."""
        return self._fired and self._hits > 0

    def update(self, frame: Picture) -> bool:
        """Look at one frame (BGR); True exactly once when the stay is confirmed."""
        self.last_score, self.last_at = find_label(frame, self._label)
        if self.last_score < LABEL_THRESHOLD or dark_share(frame) < DARK_SHARE:
            self._hits = 0
            self._misses += 1
            if self._misses >= self._gone:
                self._fired = False
            return False
        self._misses = 0
        self._hits += 1
        if self._hits < self._confirm or self._fired:
            return False
        self._fired = True
        return True
