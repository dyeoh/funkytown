"""Budgets of the capture frame path, the minimap tracker and template matching (docs/standards/performance.md)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_devtools.bench import budget_limit, micros_per_call
from maple_vision.capture.backend import ClientGeometry, FakeBackend, RawImage, crop_client
from maple_vision.capture.service import CaptureService
from maple_vision.capture.unwritten import UnwrittenGate
from maple_vision.frames import FrameBuffer
from maple_vision.matching.gray import to_gray
from maple_vision.matching.region import crop
from maple_vision.matching.search import find_all
from maple_vision.minimap.box import Box
from maple_vision.minimap.finder import find_border
from maple_vision.minimap.player import PlayerMatcher

pytestmark = pytest.mark.bench

CLIENT = ClientGeometry(width=1366, height=768, offset_x=8, offset_y=31)
CALLS = 200  # each call moves megabytes: fewer calls per round than the default
SEARCH_CALLS = 20
MICROS_PER_MS = 1000.0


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


def _marker() -> np.ndarray:
    sprite = np.zeros((10, 10, 4), np.uint8)
    cv2.circle(sprite, (5, 5), 4, (20, 60, 90, 255), -1)
    cv2.circle(sprite, (5, 5), 3, (40, 220, 255, 255), -1)
    return sprite


def test_player_marker_match_on_a_minimap_picture():
    sprite = _marker()
    picture = np.random.default_rng(7).integers(20, 90, size=(72, 237, 3), dtype=np.uint8)
    picture[30:40, 60:70][sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    matcher = PlayerMatcher(sprite)
    assert matcher.match(picture) is not None

    def match() -> None:
        matcher.match(picture)

    assert micros_per_call(match, calls=CALLS) / MICROS_PER_MS <= budget_limit("vision.player_match")


def test_player_marker_match_when_the_whole_marker_is_not_there():
    matcher = PlayerMatcher(_marker())
    picture = np.random.default_rng(7).integers(20, 90, size=(72, 237, 3), dtype=np.uint8)
    assert matcher.match(picture) is None  # the whole search, then the search along the edges

    def match() -> None:
        matcher.match(picture)

    assert micros_per_call(match, calls=CALLS) / MICROS_PER_MS <= budget_limit("vision.player_match_edge")


def test_border_search_when_the_cursor_has_cut_the_border():
    area = np.random.default_rng(7).integers(0, 120, size=(256, 683, 3), dtype=np.uint8)
    cv2.rectangle(area, (7, 68), (250, 146), (230, 230, 230), 2)
    area[60:75, 50:75] = 40  # the cursor on the top line: no closed ring, so the sides are searched
    assert find_border(area, plausible_only=True) is not None

    def search() -> None:
        find_border(area, plausible_only=True)

    assert micros_per_call(search, calls=SEARCH_CALLS) / MICROS_PER_MS <= budget_limit("vision.minimap_find")


def _client_gray() -> np.ndarray:
    return np.random.default_rng(7).integers(0, 255, size=(768, 1366), dtype=np.uint8)


def _stamped(gray: np.ndarray, template: np.ndarray, x: int, y: int) -> None:
    height, width = template.shape[:2]
    gray[y : y + height, x : x + width] = template


def test_match_on_the_whole_client():
    client = np.random.default_rng(7).integers(0, 255, size=(768, 1366, 3), dtype=np.uint8)
    template = np.random.default_rng(8).integers(0, 255, size=(22, 28), dtype=np.uint8)  # the menu icon's size
    client[700:722, 550:578] = template[..., None]
    assert find_all(to_gray(client), template, threshold=0.9)

    def match() -> None:
        find_all(to_gray(client), template, threshold=0.9)

    assert micros_per_call(match, calls=SEARCH_CALLS) / MICROS_PER_MS <= budget_limit("vision.match_frame")


def test_match_in_the_centre_region():
    gray = _client_gray()
    template = np.random.default_rng(8).integers(0, 255, size=(29, 82), dtype=np.uint8)  # the revive dialog's size
    _stamped(gray, template, 600, 400)
    centre = Box(341, 192, 1024, 576)  # the middle half of each axis, as the revive check
    assert find_all(crop(gray, centre), template, threshold=0.75)

    def match() -> None:
        find_all(crop(gray, centre), template, threshold=0.75)

    assert micros_per_call(match, calls=SEARCH_CALLS) / MICROS_PER_MS <= budget_limit("vision.match_region")


def test_sprite_match_in_a_region():
    gray = _client_gray()
    sprite = np.zeros((26, 83, 4), np.uint8)  # the OK button's size
    sprite[..., :3] = np.random.default_rng(8).integers(0, 255, size=(26, 83, 1), dtype=np.uint8)
    sprite[2:-2, 2:-2, 3] = 255  # rounded corners: transparent
    inside = sprite[..., 3] > 0
    gray[420:446, 700:783][inside] = sprite[..., 0][inside]
    region = Box(341, 192, 1024, 576)
    assert find_all(crop(gray, region), sprite, threshold=0.9)

    def match() -> None:
        find_all(crop(gray, region), sprite, threshold=0.9)

    assert micros_per_call(match, calls=SEARCH_CALLS) / MICROS_PER_MS <= budget_limit("vision.match_sprite")
