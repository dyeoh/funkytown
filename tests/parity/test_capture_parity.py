"""Parity: the new capture rules (``maple_vision``) against the legacy capture's.

The legacy side is ``legacy_capture_reference``, a frozen verbatim copy of the pure
rules of ``src/modules/capture.py`` and ``src/modules/capture_stats.py`` at
``legacy-baseline`` (main @ c59e09e6). The live legacy copies were deleted when the
legacy bot adopted ``maple_vision`` (ADR-0009).

Gate (docs/port-backlog.md, R1 capture): the same images are dropped; the same tiles
are judged torn on real images from the VMs; the same rates and ages are reported for
the same timeline.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_vision.capture import stats as new_stats
from maple_vision.capture import unwritten as new

from . import legacy_capture_reference as legacy

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "capture"
SEEDS = range(6)


def _bgra(bgr: np.ndarray) -> np.ndarray:
    return np.dstack([bgr, np.full(bgr.shape[:2], 255, np.uint8)])


def _pair(name: str) -> tuple[np.ndarray, np.ndarray]:
    """(before, flagged) of a real pair saved by a VM's capture, as BGRA."""
    before = cv2.imread(str(FIXTURES / f"{name}_before.png"))
    flagged = cv2.imread(str(FIXTURES / f"{name}_flagged.png"))
    assert before is not None, name
    assert flagged is not None, name
    return _bgra(before), _bgra(flagged)


def _random_image(rng: np.random.Generator, unwritten: bool) -> np.ndarray:
    image = rng.integers(1, 255, size=(64, 96, 4), dtype=np.uint8)
    image[..., 3] = 255
    if unwritten:
        top, left = int(rng.integers(0, 48)), int(rng.integers(0, 64))
        image[top : top + 16, left : left + 32] = 0
    return image


def test_the_constants_were_carried_over():
    assert (new.ALPHA_STRIDE, new.MAX_STREAK) == (legacy.TORN_STRIDE, legacy.TORN_MAX_STREAK)
    assert (new.TILE_W, new.TILE_H) == (legacy.TILE_W, legacy.TILE_H)
    assert (new.TILE_CONTENT_MIN, new.FADE_SHARE) == (legacy.TILE_CONTENT_MIN, legacy.FADE_SHARE)
    # legacy only counted black tiles; the new path does not run the rule per image
    assert legacy.DROP_BLACK_TILES is False


@pytest.mark.parametrize("seed", SEEDS)
def test_the_same_images_are_judged_unwritten(seed: int):
    rng = np.random.default_rng(seed)
    for _ in range(200):
        image = _random_image(rng, unwritten=bool(rng.integers(0, 2)))
        if rng.integers(0, 10) == 0:
            image[..., 3] = 0  # transparent throughout: the window's own convention
        assert new.has_unwritten_pixels(image) == legacy.has_unwritten_pixels(image)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_same_images_are_dropped_including_the_ten_in_a_row_limit(seed: int):
    rng = np.random.default_rng(seed)
    camera, gate = legacy.LegacyCamera(), new.UnwrittenGate()
    bad_share = (0.15, 0.5, 0.9, 0.97, 1.0, 0.0)[seed]  # from the VMs' 15% up to a stuck session
    for step in range(400):
        image = _random_image(rng, unwritten=bool(rng.random() < bad_share))
        assert gate.rejects(image) == camera._skip_torn(image, 0, 0), f"image {step}"
    assert gate.dropped == camera.torn["alpha"]


@pytest.mark.parametrize(("name", "torn"), [("tear", 60), ("dark_scene", 2)])
def test_the_same_tiles_are_judged_torn_on_real_images(name: str, torn: int):
    # tear: a zero-alpha image from Maple2 (a real unfinished copy). dark_scene: a pair from
    # Maple that the black-tile rule flags although nothing is wrong (why it only ever counted).
    before, flagged = _pair(name)
    for x, y in ((0, 0), (1, 7), (8, 31), (5, 3)):  # the client area's place in the window image
        old = legacy.torn_tiles(flagged, x, y, legacy.tile_centres(flagged, x, y),
                                legacy.tile_centres(before, x, y))
        ours = new.torn_tiles(flagged, x, y, new.tile_centres(flagged, x, y),
                              new.tile_centres(before, x, y))
        assert ours == old, (x, y)
        assert np.array_equal(new.tile_centres(flagged, x, y), legacy.tile_centres(flagged, x, y))
    aligned = new.torn_tiles(flagged, 0, 0, new.tile_centres(flagged, 0, 0), new.tile_centres(before, 0, 0))
    assert aligned == torn


def test_a_fade_and_a_missing_history_are_not_tears_on_either_side():
    before, _flagged = _pair("tear")
    faded = before.copy()
    faded[..., :3] = 0
    for module in (legacy, new):
        centres, previous = module.tile_centres(faded, 0, 0), module.tile_centres(before, 0, 0)
        assert module.torn_tiles(faded, 0, 0, centres, previous) == 0
        assert module.torn_tiles(faded, 0, 0, centres, None) == 0
        assert module.torn_tiles(faded, 0, 0, centres, previous[:-1]) == 0  # the window was resized


@pytest.mark.parametrize("seed", SEEDS)
def test_the_same_rate_and_image_ages_are_reported_for_the_same_timeline(seed: int):
    rng = np.random.default_rng(seed)
    clock = FakeClock(500.0)
    old = legacy.CaptureStats(report_every_s=60.0, clock=clock.now, log=lambda line: None)
    ours = new_stats.CaptureStats(report_every_s=60.0, clock=clock)
    while clock.now() < 560.0:
        clock.advance(float(rng.uniform(0.02, 0.05)))  # an image every 20 to 50 ms
        captured_at = clock.now() - float(rng.uniform(0.005, 0.08))  # 5 to 80 ms old when it reaches us
        old.tick()
        old.image(captured_at)
        ours.published(captured_at, handed_at=clock.now())

    assert old.maybe_report("wgc_window") is True
    snapshot = ours.close_window("wgc")
    assert snapshot is not None
    assert snapshot.window_s == old.snapshot["window_s"]
    assert snapshot.images_per_s == old.snapshot["images_per_s"]
    assert snapshot.age_ms_p50 == old.snapshot["age_ms_p50"]
    assert snapshot.age_ms_p95 == old.snapshot["age_ms_p95"]


def test_an_empty_window_reports_no_rate_on_either_side():
    clock = FakeClock()
    old = legacy.CaptureStats(report_every_s=10.0, clock=clock.now, log=lambda line: None)
    ours = new_stats.CaptureStats(report_every_s=10.0, clock=clock)
    clock.advance(10.0)
    old.maybe_report("wgc_window")
    snapshot = ours.close_window("wgc")
    assert snapshot is not None
    assert snapshot.images_per_s == old.snapshot["images_per_s"] == 0.0
    assert old.snapshot["age_ms_p50"] is None  # legacy reported "no value"; the new snapshot reports 0.0
    assert snapshot.age_ms_p50 == 0.0
