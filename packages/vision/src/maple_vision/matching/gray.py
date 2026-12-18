"""The grayscale every match runs on, converted once per image."""

from __future__ import annotations

import cv2

from ..frames import Image, as_image


def to_gray(image: Image) -> Image:
    """``image`` (BGR or BGRA) in grayscale, as OpenCV's BGR-to-gray conversion gives it."""
    return as_image(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))


class GrayCache:
    """The grayscale of the last image asked for, kept together with that image.

    Several matches on one frame share one conversion. The cache holds the
    image itself, not its ``id()``: the id of a freed image is given to the
    next one, which would then get the old image's grayscale (legacy #44).
    Image and grayscale are kept as one tuple, so a reader on another thread
    never pairs the image of one conversion with the grayscale of another.
    """

    def __init__(self) -> None:
        self._last: tuple[Image, Image] | None = None

    def gray(self, image: Image) -> Image:
        """The grayscale of ``image``: converted now, or kept from the last call with this very image."""
        last = self._last
        if last is not None and last[0] is image:
            return last[1]
        converted = to_gray(image)
        self._last = (image, converted)
        return converted

    @property
    def empty(self) -> bool:
        """True before the first conversion and after ``clear``."""
        return self._last is None

    def clear(self) -> None:
        """Forget the last image, so the next call converts."""
        self._last = None
