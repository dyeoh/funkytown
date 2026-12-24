"""Pictures as files: what the local API sends of a frame (ADR-0007).

The image is only read, so a frame that other threads share needs no copy first. OpenCV
releases the interpreter while it encodes: a caller on another thread does not hold up the bot.
"""

from __future__ import annotations

import cv2

from .frames import Image


def encode_jpeg(image: Image, quality: int) -> bytes:
    """``image`` (BGR or grey) as a JPEG file; ``quality`` is 1 to 100."""
    return _encode(".jpg", image, (cv2.IMWRITE_JPEG_QUALITY, quality))


def encode_png(image: Image) -> bytes:
    """``image`` (BGR, BGRA or grey) as a PNG file, without loss."""
    return _encode(".png", image, ())


def _encode(suffix: str, image: Image, options: tuple[int, ...]) -> bytes:
    if image.size == 0:
        raise ValueError("an empty image has no picture")
    encoded, data = cv2.imencode(suffix, image, options)
    if not encoded:
        raise ValueError(f"OpenCV could not encode the image as {suffix}")
    return data.tobytes()
