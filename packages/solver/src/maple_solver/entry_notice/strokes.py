"""The pictures the entry notice is matched on: the edge picture and the stroke picture.

Neither the notice's text nor a sprite for it is in the client data, so it is found from
pixels, by its letters: the blob is blurred and has almost no gradient, while every letter
differs from it in at least one colour channel. Until 2026-12-21 the per-pixel maximum of
the B, G and R morphological gradients (``edge_map``), thresholded at ``EDGE_MIN``, was
matched against the four text lines cut from a real frame (``tools/make_starburst_template.py``),
whatever the colours.

Another machine, 2026-12-21 (jailed; the notice was never detected): the blob was a zigzag
of rainbow stripes, the text turned 7 degrees, and it stayed at one place for the whole
minute (19 px across in 13 frames, so the dim sighting's drift rule could not have seen it
either). Every letter was there (96% of the template's edge pixels were edges), but so were
the stripes: 44% of the rest of the box counted as edges (3-7% on the notices that are
found), and it scored 0.36-0.43 at its tilt.

An edge is a change of colour, and a stripe is one too. What a letter has and a stripe has
not is its width: at the matching's half scale a letter's stroke is one pixel wide. So the
text is matched on a stroke picture (``stroke_map``): per pixel, the closing minus the
opening of each colour channel, which is zero on a ramp of any slope and large where
something a pixel or two wide stands out, lighter or darker. Capped (``STROKE_CAP``), so a
damage number does not outweigh dim letters. The template stays the one cut from edges: its
lines are where the strokes are. The edge picture is still what the text lines' presence is
measured on (``matching.NoticeMatcher.lines_present``) and what the legacy clicker compares
before and after a click.

Measured on everything recorded on 2026-12-21, the doors and bars as they were: that notice
scores 0.63-0.73 at its tilt and is confirmed on each of its 13 frames; the eleven recorded
notices are all confirmed, none later; both banners are still refused; frames without a
notice score lower (99 in 100 under 0.44, was 0.50). Two notices lost live are found on their
kept pictures: Maple2 2026-12-09 on a frame that scored 0.50 and now 0.55, and Maple2
2026-12-13 on ten near-miss crops, with the nine crops on which the clicker lost it. The game
menu scores as before and is confirmed on more of its kept crops (the notifier's menu check
takes it). The picture costs less than the edge picture did.

Tried first and dropped (2026-12-21): matching on the gradient itself as well as on the edge
picture and taking the better score. It found that notice on 12 of 13 frames, at twice the
cost, and confirmed one more banner. A Gaussian high-pass with a floor (a design review's
first choice) lost the dim notices.

Both pictures keep OpenCV's border handling: the stroke picture's outermost row and column
answer to the frame's edge (a ramp shows one step there).
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

Picture = NDArray[Any]
Kernel = NDArray[np.uint8]

EDGE_MIN = 60  # gradient (0-255) that counts as a letter edge
KERNEL_PX = 3  # the square the gradient and the strokes are taken over: strokes up to two pixels wide
STROKE_CAP = 80  # a stroke this strong or stronger counts in full (letters 60-180, stripes under 40)
LEVELS = 256  # the values of an 8-bit channel
WHITE = 255.0
COLOUR_NDIM = 3
GREY_NDIM = 2


def square_kernel(size_px: int = KERNEL_PX) -> Kernel:
    """A ``size_px`` x ``size_px`` square of ones, the structuring element of both pictures."""
    return np.ones((size_px, size_px), np.uint8)


def stroke_table() -> NDArray[np.uint8]:
    """The lookup table that stretches a stroke's strength so ``STROKE_CAP`` and over is 255."""
    return np.clip(np.arange(LEVELS, dtype=np.float32) * (WHITE / STROKE_CAP), 0, WHITE).astype(np.uint8)


def edge_map(image: Picture) -> Picture:
    """Per-pixel maximum over the B, G, R morphological gradients (letters of any colour); a grey picture as it is."""
    kernel = square_kernel()
    if image.ndim == GREY_NDIM:
        return cv2.morphologyEx(image, cv2.MORPH_GRADIENT, kernel)
    gradients = [cv2.morphologyEx(image[..., c], cv2.MORPH_GRADIENT, kernel) for c in range(COLOUR_NDIM)]
    return np.maximum(np.maximum(gradients[0], gradients[1]), gradients[2])


def stroke_map(image: Picture, kernel: Kernel | None = None) -> Picture:
    """Per pixel, how far any colour channel stands out at stroke width, lighter or darker (0..255, STROKE_CAP = 255).

    Closing minus opening: zero on a colour ramp, whatever its slope, and large on something
    up to two pixels wide (with the 3 x 3 ``square_kernel()``, the default; a larger one takes
    wider strokes). The text template is matched on this.
    """
    if kernel is None:
        kernel = square_kernel()
    closed = cv2.morphologyEx(image, cv2.MORPH_CLOSE, kernel)
    span = cv2.subtract(closed, cv2.morphologyEx(image, cv2.MORPH_OPEN, kernel))
    if span.ndim == COLOUR_NDIM:
        blue, green, red = cv2.split(span)
        span = cv2.max(cv2.max(blue, green), red)
    return cv2.LUT(span, stroke_table())
