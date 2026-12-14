"""Finding the player's marker on the minimap picture.

The marker is the game's own sprite (``Map/MapHelper.img/minimap/user``), drawn
on top of every other marker. Only the sprite's own pixels are compared, with
its alpha as the mask: a grey 10x10 template that included the pixels around
the dot lost about 23% of positions to the summon markers that sit next to it.
On 600 recorded minimaps the true marker scored at least 0.98 with an error of
at most 6.8e7; everything else scored at most 0.865 with an error of at least
4.5e8 (2026-11-30). The two limits below sit between those.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import numpy.typing as npt

from ..frames import Image
from .box import Box

FloatImage = npt.NDArray[np.float32]
REFERENCE_SCALE = 1.0
BGRA_CHANNELS = 4
COLOUR_IMAGE_DIMS = 3  # height, width, channels
PARABOLA_FLAT = 1e-7  # below this the three points lie on a line: no peak to refine
ALPHA = 3  # the sprite's alpha channel


@dataclass(frozen=True, slots=True)
class MatchSettings:
    """Limits of the marker match."""

    match_min: float = 0.93  # masked normalised correlation
    error_max: float = 1.7e8  # masked squared difference per masked value
    scale_epsilon: float = 0.01  # a client this close to the reference size uses the sprite as it is


@dataclass(frozen=True, slots=True)
class PlayerPosition:
    """Where the player's marker is on the minimap picture.

    ``rel_x`` and ``rel_y`` are the unit routines store: both axes divided by
    the picture's width, so one unit is the same distance in both directions.
    """

    x_px: float  # centre of the marker, pixels from the picture's left edge (sub-pixel)
    y_px: float
    rel_x: float
    rel_y: float
    minimap_width: int


def relative(x_px: float, y_px: float, picture: Image, box: Box) -> PlayerPosition:
    """A marker centre as a ``PlayerPosition`` on ``picture``, the crop of ``box``."""
    height, width = picture.shape[:2]
    ratio = box.width / box.height
    return PlayerPosition(x_px, y_px, x_px / width, y_px / ratio / height, width)


class PlayerMatcher:
    """Matches the marker sprite on minimap pictures. Used by one thread."""

    def __init__(self, sprite_bgra: Image, settings: MatchSettings | None = None) -> None:
        if sprite_bgra.ndim != COLOUR_IMAGE_DIMS or sprite_bgra.shape[2] != BGRA_CHANNELS or sprite_bgra.size == 0:
            raise ValueError(f"the marker sprite must be a BGRA image, not one of shape {sprite_bgra.shape}")
        self._sprite = sprite_bgra
        self._settings = settings or MatchSettings()
        self._scale: tuple[float, float] | None = None
        self._template: FloatImage = np.zeros((1, 1, 3), np.float32)
        self._mask: FloatImage = np.zeros((1, 1, 3), np.float32)

    def match(
        self, picture: Image, scale: tuple[float, float] = (REFERENCE_SCALE, REFERENCE_SCALE)
    ) -> tuple[float, float] | None:
        """``(x, y)`` centre of the marker in ``picture``, or None if it is not there.

        ``scale`` is the client's size over the reference size, per axis; the
        sprite is resized to it once and kept.
        """
        if not self._fits(scale):
            return None
        template, mask = self._prepared(scale)
        height, width = template.shape[:2]
        if picture.shape[0] < height or picture.shape[1] < width:
            return None
        image = picture.astype(np.float32)
        scores = np.asarray(cv2.matchTemplate(image, template, cv2.TM_CCORR_NORMED, mask=mask), np.float32)
        scores[~np.isfinite(scores)] = 0  # a uniform patch has no defined correlation
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < self._settings.match_min:
            return None
        patch = image[y : y + height, x : x + width]
        error = float(np.asarray(cv2.matchTemplate(patch, template, cv2.TM_SQDIFF, mask=mask))[0, 0])
        if not np.isfinite(error) or error / np.count_nonzero(mask) > self._settings.error_max:
            return None
        peak_x, peak_y = refine_peak(scores, x, y)
        return peak_x + width // 2, peak_y + height // 2

    def _fits(self, scale: tuple[float, float]) -> bool:
        """False for a client so small that the sprite would shrink to nothing (a window being minimised)."""
        height, width = self._sprite.shape[:2]
        return round(width * scale[0]) >= 1 and round(height * scale[1]) >= 1

    def _prepared(self, scale: tuple[float, float]) -> tuple[FloatImage, FloatImage]:
        """The sprite's colours and its mask as float images at ``scale`` (built once per scale)."""
        if scale != self._scale:
            sprite = self._scaled(scale)
            self._template = np.ascontiguousarray(sprite[..., :ALPHA]).astype(np.float32)
            self._mask = np.asarray(cv2.merge([sprite[..., ALPHA]] * 3)).astype(np.float32)
            self._scale = scale
        return self._template, self._mask

    def _scaled(self, scale: tuple[float, float]) -> Image:
        epsilon = self._settings.scale_epsilon
        if abs(scale[0] - REFERENCE_SCALE) <= epsilon and abs(scale[1] - REFERENCE_SCALE) <= epsilon:
            return self._sprite
        shrinking = scale[0] < REFERENCE_SCALE or scale[1] < REFERENCE_SCALE
        interpolation = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
        resized = cv2.resize(self._sprite, None, fx=scale[0], fy=scale[1], interpolation=interpolation)
        return np.asarray(resized, np.uint8)


def refine_peak(scores: FloatImage, x: int, y: int) -> tuple[float, float]:
    """The peak at ``(x, y)`` moved by a parabola through its neighbours, per axis, as the legacy bot moves it.

    The legacy bot subtracts the parabola's shift, where the top of the
    parabola lies at ``x + shift``. The game draws the marker on whole
    pixels, so on real pictures the step moves a position by 0.05 px at most
    and its sign hardly matters; it is kept so that positions equal the
    legacy ones exactly. Changing it is a change of its own
    (``docs/port-backlog.md``).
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
    if abs(curve) <= PARABOLA_FLAT:
        return 0.0
    return (before - after) / curve
