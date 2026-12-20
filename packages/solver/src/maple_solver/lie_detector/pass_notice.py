"""Find the notice that ends a passed Lie Detector, and its OK button.

The notice reads "You have successfully passed the Lie Detector test" over an OK button. It
ends every Lie Detector: the text captcha and the minigames (Violetta on Maple 2026-12-09).
It is known by its text line: 1.000 on the real notice, 0.49 at most on 62 frames without it
(both VMs, 2026-12-08 to 2026-12-14). The same popup and button carry other messages, which
are not a pass. The OK button under the line only gives the place to click. It cannot be what
decides: the mouse cursor resting on it lowers its match from 0.998 to 0.974 (Maple
2026-12-14: the notice went unseen at the old 0.98 limit and a passed test was counted as
failed) and, lying across its middle, to 0.88. When the cursor hides it, the button is taken
to be where the text line puts it.

The pictures are the caller's: the text line (a screenshot template, BGR) and the game's OK
button sprites (BGRA), as the asset registry serves them. Ported from the legacy
``src/game/lie_detector.py``; the parity tests in ``tests/parity/test_lie_detector_parity.py``
hold it to that code.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]
Point = tuple[int, int]
Region = tuple[int, int, int, int]  # x0, y0, x1, y1 in client pixels

PASSED_TEXT_THRESHOLD = 0.85  # the "successfully passed" line
PASSED_OK_THRESHOLD = 0.88  # the OK sprite under it; below this the button is taken to be where the text puts it
PASSED_TEXT_OFFSET = (-121, -91)  # text line top-left from the OK button's top-left (real notice)
PASSED_TEXT_SLACK = 30  # px around that offset: the box is sized to its text
OK_SIZE_WITHOUT_SPRITES = (83, 26)  # width, height of the button when no sprite was given
COLOUR_CHANNELS = 3
NOT_SEEN = 0.0


class OkSprite(NamedTuple):
    """One OK button sprite as it is matched: its BGR picture and its alpha as a three-channel mask."""

    bgr: Picture
    mask: Picture


class OkButton(NamedTuple):
    """Where an OK button sprite matched: its top-left and its ``(width, height)``."""

    at: Point
    size: tuple[int, int]


class PassNotice:
    """Finds the pass notice in frames, with the text line and OK sprites given once. Safe to share between threads.

    ``passed_text`` is None when there is no picture of the text line: then no notice is ever
    found. ``ok_sprites`` may be empty: the button is then always taken from the text line.
    """

    def __init__(self, passed_text: Picture | None, ok_sprites: Sequence[Picture]) -> None:
        self.passed_text = passed_text
        self.ok_sprites = [
            OkSprite(np.ascontiguousarray(sprite[..., :COLOUR_CHANNELS]), cv2.merge([sprite[..., COLOUR_CHANNELS]] * 3))
            for sprite in ok_sprites
        ]
        sizes = ((sprite.bgr.shape[1], sprite.bgr.shape[0]) for sprite in self.ok_sprites)
        self.ok_size: tuple[int, int] = max(sizes, default=OK_SIZE_WITHOUT_SPRITES)

    def find(self, frame: Picture, region: Region | None = None) -> Point | None:
        """The centre of the notice's OK button in ``frame``, or None.

        Only the notice with the "successfully passed" line counts. The OK button is looked
        for where the notice puts it under that line; a cursor lying on the button can hide it
        from the match, and then that place itself is the answer. ``region`` (x0, y0, x1, y1):
        only a notice whose OK button lies there counts (a full frame costs about 85 ms, the
        middle of the screen a quarter of that).
        """
        text = self.passed_text_at(frame, region)
        if text is None:
            return None
        width, height = self.ok_size
        ok_x, ok_y = text[0] - PASSED_TEXT_OFFSET[0], text[1] - PASSED_TEXT_OFFSET[1]
        slack = PASSED_TEXT_SLACK
        seen = self.ok_button_at(frame, (ok_x - slack, ok_y - slack, ok_x + width + slack, ok_y + height + slack))
        if seen is not None:
            (ok_x, ok_y), (width, height) = seen
        if region is not None and not _inside(region, (ok_x, ok_y, ok_x + width, ok_y + height)):
            return None
        return ok_x + width // 2, ok_y + height // 2

    def shows_at(self, frame: Picture, ok_centre: Point) -> bool:
        """True if the "successfully passed" line is still above the OK button centred at ``ok_centre``.

        The line sits 91 px above the button, so a cursor resting on the button does not cover
        it: this is the check made right before a click.
        """
        sizes = {sprite.bgr.shape[:2] for sprite in self.ok_sprites}  # the centre was found with one of them
        return any(
            self.passed_text_above(frame, (ok_centre[0] - width // 2, ok_centre[1] - height // 2))
            for height, width in sizes
        )

    def passed_text_at(self, frame: Picture, region: Region | None = None) -> Point | None:
        """The top-left of the "successfully passed" line in ``frame``, or None.

        ``region`` (x0, y0, x1, y1) is where the notice's OK button may lie; the line is looked
        for where such a button would have it.
        """
        if self.passed_text is None:
            return None
        th, tw = self.passed_text.shape[:2]
        left, top, area = 0, 0, frame
        if region is not None:
            ok_w, ok_h = self.ok_size
            left = max(0, region[0] + PASSED_TEXT_OFFSET[0] - PASSED_TEXT_SLACK)
            top = max(0, region[1] + PASSED_TEXT_OFFSET[1] - PASSED_TEXT_SLACK)
            right = region[2] - ok_w + PASSED_TEXT_OFFSET[0] + tw + PASSED_TEXT_SLACK
            bottom = region[3] - ok_h + PASSED_TEXT_OFFSET[1] + th + PASSED_TEXT_SLACK
            area = frame[top : max(top, bottom), left : max(left, right)]
        if area.shape[0] < th or area.shape[1] < tw:
            return None
        result = np.asarray(cv2.matchTemplate(area, self.passed_text, cv2.TM_CCOEFF_NORMED))
        result[~np.isfinite(result)] = 0
        _, score, _, loc = cv2.minMaxLoc(result)
        if score < PASSED_TEXT_THRESHOLD:
            return None
        return loc[0] + left, loc[1] + top

    def ok_button_at(self, frame: Picture, region: Region | None = None) -> OkButton | None:
        """The best OK sprite match at or above ``PASSED_OK_THRESHOLD``, or None.

        ``region`` (x0, y0, x1, y1) limits the search; the position is in frame pixels either way.
        """
        left, top, area = 0, 0, frame
        if region is not None:
            left, top = max(0, region[0]), max(0, region[1])
            area = frame[top : region[3], left : region[2]]
        best, found = NOT_SEEN, None
        for sprite in self.ok_sprites:
            if area.shape[0] < sprite.bgr.shape[0] or area.shape[1] < sprite.bgr.shape[1]:
                continue
            result = np.asarray(cv2.matchTemplate(area, sprite.bgr, cv2.TM_CCORR_NORMED, mask=sprite.mask))
            result[~np.isfinite(result)] = 0
            _, score, _, loc = cv2.minMaxLoc(result)
            if score > best:
                best = score
                found = OkButton((loc[0] + left, loc[1] + top), (sprite.bgr.shape[1], sprite.bgr.shape[0]))
        if best < PASSED_OK_THRESHOLD:
            return None
        return found

    def passed_text_above(self, frame: Picture, ok_at: Point) -> bool:
        """True if the "successfully passed" line sits where the notice puts it above an OK button at ``ok_at``."""
        if self.passed_text is None:
            return False
        ok_x, ok_y = ok_at
        th, tw = self.passed_text.shape[:2]
        x0 = max(0, ok_x + PASSED_TEXT_OFFSET[0] - PASSED_TEXT_SLACK)
        y0 = max(0, ok_y + PASSED_TEXT_OFFSET[1] - PASSED_TEXT_SLACK)
        area = frame[
            y0 : ok_y + PASSED_TEXT_OFFSET[1] + th + PASSED_TEXT_SLACK,
            x0 : ok_x + PASSED_TEXT_OFFSET[0] + tw + PASSED_TEXT_SLACK,
        ]
        if area.shape[0] < th or area.shape[1] < tw:
            return False
        result = np.asarray(cv2.matchTemplate(area, self.passed_text, cv2.TM_CCOEFF_NORMED))
        return float(result.max()) >= PASSED_TEXT_THRESHOLD


def _inside(region: Region, box: Region) -> bool:
    """True when ``box`` (x0, y0, x1, y1) lies within ``region``."""
    return region[0] <= box[0] and box[2] <= region[2] and region[1] <= box[1] and box[3] <= region[3]
