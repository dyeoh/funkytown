"""Is the text at a starburst sighting the Lie Detector notice's own?

The detector (starburst.py) finds four lines of text at the notice's line
pitch. The game menu is four lines of text at that pitch too and scores
0.61-0.64 where the weakest recorded notice scores 0.62, so a score cannot
tell them apart; the menu has its own check (the notifier's), a banner had
none until it was seen.

Hand-made checks of the wording were measured on 2026-12-21 and do not
separate the two: every word matched at its place, the whole block against
a clean cut of the text, the letter spacing of each line, the quiet beside
the short second line. In each, the menu scores in the middle of the
notices' range (a dim or turned notice is a worse copy of the text than
crisp menu labels are a bad one).

What does separate them is weighing every pixel by what it says about the
question: a weight picture, learned. The sighting's text block is cut out
upright at full size, turned into a stroke picture (strokes of 2-3 px), halved,
brought to zero mean and length one, and multiplied with the weights.

The weights are a ridge regression on 465 cut-outs of the eleven recorded
notices (+1) and 446 of other text that the detector scored 0.45 or more
(the menu, banners, chat, the buff bar: -1). Scored on what the weights
were not fitted on, one notice left out at a time with a fifth of the days
of other text:
- notices 0.12 to 1.3 (median 0.97); the one lost on rainbow stripes, left
  out whole, 0.86 and more;
- other text that reaches the detector's bars (80 cut-outs): -0.78 at the
  median, one over 0 (a menu crop at 0.03);
- a notice that is in no set at all (Maple2 2026-12-09, thirteen kept
  frames): 0.86 to 1.11.
It says nothing about a place the detector itself rates low: frames without
a notice reach 0.6 at matches of 0.3. It is a second look at a sighting,
never a search.

Fitted by bubut/datasets/starburst_text/train.py, which uses this module's
own cut-out and features, so the two cannot drift apart.
"""

from __future__ import annotations

import os

import cv2
import numpy as np

from src.common.local_settings import local_settings
from src.detection.starburst import stroke_map

WEIGHTS_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                            'lie_detector', 'starburst_text_weights.npy')
BLOCK_W, BLOCK_H = 168, 144          # the text block: the size of the detector's template
PAD = 14                             # px kept round the block in the cut-out
RIM = 6                              # px of the cut-out's rim left out (the stroke picture's own border)
SCALE = 0.5                          # the stroke picture is halved before it is weighed
TURNS = (-1.5, 0.0, 1.5)             # degrees tried round the sighting's tilt, which is known to 2-3 degrees
STROKE_KERNEL = np.ones((5, 5), np.uint8)    # at full size a letter's stroke is 2-3 px wide
# A sighting under this is not the notice's text. Held-out notices: 0.12 and more; other text: -0.78
# at the median. Low on purpose: a notice refused is a jail, other text let through costs a second.
TEXT_MIN = -0.3
SETTING = 'lie_detector.text_check'  # true: a confirmed sighting under TEXT_MIN is ignored
CHECK_DEFAULT = False                # until it has been watched live, the score is only recorded

_cache = {}


def cutout(frame, found, turn=0.0):
    """The sighting's text block upright, PAD px round it (BGR); TURN degrees are added to its tilt."""
    centre_x, centre_y = float(found.centre[0]), float(found.centre[1])
    width, height = BLOCK_W + 2 * PAD, BLOCK_H + 2 * PAD
    matrix = cv2.getRotationMatrix2D((centre_x, centre_y), found.angle + turn, 1.0)
    matrix[0, 2] += width / 2 - centre_x
    matrix[1, 2] += height / 2 - centre_y
    return cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def features(cut):
    """A cut-out as the weights take it: its stroke picture, halved, zero mean, length one (float32 vector)."""
    picture = stroke_map(cut, STROKE_KERNEL)[RIM:-RIM, RIM:-RIM]
    small = cv2.resize(picture, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    small -= small.mean()
    return small / (float(np.linalg.norm(small)) + 1e-6)


def text_score(frame, found):
    """How much the text at FOUND is the notice's own: about +1 for the notice, -1 for other text.

    None when it cannot be told (no weights, no frame, no sighting).
    """
    weights = _weights()
    if weights is None or frame is None or found is None or frame.ndim != 3:
        return None
    return max(float(features(cutout(frame, found, turn)) @ weights) for turn in TURNS)


def is_other_text(score):
    """True when SCORE says the sighting is not the notice's text (None, not told, never does)."""
    return score is not None and score < TEXT_MIN


def check_refuses():
    """True when a sighting whose text is not the notice's is to be ignored (the setting)."""
    return bool(local_settings.get(SETTING, CHECK_DEFAULT))


def _weights():
    """The weight vector (None if the asset is missing or not of this module's size)."""
    if 'weights' not in _cache:
        _cache['weights'] = _read_weights()
    return _cache['weights']


def _read_weights():
    if not os.path.isfile(WEIGHTS_PATH):
        return None
    weights = np.load(WEIGHTS_PATH).astype(np.float32).ravel()
    rows = round((BLOCK_H + 2 * PAD - 2 * RIM) * SCALE)
    columns = round((BLOCK_W + 2 * PAD - 2 * RIM) * SCALE)
    if weights.size != rows * columns:
        print(f"[Starburst] text weights have {weights.size} values, {rows * columns} wanted: not used")
        return None
    return weights
