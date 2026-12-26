"""Finding a rune's symbol on the minimap picture.

The symbol is matched on its own colour: every pixel outside a narrow HSV range is made black,
in the picture and in the template, and the two are compared in gray. Ported from the legacy
``src/modules/notifier.py`` (``_handle_rune``) and held to it by
``tests/parity/test_watchers_parity.py``. The template is legacy's crop of the symbol, from the
asset registry (``SYMBOL``, decoded in colour).
"""

from __future__ import annotations

import cv2
import numpy as np

from ..frames import Image
from ..matching.gray import to_gray
from ..matching.scale import REFERENCE_SCALE, Scale, TemplateScaler
from ..matching.search import Hit, find_all, fits

SYMBOL = "detection.minimap.rune.legacy_crop"  # its picture in the asset registry
HSV_LOW, HSV_HIGH = (141, 148, 245), (146, 158, 255)  # the symbol's pink
THRESHOLD = 0.90
COLOUR_DIMS = 3


def only_the_symbols_colour(image: Image, low: Image, high: Image) -> Image:
    """A copy of ``image`` (BGR) that is black wherever a pixel has not a colour from ``low`` to ``high`` (HSV)."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    shown = np.asarray(cv2.inRange(hsv, low, high)) > 0
    result = np.zeros_like(image, np.uint8)
    result[shown] = image[shown]
    return result


class RuneFinder:
    """Finds the symbol. ``symbol``: its picture in colour (BGR), cut at the reference client."""

    def __init__(self, symbol: Image) -> None:
        self._range = np.array(HSV_LOW, np.uint8), np.array(HSV_HIGH, np.uint8)
        self._template = to_gray(only_the_symbols_colour(symbol, *self._range))
        self._scaler = TemplateScaler()

    def size(self, scale: Scale = REFERENCE_SCALE) -> tuple[int, int]:
        """``(width, height)`` of the symbol as it is matched at ``scale``."""
        height, width = self._scaler.scaled(self._template, scale).shape[:2]
        return width, height

    def find(self, picture: Image, scale: Scale = REFERENCE_SCALE) -> Hit | None:
        """The best match on the minimap ``picture`` (BGR), its centre in the picture's pixels; None for none."""
        if picture.size == 0 or picture.ndim < COLOUR_DIMS:
            return None
        template = self._scaler.scaled(self._template, scale)
        if not fits(template, picture):
            return None
        hits = find_all(to_gray(only_the_symbols_colour(picture, *self._range)), template, THRESHOLD)
        return hits[0] if hits else None
