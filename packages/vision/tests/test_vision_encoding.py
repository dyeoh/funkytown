"""Frames as JPEG and PNG files."""

import cv2
import numpy as np
import pytest
from maple_vision.encoding import encode_jpeg, encode_png
from maple_vision.frames import FrameBuffer, Image


def picture() -> Image:
    rows, columns = np.mgrid[0:48, 0:64]
    return np.dstack([rows * 4, columns * 3, rows + columns]).astype(np.uint8)


def decode(data: bytes) -> Image:
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)  # type: ignore[return-value]


def test_a_png_gives_back_the_same_pixels():
    assert np.array_equal(decode(encode_png(picture())), picture())


def test_a_jpeg_is_close_and_smaller_at_a_lower_quality():
    good, poor = encode_jpeg(picture(), 95), encode_jpeg(picture(), 5)
    assert np.abs(decode(good).astype(int) - picture()).mean() < 3
    assert len(poor) < len(good)


def test_a_shared_read_only_frame_and_a_part_of_it_can_be_encoded():
    frame = FrameBuffer().publish(picture(), 0.0)
    part = frame.image[10:20, 30:45]
    assert np.array_equal(decode(encode_png(part)), part)


def test_an_empty_image_and_a_failed_encoding_are_errors(monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match="empty"):
        encode_png(picture()[:0])
    monkeypatch.setattr(cv2, "imencode", lambda *_args: (False, None))
    with pytest.raises(ValueError, match="could not encode"):
        encode_jpeg(picture(), 80)
