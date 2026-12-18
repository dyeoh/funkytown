"""Templates and offsets authored at the reference client size, resized to the client in use.

Templates are cut at the reference client (1366x768). On a client of another
size an unscaled template silently finds nothing, so a template is resized by
the client's scale before it is matched. ``scale`` is the client's size over
the reference size, per axis: ``(scale_x, scale_y)``.
"""

from __future__ import annotations

import cv2

from ..frames import Image, as_image

Scale = tuple[float, float]
REFERENCE_SCALE: Scale = (1.0, 1.0)
SCALE_EPSILON = 0.01  # a client this close to the reference size uses its templates as they are


def at_reference(scale: Scale) -> bool:
    """True if ``scale`` is within ``SCALE_EPSILON`` of the reference size on both axes."""
    return abs(scale[0] - REFERENCE_SCALE[0]) <= SCALE_EPSILON and abs(scale[1] - REFERENCE_SCALE[1]) <= SCALE_EPSILON


def resize_template(template: Image, scale: Scale, interpolation: int | None = None) -> Image:
    """``template`` resized by ``scale``.

    The default interpolation is area averaging when either axis shrinks
    and bilinear when both grow. Nearest-neighbour looks tempting for the
    tiny minimap masks, but measured worse: over a 0.85x to 1.35x sweep its
    worst true-positive score was 0.582 for the player and 0.745 for the
    rune, against 0.794 and 0.820 bilinear (legacy measurement).
    """
    if interpolation is None:
        shrinking = scale[0] < REFERENCE_SCALE[0] or scale[1] < REFERENCE_SCALE[1]
        interpolation = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
    return as_image(cv2.resize(template, None, fx=scale[0], fy=scale[1], interpolation=interpolation))


def scale_offset(offset_x: float, offset_y: float, scale: Scale) -> tuple[int, int]:
    """An offset in reference pixels (from a match to a button, say) in client pixels, rounded."""
    return round(offset_x * scale[0]), round(offset_y * scale[1])


class TemplateScaler:
    """Resizes templates to the client and keeps each resize for the next match.

    A bot matches a handful of templates against one client size, many
    times a second, so each resize is done once. An entry is found by the
    template's ``id()`` and shape, the scale and the interpolation, and
    holds the template itself as well: while it is held its id cannot be
    given to another array, so a new template never gets an old one's
    resize. The entries are never dropped; templates are few and live as
    long as the bot.
    """

    def __init__(self) -> None:
        self._resized: dict[tuple[int, tuple[int, ...], float, float, int | None], tuple[Image, Image]] = {}

    def scaled(self, template: Image, scale: Scale, interpolation: int | None = None) -> Image:
        """``template`` at ``scale``: the template itself at the reference size, else its kept resize."""
        if at_reference(scale):
            return template
        key = (id(template), template.shape, scale[0], scale[1], interpolation)
        kept = self._resized.get(key)
        if kept is not None and kept[0] is template:
            return kept[1]
        resized = resize_template(template, scale, interpolation)
        self._resized[key] = (template, resized)
        return resized
