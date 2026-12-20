"""One reading of the strip, on recorded panels: which frames go in, dips, when the panel counts as gone."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.captcha.reader import MODEL_H, MODEL_W, READ_FRAMES, crop_strip
from maple_solver.lie_detector.panel import STRIP_THRESHOLD, PanelFinder, strip_box, strip_score
from maple_solver.lie_detector.strips import (
    MIN_READ_FRAMES,
    PANEL_CHECK_EVERY,
    PANEL_GONE_CHECKS,
    ReadEnd,
    StripReading,
    next_low_checks,
)

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _panel(name="panel_58s.jpg", at=(380, 290)):
    frame = _scene()
    crop = cv2.imread(str(FIX / name))
    assert crop is not None
    frame[at[1] : at[1] + crop.shape[0], at[0] : at[0] + crop.shape[1]] = crop
    return frame


PANEL = _panel()
EMPTY = _scene()
AT = PanelFinder().find(PANEL).at
assert AT is not None


def _frames(count, low_checks=frozenset()):
    """COUNT frames of the panel, the client alone on the strip checks numbered in LOW_CHECKS (from 1)."""
    frames = []
    for number in range(1, count + 1):
        checked = number % PANEL_CHECK_EVERY == 0
        frames.append(EMPTY if checked and number // PANEL_CHECK_EVERY in low_checks else PANEL)
    return frames


def _feed(reading, frames):
    steps = []
    for frame in frames:
        step = reading.add(frame)
        steps.append(step)
        if step.gone or step.full:
            break
    return steps


def test_a_reading_takes_read_frames_strips_in_a_row():
    reading = StripReading(AT)
    steps = _feed(reading, _frames(200))
    assert len(steps) == READ_FRAMES
    assert steps[-1].full
    assert not any(step.full for step in steps[:-1])
    assert len(reading.crops) == READ_FRAMES
    assert reading.crops[0].shape == (MODEL_H, MODEL_W, 3)
    assert np.array_equal(reading.crops[0], crop_strip(PANEL, strip_box(AT)))
    assert reading.enough
    assert reading.end is ReadEnd.FRAMES


def test_the_strip_is_checked_every_few_frames_only():
    steps = _feed(StripReading(AT), _frames(12))
    checked = [step.frame for step in steps if step.score is not None]
    assert checked == [PANEL_CHECK_EVERY, 2 * PANEL_CHECK_EVERY]
    assert all(step.score is None or step.score >= STRIP_THRESHOLD for step in steps)
    assert [step.frame for step in steps] == list(range(1, 13))
    assert not any(step.dipped for step in steps)


def test_a_short_dip_keeps_the_reading_and_leaves_the_covered_frames_out():
    reading = StripReading(AT)
    steps = _feed(reading, _frames(60, low_checks={2, 3}))  # two low checks, then the strip is back
    assert not any(step.gone for step in steps)
    dipped = [step for step in steps if step.dipped]
    assert [step.frame for step in dipped] == [10, 15]
    assert [step.low_checks for step in dipped] == [1, 2]
    assert dipped[0].score == strip_score(EMPTY, AT) < STRIP_THRESHOLD
    assert [step.frame for step in steps if step.crop is None] == list(range(10, 20))
    assert len(reading.crops) == 50
    assert reading.end is ReadEnd.TIME


def test_a_lasting_drop_means_the_panel_moved_or_went():
    reading = StripReading(AT)
    steps = _feed(reading, _frames(60, low_checks={1, 2, 3, 4}))
    assert steps[-1].gone
    assert steps[-1].frame == PANEL_GONE_CHECKS * PANEL_CHECK_EVERY
    assert steps[-1].low_checks == PANEL_GONE_CHECKS
    assert steps[-1].score is not None
    assert steps[-1].crop is None
    assert sum(step.dipped for step in steps) == PANEL_GONE_CHECKS
    assert len(reading.crops) == PANEL_CHECK_EVERY - 1


def test_a_high_check_starts_the_count_of_low_ones_again():
    steps = _feed(StripReading(AT), _frames(60, low_checks={1, 2, 4, 5, 7, 8}))
    assert not any(step.gone for step in steps)


@pytest.mark.parametrize("count", [0, MIN_READ_FRAMES - 1])
def test_too_few_strips_are_not_enough_to_read(count):
    reading = StripReading(AT)
    _feed(reading, _frames(count))
    assert not reading.enough
    assert reading.end is ReadEnd.TIME


def test_the_fewest_strips_that_are_enough():
    reading = StripReading(AT)
    _feed(reading, _frames(MIN_READ_FRAMES))
    assert reading.enough
    assert reading.end is ReadEnd.TIME


def test_the_low_check_count_goes_up_and_back_to_zero():
    assert next_low_checks(0, 0.5) == 1
    assert next_low_checks(2, 0.5) == 3
    assert next_low_checks(2, STRIP_THRESHOLD) == 0
    assert next_low_checks(5, 1.0) == 0
    assert next_low_checks(1, float("nan")) == 2
    assert ReadEnd.FRAMES == "frames"
    assert ReadEnd.TIME == "time"
