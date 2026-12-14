"""Budgets of the capture frame path on a full-size image (docs/standards/performance.md)."""

from __future__ import annotations

import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_devtools.bench import budget_limit, micros_per_call
from maple_vision.capture.backend import ClientGeometry, FakeBackend, RawImage, crop_client
from maple_vision.capture.service import CaptureService
from maple_vision.capture.unwritten import UnwrittenGate
from maple_vision.frames import FrameBuffer

pytestmark = pytest.mark.bench

CLIENT = ClientGeometry(width=1366, height=768, offset_x=8, offset_y=31)
CALLS = 200  # each call moves megabytes: fewer calls per round than the default


def _window_image() -> np.ndarray:
    rng = np.random.default_rng(7)
    image = rng.integers(0, 255, size=(768 + 39, 1366 + 16, 4), dtype=np.uint8)
    image[..., 3] = 255
    return image


def test_callback_crop_copy_and_unwritten_check():
    window_image = _window_image()
    gate = UnwrittenGate()

    def callback() -> None:
        client = crop_client(window_image, CLIENT)
        assert client is not None
        gate.rejects(client)

    assert micros_per_call(callback, calls=CALLS) <= budget_limit("capture.callback")


def test_worker_turn_convert_and_publish():
    clock = FakeClock()
    backend = FakeBackend(CLIENT)
    service = CaptureService(lambda: backend, FrameBuffer(), clock=clock)
    service.step()  # opens the backend
    pixels = crop_client(_window_image(), CLIENT)
    assert pixels is not None
    raw = RawImage(pixels, 0.0)

    def turn() -> None:
        service._hand_over(raw)
        service.step()

    assert micros_per_call(turn, calls=CALLS) <= budget_limit("capture.convert_publish")
