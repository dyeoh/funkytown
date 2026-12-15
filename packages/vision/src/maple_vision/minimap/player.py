"""Finding the player's marker on the minimap picture.

The marker is the game's own sprite (``Map/MapHelper.img/minimap/user``), drawn
on top of every other marker. Only the sprite's own pixels are compared, with
its alpha as the mask: a grey 10x10 template that included the pixels around
the dot lost about 23% of positions to the summon markers that sit next to it.
On 600 recorded minimaps the true marker scored at least 0.98 with an error of
at most 6.8e7; everything else scored at most 0.865 with an error of at least
4.5e8 (2026-11-30). The two limits below sit between those.

At the very end of a map the game clips the marker at the minimap's frame, and
a marker that is not whole inside the picture cannot match. When the whole
marker is not found, a marker that hangs over an edge by at most half is looked
for (``PlayerMatcher._cut_by_edge``). On 665 recorded minimaps (2026-12-15) a
clipped marker scored at least 0.979 over its visible part with an error of at
most 6.9e7; everything else scored at most 0.888 with an error of at least
3.4e8.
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
PROPOSAL_SLACK = 0.01  # a place proposed along an edge is measured exactly if its rough score is this close


@dataclass(frozen=True, slots=True)
class MatchSettings:
    """Limits of the marker match."""

    match_min: float = 0.93  # masked normalised correlation
    error_max: float = 1.7e8  # masked squared difference per masked value
    scale_epsilon: float = 0.01  # a client this close to the reference size uses the sprite as it is
    edge_match_min: float = 0.93  # the same two measures, over the visible part of a marker an edge cuts
    edge_error_max: float = 1.5e8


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


@dataclass(frozen=True, slots=True)
class _EdgeKernels:
    """What a padded picture is correlated with to score a marker that hangs over an edge."""

    weighted: FloatImage  # sprite colours times the squared mask
    mask_squared: FloatImage
    sprite_energy: FloatImage  # (sprite colours times the mask) squared
    reach: tuple[int, int]  # how far the marker may hang over, per axis: half of it


class PlayerMatcher:
    """Matches the marker sprite on minimap pictures. Used by one thread."""

    def __init__(self, sprite_bgra: Image, settings: MatchSettings | None = None) -> None:
        if sprite_bgra.ndim != COLOUR_IMAGE_DIMS or sprite_bgra.shape[2] != BGRA_CHANNELS or sprite_bgra.size == 0:
            raise ValueError(f"the marker sprite must be a BGRA image, not one of shape {sprite_bgra.shape}")
        if not sprite_bgra[..., ALPHA].any():
            raise ValueError("the marker sprite is transparent everywhere: there is nothing to match")
        self._sprite = sprite_bgra
        self._settings = settings or MatchSettings()
        self._scale: tuple[float, float] | None = None
        self._template: FloatImage = np.zeros((1, 1, 3), np.float32)
        self._mask: FloatImage = np.zeros((1, 1, 3), np.float32)
        self._edge = _edge_kernels(self._template, self._mask)
        self._visible_for: tuple[int, int] | None = None  # the picture size ``_visible`` was built for
        self._visible: FloatImage = np.zeros((1, 1), np.float32)

    def match(
        self, picture: Image, scale: tuple[float, float] = (REFERENCE_SCALE, REFERENCE_SCALE)
    ) -> tuple[float, float] | None:
        """``(x, y)`` centre of the marker in ``picture``, or None if it is not there.

        ``scale`` is the client's size over the reference size, per axis; the
        sprite is resized to it once and kept. A marker the picture's edge
        cuts by at most half is found too; its centre then lies up to the
        edge itself.
        """
        if not self._fits(scale):
            return None
        template, mask = self._prepared(scale)
        height, width = template.shape[:2]
        if picture.shape[0] < height or picture.shape[1] < width:
            return None
        image = picture.astype(np.float32)
        whole = self._whole(image, template, mask)
        if whole is not None:
            return whole
        return self._cut_by_edge(image, template, mask)

    def _whole(self, image: FloatImage, template: FloatImage, mask: FloatImage) -> tuple[float, float] | None:
        """Centre of a marker that lies whole inside ``image``: the legacy match, unchanged."""
        height, width = template.shape[:2]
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

    def _cut_by_edge(self, image: FloatImage, template: FloatImage, mask: FloatImage) -> tuple[float, float] | None:
        """Centre of a marker that hangs over an edge of ``image`` by at most half, or None.

        ``_overhangs`` proposes the best place along each edge. A place is
        accepted by the two measures of the whole match, taken over the part
        of the marker that is inside the picture; the best-scoring proposal
        that passes wins, so a look-alike on one edge does not hide the
        marker on another. No sub-pixel step: the game draws the marker on
        whole pixels.
        """
        height, width = template.shape[:2]
        for place in self._overhangs(image):
            if self._accepted_at(image, template, mask, place):
                return float(place[0] + width // 2), float(place[1] + height // 2)
        return None

    def _accepted_at(self, image: FloatImage, template: FloatImage, mask: FloatImage, place: tuple[int, int]) -> bool:
        """True if the part of the marker inside ``image``, with its top-left at ``place``, passes both limits."""
        left, top = place
        height, width = template.shape[:2]
        rows = slice(max(top, 0), min(top + height, image.shape[0]))
        columns = slice(max(left, 0), min(left + width, image.shape[1]))
        inside = (slice(rows.start - top, rows.stop - top), slice(columns.start - left, columns.stop - left))
        seen, seen_mask = np.ascontiguousarray(template[inside]), np.ascontiguousarray(mask[inside])
        masked_values = int(np.count_nonzero(seen_mask))
        if masked_values == 0:
            return False
        patch = np.ascontiguousarray(image[rows, columns])
        score = float(np.asarray(cv2.matchTemplate(patch, seen, cv2.TM_CCORR_NORMED, mask=seen_mask))[0, 0])
        if not np.isfinite(score) or score < self._settings.edge_match_min:
            return False
        error = float(np.asarray(cv2.matchTemplate(patch, seen, cv2.TM_SQDIFF, mask=seen_mask))[0, 0])
        if not np.isfinite(error):
            return False
        return error / masked_values <= self._settings.edge_error_max

    def _overhangs(self, image: FloatImage) -> list[tuple[int, int]]:
        """The best place per edge where the marker hangs over it, best first: its top-left, negative over left or top.

        The picture is padded with zeros by the marker's reach. A place's
        masked correlation over the visible part is then three plain
        correlations: zeros add nothing to the shared term or to the
        picture's energy, and the sprite's energy over the visible part
        depends only on the picture's size (kept between calls). Only the
        four bands of places along the edges are computed. These scores are
        rough (another arithmetic than the masked match): a place is given
        when its score comes within ``PROPOSAL_SLACK`` of the limit, and is
        measured exactly by ``_accepted_at``.
        """
        reach_x, reach_y = self._edge.reach
        padded = np.asarray(
            cv2.copyMakeBorder(image, reach_y, reach_y, reach_x, reach_x, cv2.BORDER_CONSTANT, value=(0, 0, 0)),
            np.float32,
        )
        squared = padded * padded
        visible = self._visible_energy(image.shape[0], image.shape[1])
        rows, columns = visible.shape[:2]
        bands = (
            (slice(0, reach_y), slice(0, columns)),  # over the top
            (slice(rows - reach_y, rows), slice(0, columns)),  # over the bottom
            (slice(0, rows), slice(0, reach_x)),  # over the left
            (slice(0, rows), slice(columns - reach_x, columns)),  # over the right
        )
        proposals: list[tuple[float, tuple[int, int]]] = []
        for band in bands:
            if band[0].start == band[0].stop or band[1].start == band[1].stop:
                continue  # a marker one pixel thin has no half to hang over
            score, x, y = self._band_peak(padded, squared, visible, band)
            if score >= self._settings.edge_match_min - PROPOSAL_SLACK:
                proposals.append((score, (x - reach_x, y - reach_y)))
        proposals.sort(reverse=True)
        return [place for _, place in proposals]

    def _band_peak(
        self, padded: FloatImage, squared: FloatImage, visible: FloatImage, band: tuple[slice, slice]
    ) -> tuple[float, int, int]:
        """``(score, x, y)`` of the best place in one band of places on the padded picture."""
        height, width = self._template.shape[:2]
        place_rows, place_columns = band
        area = (
            slice(place_rows.start, place_rows.stop + height - 1),
            slice(place_columns.start, place_columns.stop + width - 1),
        )
        shared = np.asarray(cv2.matchTemplate(padded[area], self._edge.weighted, cv2.TM_CCORR), np.float32)
        energy = np.asarray(cv2.matchTemplate(squared[area], self._edge.mask_squared, cv2.TM_CCORR), np.float32)
        product = visible[band] * energy
        scores = np.zeros_like(shared)
        np.divide(shared, np.sqrt(np.maximum(product, 0)), out=scores, where=product > 0)
        scores[~np.isfinite(scores)] = 0
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        return float(score), x + place_columns.start, y + place_rows.start

    def _visible_energy(self, height: int, width: int) -> FloatImage:
        """The sprite's energy over its visible part, for every place on a padded picture of this size."""
        if self._visible_for != (height, width):
            reach_x, reach_y = self._edge.reach
            inside = np.zeros((height + 2 * reach_y, width + 2 * reach_x, 3), np.float32)
            inside[reach_y : reach_y + height, reach_x : reach_x + width] = 1
            self._visible = np.asarray(cv2.matchTemplate(inside, self._edge.sprite_energy, cv2.TM_CCORR), np.float32)
            self._visible_for = (height, width)
        return self._visible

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
            self._edge = _edge_kernels(self._template, self._mask)
            self._visible_for = None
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


def _edge_kernels(template: FloatImage, mask: FloatImage) -> _EdgeKernels:
    mask_squared = mask * mask
    height, width = template.shape[:2]
    return _EdgeKernels(
        weighted=np.asarray(template * mask_squared, np.float32),
        mask_squared=mask_squared,
        sprite_energy=np.asarray(template * template * mask_squared, np.float32),
        reach=(width // 2, height // 2),
    )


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
