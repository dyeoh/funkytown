"""Unit tests for src.detection.meso_cap.MesoCapDetector.

Pure state-machine tests — no game, capture, or config dependencies. Feeds
synthetic (score, location) sequences to verify the layered temporal +
positional confirmation that gates the max-meso character-swap chain (see
src.modules.notifier._handle_max_meso).
"""

from src.detection.meso_cap import MesoCapDetector

SENTRY = 0.94
JUDGE = 0.97
REQUIRED_FRAMES = 5
MAX_JITTER_PX = 2


def make_detector():
    return MesoCapDetector(SENTRY, JUDGE, REQUIRED_FRAMES, MAX_JITTER_PX)


def test_confirms_on_fifth_consecutive_stable_hit():
    detector = make_detector()
    loc = (100, 100)

    results = [detector.update(0.99, loc) for _ in range(REQUIRED_FRAMES)]

    assert results[:4] == [False, False, False, False]
    assert results[4] is True


def test_miss_resets_the_streak():
    detector = make_detector()
    loc = (100, 100)

    for _ in range(3):
        assert detector.update(0.99, loc) is False

    # A miss (no location match) wipes the in-progress streak.
    assert detector.update(0.5, None) is False
    assert detector.streak_count == 0

    # A fresh run of hits still needs the full REQUIRED_FRAMES to confirm.
    results = [detector.update(0.99, loc) for _ in range(REQUIRED_FRAMES)]
    assert results[:4] == [False, False, False, False]
    assert results[4] is True


def test_positional_jump_restarts_the_streak():
    detector = make_detector()
    stable_loc = (100, 100)
    jumped_loc = (200, 200)

    assert detector.update(0.99, stable_loc) is False
    assert detector.update(0.99, stable_loc) is False
    # Frame 3 jumps far past max_jitter_px — restarts the streak at the new
    # location instead of continuing the count from the old one.
    assert detector.update(0.99, jumped_loc) is False
    assert detector.update(0.99, jumped_loc) is False
    # This would be the 5th frame of the original streak, but only the 3rd
    # since the jump — not yet confirmed.
    assert detector.update(0.99, jumped_loc) is False


def test_never_confirms_below_judge_threshold():
    detector = make_detector()
    loc = (100, 100)
    below_judge_score = 0.95  # clears SENTRY (0.94) but not JUDGE (0.97)

    results = [detector.update(below_judge_score, loc) for _ in range(REQUIRED_FRAMES)]

    assert all(result is False for result in results)


def test_reset_clears_streak_state():
    detector = make_detector()
    detector.update(0.99, (100, 100))
    detector.update(0.99, (100, 100))

    detector.reset()

    assert detector.streak_count == 0
    assert detector.peak_score == 0.0


if __name__ == '__main__':
    # Degrade gracefully if pytest isn't installed: run every test_* function
    # directly and report pass/fail with plain asserts.
    tests = [obj for name, obj in list(globals().items()) if name.startswith('test_')]
    for test in tests:
        test()
        print(f"PASS: {test.__name__}")
    print(f"{len(tests)} tests passed")


# --- match_banner on live v255 frames -------------------------------------
# Fixtures are 300x320 crops at client (1066, 380) from Maple at the daily cap
# (2026-11-29): h2/h28/h36 show the red line, h3/h31/h35 do not (h31/h35 have
# red skill effects in the band).

from pathlib import Path

import cv2
import numpy as np
import pytest

from src.common import templates
from src.detection.meso_cap import match_banner

_FIXTURES = Path(__file__).parent / 'fixtures' / 'meso_cap'
_CROP_ORIGIN = (1066, 380)


def _client_frame(name):
    crop = cv2.imread(str(_FIXTURES / name))
    frame = np.zeros((768, 1366, 3), np.uint8)
    x, y = _CROP_ORIGIN
    frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


@pytest.mark.parametrize('name', ['h2.jpg', 'h28.jpg', 'h36.jpg'])
def test_banner_found_on_live_frames(name):
    score, loc = match_banner(_client_frame(name), templates.MAX_MESO_RED)
    assert score >= templates.thresholds.MAX_MESO_JUDGE
    assert loc is not None


@pytest.mark.parametrize('name', ['h3.jpg', 'h31.jpg', 'h35.jpg'])
def test_no_banner_stays_below_sentry(name):
    score, _loc = match_banner(_client_frame(name), templates.MAX_MESO_RED)
    assert score < templates.thresholds.MAX_MESO_SENTRY


def test_misaligned_text_is_rejected():
    frame = _client_frame('h2.jpg')
    shifted = np.zeros_like(frame)
    shifted[:, :-40] = frame[:, 40:]  # same text 40 px further left
    assert match_banner(shifted, templates.MAX_MESO_RED) == (0.0, None)
