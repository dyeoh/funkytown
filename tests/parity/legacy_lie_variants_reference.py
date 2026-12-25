# ruff: noqa
"""Frozen copy of the legacy minigame windows' detection, for parity tests only.

Copied from ``src/detection/lie_detector_variants.py`` at ``develop`` @ 6406f592. The legacy bot goes on using its own copy, which this
file does not replace: ``test_watchers_parity.py`` checks that the two still say the same, so a fix
in the legacy code is not forgotten here. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``.
"""

# --- verbatim from here ---
"""Detect the Lie Detector minigames the bot cannot solve: Violetta and figure tracking.

The client has five Lie Detector variants (bubut assets/liedetector/MANIFEST.md);
the solver handles the typed captcha only. The other two that show a window:

* Violetta (UIWindow7.img/lieDetector, + lieDetectorStandBy): find the made-up
  Violetta among four, answered with buttons 1-4, after a 15 s standby.
* Figure tracking (UIWindow8.img/figureTrackingLieDetector): keep the mouse on
  a moving shape that fades out, ~10 s, after a standby window.

Every one of their windows has a "LIE DETECTOR" title drawn into the sprite
(yellow, on an opaque or near-opaque bar), one style per family. The titles
are matched on a yellow-text mask, so what is behind the window does not
matter. Offline (2026-11-30): the game's sprites pasted over 30 farming frames
each scored >= 0.917; a user's screenshot of the figure standby window (slightly
scaled and soft) 0.66-0.74; 269 ordinary frames <= 0.51.

Pure CV: the Notifier decides what to do (stop, siren, record).
"""

import os

import cv2
import numpy as np

ASSET_DIR = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector')
TITLE_FILES = {'violetta': 'title_violetta.png', 'figure': 'title_figure.png'}
THRESHOLD = 0.62
CONFIRM_CHECKS = 2
SURE = 0.95             # one check this good is enough (real windows: 0.998); every half second saved
                        # goes to the solver's lock-on, which came 1 s before play on Maple 2026-12-09
# yellow title text (HSV, OpenCV ranges)
HUE_MIN, HUE_MAX = 18, 40
SAT_MIN, VAL_MIN = 110, 150


def yellow_mask(bgr):
    """255 where the pixel is the title's yellow, else 0."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (((h >= HUE_MIN) & (h <= HUE_MAX) & (s >= SAT_MIN) & (v >= VAL_MIN)) * 255).astype(np.uint8)


def _load_titles():
    titles = {}
    for family, name in TITLE_FILES.items():
        sprite = cv2.imread(os.path.join(ASSET_DIR, name), cv2.IMREAD_UNCHANGED)
        if sprite is not None:
            titles[family] = yellow_mask(np.ascontiguousarray(sprite[..., :3])).astype(np.float32)
    return titles


_TITLES = _load_titles()


def title_match(image, family):
    """(score, top-left) of ``family``'s "LIE DETECTOR" title in ``image`` (0.0, None if it cannot fit)."""
    title = _TITLES.get(family)
    if title is None or image.shape[0] < title.shape[0] or image.shape[1] < title.shape[1]:
        return 0.0, None
    result = cv2.matchTemplate(yellow_mask(image).astype(np.float32), title, cv2.TM_CCOEFF_NORMED)
    result[~np.isfinite(result)] = 0
    _, score, _, loc = cv2.minMaxLoc(result)
    return float(score), loc


def find_variant(frame):
    """(score, family or None, title top-left or None) of the best "LIE DETECTOR" title on ``frame``."""
    mask = yellow_mask(frame).astype(np.float32)
    best = (0.0, None, None)
    for family, title in _TITLES.items():
        if mask.shape[0] < title.shape[0] or mask.shape[1] < title.shape[1]:
            continue
        result = cv2.matchTemplate(mask, title, cv2.TM_CCOEFF_NORMED)
        result[~np.isfinite(result)] = 0
        _, score, _, loc = cv2.minMaxLoc(result)
        if score > best[0]:
            best = (float(score), family, loc)
    return best


class VariantDetector:
    """Confirms a variant window over CONFIRM_CHECKS checks, or one of SURE; fires once per appearance."""

    def __init__(self, threshold=THRESHOLD, confirm=CONFIRM_CHECKS):
        self._threshold = threshold
        self._confirm = confirm
        self._hits = 0
        self._fired = False
        self.last = (0.0, None, None)

    def update(self, frame):
        """Feed one frame; the family name exactly once when a window is confirmed, else None."""
        self.last = find_variant(frame)
        score, family, _loc = self.last
        if score < self._threshold:
            self._hits = 0
            self._fired = False
            return None
        self._hits += 1
        confirmed = self._hits >= self._confirm or score >= SURE
        if not confirmed or self._fired:
            return None
        self._fired = True
        return family
