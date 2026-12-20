"""Finding a template in a grayscale image: every place it scores at least a threshold.

The score is OpenCV's normalised correlation coefficient (``TM_CCOEFF_NORMED``).
A grayscale template is scored over its whole rectangle. A BGRA template is a
game sprite (ADR-0005): its alpha becomes the mask, so only the sprite's own
pixels count and whatever the game draws behind it is ignored.

Hits closer than ``nms_px`` on both axes to a better one are dropped. The best
hit's place is refined between pixels by a parabola through its neighbours;
the others stay on whole pixels. All of this is what the legacy bot does
(``src/common/utils.py`` before R3), kept equal by ``tests/parity``.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import numpy.typing as npt

from ..frames import Image, as_image

FloatImage = npt.NDArray[np.float32]
DEFAULT_THRESHOLD = 0.95
DEFAULT_NMS_PX = 20  # hits closer than this on both axes to a better one are the same hit
GRAY_DIMS = 2  # height and width: a grayscale template; anything else is a BGRA sprite
ALPHA = 3
MASK_ON = 255
PARABOLA_FLAT = 1e-7  # below this the three points lie on a line: no peak to refine


@dataclass(frozen=True, slots=True)
class Hit:
    """One place a template was found: the centre of its rectangle, and its score."""

    x: float  # pixels from the image's left edge; between pixels for the best hit only
    y: float
    score: float


def fits(template: Image, image: Image) -> bool:
    """True if ``template`` is no taller and no wider than ``image``."""
    return template.shape[0] <= image.shape[0] and template.shape[1] <= image.shape[1]


def score_map(gray: Image, template: Image) -> FloatImage:
    """The score of ``template`` at every top-left place in ``gray`` (``template`` must fit).

    A masked score is undefined where the image under the sprite is flat;
    those places score 0.
    """
    if template.ndim == GRAY_DIMS:
        return np.asarray(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED), np.float32)
    sprite = as_image(cv2.cvtColor(template[:, :, :ALPHA], cv2.COLOR_BGR2GRAY))
    mask = (template[:, :, ALPHA] > 0).astype(np.uint8) * MASK_ON
    scores = np.asarray(cv2.matchTemplate(gray, sprite, cv2.TM_CCOEFF_NORMED, mask=mask), np.float32)
    return np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)


def find_all(
    gray: Image, template: Image, threshold: float = DEFAULT_THRESHOLD, nms_px: float = DEFAULT_NMS_PX
) -> list[Hit]:
    """Every place ``template`` scores at least ``threshold`` in ``gray``, best first.

    ``template`` is at the client's scale already. None is found when it
    does not fit. With ``nms_px`` at 0 or below, hits are not compared and
    only the first in row order is returned, as the legacy bot does.
    """
    if not fits(template, gray):
        return []
    scores = score_map(gray, template)
    rows, columns = np.where(scores >= threshold)
    if rows.size == 0:
        return []
    half = (template.shape[1] // 2, template.shape[0] // 2)
    centres_x = columns + half[0]
    centres_y = rows + half[1]
    values = scores[rows, columns]
    if centres_x.size > 1 and nms_px > 0:
        ranked = np.asarray(np.column_stack((centres_x, centres_y, values)), np.float64)  # as legacy: in float64
        ranked = ranked[ranked[:, 2].argsort()[::-1]]
        return _distinct(scores, ranked, half, nms_px)
    return [_refined(scores, (int(centres_x[0]), int(centres_y[0])), half, float(values[0]))]


def _distinct(scores: FloatImage, ranked: npt.NDArray[np.float64], half: tuple[int, int], nms_px: float) -> list[Hit]:
    """The hits of ``ranked`` (rows of centre x, centre y, score; best first) not near a better one kept."""
    rows: list[list[float]] = ranked.tolist()
    best_x, best_y, best_score = rows[0]
    kept = [_refined(scores, (int(best_x), int(best_y)), half, best_score)]
    for x, y, score in rows[1:]:
        if not _near_any(x, y, kept, nms_px):
            kept.append(Hit(float(int(x)), float(int(y)), score))
    return kept


def _near_any(x: float, y: float, kept: list[Hit], nms_px: float) -> bool:
    """True if ``(x, y)`` is closer than ``nms_px`` on both axes to a hit in ``kept``."""
    return any(abs(x - hit.x) < nms_px and abs(y - hit.y) < nms_px for hit in kept)


def _refined(scores: FloatImage, centre: tuple[int, int], half: tuple[int, int], score: float) -> Hit:
    """The hit centred at ``centre``, its place refined between pixels on the score map."""
    peak_x, peak_y = refine_peak(scores, centre[0] - half[0], centre[1] - half[1])
    return Hit(peak_x + half[0], peak_y + half[1], score)


def refine_peak(scores: FloatImage, x: int, y: int) -> tuple[float, float]:
    """The peak at ``(x, y)`` moved by a parabola through its neighbours, per axis, as the legacy bot moves it.

    The legacy bot subtracts the parabola's shift, where the top of the
    parabola lies at ``x + shift``. The game draws the marker on whole
    pixels, so on real pictures the step moves a position by 0.05 px at most
    and its sign hardly matters; it is kept so that positions equal the
    legacy ones exactly. Changing it is a change of its own
    (``docs/port-backlog.md``). A neighbour that is NaN leaves that axis
    on the whole pixel, as in legacy.
    """
    height, width = scores.shape[:2]
    peak_x, peak_y = float(x), float(y)
    if 0 < x < width - 1:
        peak_x = x - _parabola_shift(float(scores[y, x - 1]), float(scores[y, x]), float(scores[y, x + 1]))
    if 0 < y < height - 1:
        peak_y = y - _parabola_shift(float(scores[y - 1, x]), float(scores[y, x]), float(scores[y + 1, x]))
    return peak_x, peak_y


def _parabola_shift(before: float, centre: float, after: float) -> float:
    """How far the top of the parabola through three neighbours lies before the middle one."""
    curve = 2.0 * (before - 2.0 * centre + after)
    if not abs(curve) > PARABOLA_FLAT:  # written so that a NaN curve, too, gives no shift, as in legacy
        return 0.0
    return (before - after) / curve
