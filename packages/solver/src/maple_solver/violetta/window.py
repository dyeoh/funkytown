"""The Violetta window itself: whether it is there, and whether it takes the answer now.

Everything here works on the window's crop at the client's 1:1 scale (``WINDOW_W`` x
``WINDOW_H``, BGR). Finding the window in the client's frame is the caller's.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]

WINDOW_W, WINDOW_H = 441, 318  # the window (UIWindow7.img/lieDetector/back1)
BUTTON_ROW = (260, 300)  # select buttons, window px
BUTTON_MARGIN = 10
BUTTON_ACTIVE = 0.4  # share of the button row that is cyan: the answer window (0.79 vs 0)
CYAN_HUE = (80, 105)  # OpenCV's HSV ranges
CYAN_SATURATION = 100
CYAN_VALUE = 120
FRAME_DIFF = 40  # per-pixel colour difference that still counts as the window frame
FRAME_MATCH = 0.5  # share of the frame's opaque pixels that must match
OPAQUE = 200  # alpha over this: the frame sprite covers what is behind it


def buttons_active(window: Picture, row: tuple[int, int] = BUTTON_ROW) -> bool:
    """True while the select buttons are cyan (the answer window), grey otherwise."""
    y0, y1 = row
    hsv = cv2.cvtColor(window[y0:y1, BUTTON_MARGIN : window.shape[1] - BUTTON_MARGIN], cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    cyan = (hue >= CYAN_HUE[0]) & (hue <= CYAN_HUE[1]) & (saturation >= CYAN_SATURATION) & (value >= CYAN_VALUE)
    return float(cyan.mean()) >= BUTTON_ACTIVE


def window_present(window: Picture, frame_sprite: Picture) -> bool:
    """True if the crop still shows the Violetta window: its frame sprite (BGRA) matched in place."""
    if window.shape[0] < frame_sprite.shape[0] or window.shape[1] < frame_sprite.shape[1]:
        return False
    region = window[: frame_sprite.shape[0], : frame_sprite.shape[1]]
    opaque = frame_sprite[..., 3] > OPAQUE
    if not opaque.any():
        return True
    diff = np.abs(region.astype(np.int16) - frame_sprite[..., :3].astype(np.int16)).mean(axis=2)
    return float((diff[opaque] < FRAME_DIFF).mean()) >= FRAME_MATCH
