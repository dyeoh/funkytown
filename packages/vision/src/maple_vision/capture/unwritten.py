"""Images the GPU had not finished writing when they were captured.

On Hyper-V GPU-PV about 15% of captured images arrive with part of the buffer
unwritten: the copy across adapters had not finished. Two signs were seen on
the VMs (2026-11-30):

* pixels with zero alpha in part of the image. A composed window is opaque,
  so this is certain: such an image is dropped.
* 16x8 tiles exactly black that had content in the image before. This also
  fires on about 45% of normal images, so it is a diagnostic only
  (``tile_centres``, ``torn_tiles``) and is never run per image.

Ported from the legacy capture (``legacy-baseline``, ``src/modules/capture.py``).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from ..frames import Image

ALPHA_CHANNEL = 3
ALPHA_STRIDE = 4  # look at every 4th pixel in x and y
MAX_STREAK = 10  # this many dropped in a row: let one through, never starve the bot
TILE_W, TILE_H = 16, 8  # the GPU's tile, aligned to the window image's top-left
TILE_CONTENT_MIN = 16  # brightest channel in a tile that counts as content
FADE_SHARE = 0.5  # more than this share of content tiles black at once: a fade, not a tear


def has_unwritten_pixels(pixels: Image) -> bool:
    """True if some, not all, pixels of the BGRA image have zero alpha.

    All-zero alpha is a window's own convention, not an unfinished copy.
    """
    grid = pixels[::ALPHA_STRIDE, ::ALPHA_STRIDE, ALPHA_CHANNEL]
    if grid.size == 0:
        return False
    unwritten = int(np.count_nonzero(grid == 0))
    return 0 < unwritten < grid.size


class UnwrittenGate:
    """Drops unwritten images, but never more than ``max_streak`` in a row."""

    def __init__(self, max_streak: int = MAX_STREAK) -> None:
        self._max_streak = max_streak
        self._streak = 0
        self.dropped = 0  # images dropped, in total
        self.streaks = 0  # times the limit was reached since the last reset: the session is unwell

    def rejects(self, pixels: Image) -> bool:
        """True if ``pixels`` is unwritten and should be dropped (counted in ``dropped``)."""
        if not has_unwritten_pixels(pixels):
            self._streak = 0
            return False
        if self._streak < self._max_streak:
            self._streak += 1
            self.dropped += 1
            return True
        self._streak = 0
        self.streaks += 1
        return False

    def reset(self) -> None:
        """Forget the current streak (a new session starts clean). ``dropped`` keeps counting."""
        self._streak = 0
        self.streaks = 0


def tile_centres(pixels: Image, x: int, y: int) -> npt.NDArray[np.uint8]:
    """Brightest channel at the centre pixel of each whole tile (rows x columns). Diagnostic.

    The tiles sit on the window image's grid; the client area starts at
    ``(x, y)`` in it. A torn tile is black all over, so its centre is too.
    """
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    rows = (pixels.shape[0] - oy) // TILE_H
    cols = (pixels.shape[1] - ox) // TILE_W
    centres = pixels[oy + TILE_H // 2 : oy + rows * TILE_H : TILE_H, ox + TILE_W // 2 : ox + cols * TILE_W : TILE_W, :3]
    return centres.max(axis=2)


def torn_tiles(
    pixels: Image, x: int, y: int, centres: npt.NDArray[np.uint8], previous: npt.NDArray[np.uint8] | None
) -> int:
    """Tiles exactly black now that had content in ``previous`` (0 for a fade or no history). Diagnostic."""
    if previous is None or previous.shape != centres.shape:
        return 0
    had_content = previous > TILE_CONTENT_MIN
    candidates = np.argwhere((centres == 0) & had_content)
    if len(candidates) > FADE_SHARE * max(1, int(had_content.sum())):
        return 0
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    went_black = 0
    for row, col in candidates:
        top, left = oy + int(row) * TILE_H, ox + int(col) * TILE_W
        if not pixels[top : top + TILE_H, left : left + TILE_W, :3].any():
            went_black += 1
    return went_black
