"""Is the text at an entry notice sighting the notice's own? A learned second look.

The detector finds four lines of text at the notice's line pitch. The game menu is four lines
of text at that pitch too and scores 0.61-0.64 where the weakest recorded notice scores 0.62,
so a score cannot tell them apart; the menu has its own check (the notifier's), a banner had
none until it was seen.

Hand-made checks of the wording were measured on 2026-12-21 and do not separate the two:
every word matched at its place, the whole block against a clean cut of the text, the letter
spacing of each line, the quiet beside the short second line. In each, the menu scores in the
middle of the notices' range (a dim or turned notice is a worse copy of the text than crisp
menu labels are a bad one).

What does separate them is weighing every pixel by what it says about the question: a weight
picture, learned. The sighting's text block is cut out upright at full size (``cutout``),
turned into a stroke picture (strokes of 2-3 px), halved, brought to zero mean and length one
(``features``), and multiplied with the weights (``text_score``).

The weights are a ridge regression on 465 cut-outs of the eleven recorded notices (+1) and 446
of other text that the detector scored 0.45 or more (the menu, banners, chat, the buff bar:
-1). Scored on what the weights were not fitted on, one notice left out at a time with a fifth
of the days of other text:

- notices 0.12 to 1.3 (median 0.97); the one lost on rainbow stripes, left out whole, 0.86 and more;
- other text that reaches the detector's bars (80 cut-outs): -0.78 at the median, one over 0
  (a menu crop at 0.03);
- a notice that is in no set at all (Maple2 2026-12-09, thirteen kept frames): 0.86 to 1.11.

It says nothing about a place the detector itself rates low: frames without a notice reach 0.6
at matches of 0.3. It is a second look at a sighting, never a search.

Fitted by ``bubut/datasets/starburst_text/train.py`` (the research repository), which uses the
legacy module's cut-out and features (``src/detection/starburst_text.py``, now these), so the
two cannot drift apart. The weights are a model of the manifest (``assets/models.toml``,
``TEXT_MODEL_ID``): ``load_text_weights`` checks the file before it is read. Whether a sighting
that is not the notice's text is ignored is the caller's setting; this module only scores.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from ..manifest import ModelEntry, ModelError, ModelFault, check_file
from .matching import Sighting
from .strokes import COLOUR_NDIM, Picture, square_kernel, stroke_map

Weights = NDArray[np.float32]

TEXT_MODEL_ID = "entry_notice_text"  # the weights' entry in the model manifest
BLOCK_W, BLOCK_H = 168, 144  # the text block: the size of the detector's template
PAD = 14  # px kept round the block in the cut-out
RIM = 6  # px of the cut-out's rim left out (the stroke picture's own border)
SCALE = 0.5  # the stroke picture is halved before it is weighed
TURNS = (-1.5, 0.0, 1.5)  # degrees tried round the sighting's tilt, which is known to 2-3 degrees
STROKE_KERNEL_PX = 5  # at full size a letter's stroke is 2-3 px wide
# A sighting under this is not the notice's text. Held-out notices: 0.12 and more; other text: -0.78
# at the median. Low on purpose: a notice refused is a jail, other text let through costs a second.
TEXT_MIN = -0.3
NORM_FLOOR = 1e-6  # added to the length, so a flat cut-out gives zeros and not a division by zero


class TextWeightsError(ModelError):
    """The weights file passed the manifest's checks but holds another number of values than the cut-out has."""

    def __init__(self, values: int, wanted: int) -> None:
        super().__init__(ModelFault.UNREADABLE, f"text weights have {values} values, {wanted} wanted")
        self.values = values
        self.wanted = wanted


def weights_size() -> int:
    """How many values the weights have: one per pixel of the halved stroke picture of a cut-out."""
    rows = round((BLOCK_H + 2 * PAD - 2 * RIM) * SCALE)
    columns = round((BLOCK_W + 2 * PAD - 2 * RIM) * SCALE)
    return rows * columns


def cutout(frame: Picture, found: Sighting, turn: float = 0.0) -> Picture:
    """The sighting's text block upright, ``PAD`` px round it (BGR); ``turn`` degrees are added to its tilt.

    The border repeats the frame's edge pixels: a sighting at the frame's edge can be cut out.
    """
    centre_x, centre_y = float(found.centre[0]), float(found.centre[1])
    width, height = BLOCK_W + 2 * PAD, BLOCK_H + 2 * PAD
    matrix = cv2.getRotationMatrix2D((centre_x, centre_y), found.angle + turn, 1.0)
    matrix[0, 2] += width / 2 - centre_x
    matrix[1, 2] += height / 2 - centre_y
    return cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def features(cut: Picture) -> Weights:
    """A cut-out as the weights take it: its stroke picture, halved, zero mean, length one (float32 vector)."""
    picture = stroke_map(cut, square_kernel(STROKE_KERNEL_PX))[RIM:-RIM, RIM:-RIM]
    small = cv2.resize(picture, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    small -= small.mean()
    return small / (float(np.linalg.norm(small)) + NORM_FLOOR)


def text_score(weights: Weights | None, frame: Picture | None, found: Sighting | None) -> float | None:
    """How much the text at ``found`` is the notice's own: about +1 for the notice, -1 for other text.

    The best over ``TURNS``. None when it cannot be told (no weights, no colour frame, no sighting).
    """
    if weights is None or frame is None or found is None or frame.ndim != COLOUR_NDIM:
        return None
    return max(float(features(cutout(frame, found, turn)) @ weights) for turn in TURNS)


def is_other_text(score: float | None) -> bool:
    """True when ``score`` says the sighting is not the notice's text (None, not told, never does)."""
    return score is not None and score < TEXT_MIN


def load_text_weights(entry: ModelEntry) -> Weights:
    """The weight vector of ``entry``, once its file has passed the manifest's checks.

    Raises ``ModelError``: ``MISSING``, ``LFS_POINTER`` or ``WRONG_FILE`` from the checks,
    ``UNREADABLE`` for a file numpy cannot read, and ``TextWeightsError`` for a vector of
    another size than ``weights_size()``.
    """
    check_file(entry)
    try:
        loaded: NDArray[Any] = np.load(entry.file)
    except (OSError, ValueError) as error:
        raise ModelError(ModelFault.UNREADABLE, f"text weights {entry.file.name}: {error}") from error
    weights = loaded.astype(np.float32).ravel()
    if weights.size != weights_size():
        raise TextWeightsError(int(weights.size), weights_size())
    return weights
