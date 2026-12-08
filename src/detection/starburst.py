"""The Lie Detector "starburst" entry notice: find it, and where to click it.

MapleSEA, 2026-12-01: before the Lie Detector itself, a translucent blob
(green or pink, sometimes two-toned) moves around the screen for 60 s with
"<countdown> / Lie Detector Test / Activated / To enter, first / Click N times",
each letter in a random colour. It has to be clicked N times (one click at a
time; the whole box is clickable), or the character goes to the Room of Truth.

Neither its text nor a sprite for it is in the client data, so it is found
from pixels, by its letters' edges: the blob is blurred and has almost no
gradient, while every letter differs from it in at least one colour channel.
The per-pixel maximum of the B, G and R morphological gradients, thresholded,
is matched against the four text lines cut from a real frame
(tools/make_starburst_template.py), whatever the colours.

Measured on 2026-12-01 (half scale, ~4 ms a frame): 12 notice frames scored
0.69-0.86, including under the game menu and heavy skill effects; 60+ other
frames (farming effects, the jail, the other minigames) at most 0.43.
"""

import os
from dataclasses import dataclass

import cv2
import numpy as np

TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                             'lie_detector', 'starburst_text_edges.png')
WORK_SCALE = 0.5        # matched on half-size frames
EDGE_MIN = 60           # gradient (0-255) that counts as a letter edge
MIN_SCORE = 0.58        # TM_CCOEFF_NORMED; notice >= 0.69, everything else <= 0.43
CONFIDENT = 0.70        # one check this high is enough
CONFIRM_CHECKS = 2      # otherwise this many in a row
GONE_CHECKS = 3         # misses in a row before it counts as gone
NOTICE_PAD = (90, 90, 90, 60)   # px left, top, right, bottom of the text block: the countdown and the blob
_KERNEL = np.ones((3, 3), np.uint8)


@dataclass
class Starburst:
    """One sighting: the text block's box (x, y, w, h) in frame px, its centre, the score."""

    score: float
    box: tuple
    centre: tuple


def edge_map(image):
    """Per-pixel maximum over the B, G, R morphological gradients (letters of any colour)."""
    if image.ndim == 2:
        return cv2.morphologyEx(image, cv2.MORPH_GRADIENT, _KERNEL)
    gradients = [cv2.morphologyEx(image[..., c], cv2.MORPH_GRADIENT, _KERNEL) for c in range(3)]
    return np.maximum(np.maximum(gradients[0], gradients[1]), gradients[2])


_template_cache = {}


def _template():
    """The text-edge template at WORK_SCALE (None if the asset is missing)."""
    if 'small' not in _template_cache:
        full = cv2.imread(TEMPLATE_PATH, cv2.IMREAD_GRAYSCALE)
        small = None
        if full is not None:
            small = cv2.resize(full, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
        _template_cache['full'], _template_cache['small'] = full, small
    return _template_cache['small'], _template_cache['full']


def score_frame(frame):
    """(best score, top-left of the text block in frame px) for the whole frame."""
    small_tpl, _ = _template()
    if small_tpl is None or frame is None or frame.ndim != 3:
        return 0.0, None
    small = cv2.resize(frame, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
    if small.shape[0] < small_tpl.shape[0] or small.shape[1] < small_tpl.shape[1]:
        return 0.0, None
    edges = (edge_map(small) > EDGE_MIN).astype(np.uint8) * 255
    result = cv2.matchTemplate(edges, small_tpl, cv2.TM_CCOEFF_NORMED)
    result[~np.isfinite(result)] = 0
    _, best, _, loc = cv2.minMaxLoc(result)
    return float(best), (round(loc[0] / WORK_SCALE), round(loc[1] / WORK_SCALE))


def best_match(frame):
    """Where FRAME looks most like the notice, whatever the score (None if nothing can be matched)."""
    score, top_left = score_frame(frame)
    if top_left is None:
        return None
    return _sighting(score, top_left)


def find_starburst(frame, min_score=MIN_SCORE):
    """The notice in FRAME, or None. Its centre is the click target (inside the clickable box)."""
    best = best_match(frame)
    if best is None or best.score < min_score:
        return None
    return best


def notice_crop(frame, box):
    """(copy of FRAME around the text block BOX with NOTICE_PAD, its top-left in frame px)."""
    x, y, w, h = box
    left, top, right, bottom = NOTICE_PAD
    x0, y0 = max(0, x - left), max(0, y - top)
    return frame[y0:y + h + bottom, x0:x + w + right].copy(), (x0, y0)


def _sighting(score, top_left):
    _, full_tpl = _template()
    assert full_tpl is not None   # score_frame only returns a location when the template loaded
    h, w = full_tpl.shape[:2]
    x, y = top_left
    return Starburst(score=score, box=(x, y, w, h), centre=(x + w // 2, y + h // 2))


class StarburstDetector:
    """Debounced: present after one CONFIDENT check or CONFIRM_CHECKS in a row; gone after GONE_CHECKS."""

    def __init__(self):
        self.last = None        # the latest Starburst seen
        self.best = None        # the latest check's best match, whatever its score
        self.last_score = 0.0
        self._streak = 0

    def update(self, frame):
        """True once the notice is confirmed on screen."""
        score, top_left = score_frame(frame)
        self.last_score = score
        self.best = None if top_left is None else _sighting(score, top_left)
        if top_left is None or score < MIN_SCORE:
            self._streak = 0
            return False
        self.last = self.best
        self._streak += 1
        return score >= CONFIDENT or self._streak >= CONFIRM_CHECKS
