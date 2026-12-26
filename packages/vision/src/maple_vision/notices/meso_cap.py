"""The red "You cannot earn more Meso today." message, and when it is sure.

``BannerFinder`` scores the message on a map of how red each pixel is, only where the
right-aligned stack of pickup messages can put it. A single frame can still spike on red skill
effects, so ``MesoCapDetector`` wants strong hits to recur within a time window: the line is
posted again on every blocked pickup, then scrolls up with the stack and fades (Maple,
2026-11-29). A fresh copy scores 0.84 to 1.00 but is usually moving; one that sits still has
faded to about 0.7. Over 1.5 h of farming before the cap no frame reached 0.80 (0.72 at most).

Ported from the legacy ``src/detection/meso_cap.py`` and held to it by
``tests/parity/test_watchers_parity.py``. The picture of the message is the caller's, from the
asset registry (``MESSAGE``, decoded in colour).
"""

from __future__ import annotations

from typing import Any, NamedTuple

import cv2
import numpy as np
import numpy.typing as npt

from ..frames import Image, as_image
from ..matching.scale import REFERENCE_SCALE, Scale, TemplateScaler

FloatImage = npt.NDArray[np.float32]

MESSAGE = "ui.storage.max_meso"  # its picture in the asset registry
# The message's right edge sits at this x on the 1366-wide reference client; anywhere else is not it.
BANNER_RIGHT_X = 1359
ALIGN_TOLERANCE_PX = 4
# The band searched (shares of the client): the stack grows upward from the quickslots.
ROI_TOP = 0.45
ROI_BOTTOM = 0.92
ROI_WIDTH_PX = 300  # at the reference width; the 202 px line plus slack
MATCH_JPEG_QUALITY = 95
JPEG_BLOCK_PX = 16  # a 4:2:0 JPEG macroblock
RED_MAX = 255

HIT_SCORE = 0.80  # a strong, fresh copy of the red line
CONFIRM_HITS = 3  # strong hits needed ...
WINDOW_S = 10.0  # ... within this many seconds


class BannerMatch(NamedTuple):
    """The message's score and top-left in the frame; ``(0.0, None)`` when nothing sits where it would."""

    score: float
    at: tuple[int, int] | None


def red_text(bgr: npt.NDArray[Any]) -> FloatImage:
    """How much redder than green and blue each pixel is; 0 on grey, blue and yellow.

    The message floats over the game world. Matching on this instead of brightness ignores the
    scene behind it and the yellow EXP lines around it.
    """
    blue, green, red = (bgr[:, :, channel].astype(np.float32) for channel in range(3))
    return np.asarray(np.clip(red - np.maximum(green, blue), 0, RED_MAX), np.float32)


def as_recorded(region: Image) -> Image:
    """The region after a round trip through JPEG.

    The picture of the message and every measurement come from compressed footage, whose colour
    has half the resolution. A live frame is raw: its text scored about 0.64 where the same
    screen as JPEG scored 0.97 and more (Maple, 2026-11-29). So it is compressed the same way first.
    """
    done, packed = cv2.imencode(".jpg", region, [cv2.IMWRITE_JPEG_QUALITY, MATCH_JPEG_QUALITY])
    if not done:
        return region
    decoded = cv2.imdecode(packed, cv2.IMREAD_COLOR)
    return region if decoded is None else as_image(decoded)


class BannerFinder:
    """Finds the message. ``message``: its picture in colour (BGR), cut at the reference client."""

    def __init__(self, message: Image) -> None:
        self._red = as_image(red_text(message))
        self._scaler = TemplateScaler()

    def size(self, scale: Scale = REFERENCE_SCALE) -> tuple[int, int]:
        """``(width, height)`` of the message as it is matched at ``scale``."""
        height, width = self._scaler.scaled(self._red, scale).shape[:2]
        return width, height

    def find(self, frame: Image, scale: Scale = REFERENCE_SCALE) -> BannerMatch:
        """The best match of the message in its band of ``frame`` (BGR)."""
        template, scale_x = self._scaler.scaled(self._red, scale), scale[0]
        height, width = frame.shape[:2]
        # On the JPEG block grid of the whole frame, so that the round trip compresses the text
        # exactly as a picture of the whole frame would.
        top = int(height * ROI_TOP) // JPEG_BLOCK_PX * JPEG_BLOCK_PX
        left = max(0, width - int(ROI_WIDTH_PX * scale_x)) // JPEG_BLOCK_PX * JPEG_BLOCK_PX
        region = as_recorded(frame[top : int(height * ROI_BOTTOM), left:])
        text_h, text_w = template.shape[:2]
        if region.shape[0] < text_h or region.shape[1] < text_w:
            return BannerMatch(0.0, None)
        result = np.asarray(cv2.matchTemplate(red_text(region), template, cv2.TM_CCOEFF_NORMED))
        result[~np.isfinite(result)] = 0
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        off_by = abs(left + x + text_w - BANNER_RIGHT_X * scale_x)
        if off_by > ALIGN_TOLERANCE_PX * max(scale_x, 1.0):
            return BannerMatch(0.0, None)
        return BannerMatch(float(score), (left + x, top + y))


class MesoCapDetector:
    """Confirms the message by strong hits that recur within a time window.

    It is given each look's ``BannerMatch`` and says True exactly once, on the hit that completes
    ``CONFIRM_HITS`` within ``WINDOW_S``; then it counts afresh.
    """

    def __init__(self, hit_score: float = HIT_SCORE, required: int = CONFIRM_HITS, window_s: float = WINDOW_S) -> None:
        self._hit_score = hit_score
        self._required = required
        self._window_s = window_s
        self._hits: list[float] = []

    @property
    def hit_count(self) -> int:
        """Strong hits inside the window, as of the latest look."""
        return len(self._hits)

    def update(self, match: BannerMatch, now: float) -> bool:
        """Take one look's match, made at ``now`` (seconds); True exactly on the confirming hit."""
        self._hits = [at for at in self._hits if now - at <= self._window_s]
        if match.at is None or match.score < self._hit_score:
            return False
        self._hits.append(now)
        if len(self._hits) < self._required:
            return False
        self._hits = []
        return True
