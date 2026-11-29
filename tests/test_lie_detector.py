"""Lie Detector panel detection by layout (v255, Maple/Maple2 recordings 2026-11-29)."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection.lie_detector import (
    MATCH_THRESHOLD, CaptchaDetector, find_panel, input_point, layout_score, strip_box,
)

FIX = Path(__file__).parent / 'fixtures'
# fixture -> panel top-left inside the crop
PANELS = {
    'panel_58s.jpg': (23, 20),      # Maple2: blue panel, yellow text, yellow-green strip
    'panel_10s.jpg': (23, 20),
    'panel_green.jpg': (20, 20),    # Maple: green panel, red text, dark strip
    'panel_tan.jpg': (20, 20),      # Maple: tan panel, purple text, cyan strip, "Ntimes left"
    'panel_red.jpg': (20, 20),      # Maple: red panel, blue text, white strip
}


def _scene(seed=0):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _paste(frame, crop_name, at):
    crop = cv2.imread(str(FIX / 'lie_detector' / crop_name))
    x, y = at
    frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


@pytest.mark.parametrize('name', sorted(PANELS))
@pytest.mark.parametrize('at', [(380, 290), (1060, 20), (60, 480)])
def test_every_look_is_found_anywhere(name, at):
    frame = _paste(_scene(), name, at)
    score, loc = find_panel(frame)
    expected = (at[0] + PANELS[name][0], at[1] + PANELS[name][1])
    assert score >= MATCH_THRESHOLD
    assert abs(loc[0] - expected[0]) <= 2 and abs(loc[1] - expected[1]) <= 2


@pytest.mark.parametrize('name', ['h2.jpg', 'h3.jpg', 'h31.jpg', 'h35.jpg'])
def test_ordinary_frames_stay_low(name):
    frame = _paste(_scene(), Path('..') / 'meso_cap' / name, (1066, 380))
    assert find_panel(frame)[0] < MATCH_THRESHOLD


def test_damage_number_wall_is_not_a_panel():
    # sharp edges everywhere but no flat panel margins (Maple2 clip, frame 910)
    frame = _paste(_scene(), 'damage_wall.jpg', (839, 52))
    assert find_panel(frame)[0] < MATCH_THRESHOLD


def test_strip_and_click_point_follow_the_panel():
    assert strip_box((403, 310)) == (428, 442, 196, 44)          # Maple2 recording
    x, y = input_point((403, 310))
    assert 428 < x < 428 + 196 and 442 + 44 < y < 442 + 44 + 30   # "Please click and enter."


def test_layout_score_drops_when_the_panel_moves():
    frame = _paste(_scene(), 'panel_tan.jpg', (500, 300))
    assert layout_score(frame, (520, 320)) >= MATCH_THRESHOLD
    assert layout_score(frame, (620, 320)) < MATCH_THRESHOLD


def test_detector_confirms_then_fires_once_per_sighting():
    detector = CaptchaDetector()
    panel = _paste(_scene(), 'panel_58s.jpg', (380, 290))
    empty = _scene()
    assert [detector.update(f) for f in (panel, panel, panel)] == [False, True, False]
    assert detector.last_loc is not None
    assert detector.update(empty) is False
    assert [detector.update(f) for f in (panel, panel)] == [False, True]
