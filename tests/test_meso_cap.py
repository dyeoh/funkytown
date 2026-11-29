"""Unit tests for src.detection.meso_cap: the windowed hit counter and match_banner.

The red "You cannot earn more Meso today." line is re-posted on every blocked
pickup and scrolls with the message stack (Maple VM, 2026-11-29), so the cap
is confirmed by strong hits recurring within a window, wherever they sit.
"""

from src.detection.meso_cap import MESO_CONFIRM_HITS, MESO_HIT_SCORE, MESO_WINDOW_S, MesoCapDetector

STRONG = 0.95
FADED = 0.71       # a copy that has sat still and faded: the old streak's only "stable" frames


def _feed(detector, hits):
    """hits: [(t, score, loc)] -> list of update() results."""
    return [detector.update(score, loc, now=t) for t, score, loc in hits]


def test_confirms_on_recurring_strong_hits_while_the_stack_scrolls():
    detector = MesoCapDetector()
    hits = [(0.0, STRONG, (1157, 604)), (0.4, STRONG, (1157, 590)), (1.1, STRONG, (1157, 576))]
    assert _feed(detector, hits) == [False] * (MESO_CONFIRM_HITS - 1) + [True]


def test_faded_copies_never_confirm():
    detector = MesoCapDetector()
    hits = [(t * 0.05, FADED, (1157, 604)) for t in range(200)]
    assert not any(_feed(detector, hits))


def test_hits_outside_the_window_do_not_add_up():
    detector = MesoCapDetector()
    spacing = MESO_WINDOW_S / (MESO_CONFIRM_HITS - 1) + 0.1
    hits = [(i * spacing, STRONG, (1157, 604)) for i in range(MESO_CONFIRM_HITS * 3)]
    assert not any(_feed(detector, hits))


def test_misses_between_hits_keep_the_count():
    detector = MesoCapDetector()
    sequence = [(0.0, STRONG, (1157, 604)), (0.5, 0.3, None), (1.0, STRONG, (1157, 590)),
                (1.5, 0.0, None), (2.0, STRONG, (1157, 576))]
    assert _feed(detector, sequence)[-1] is True


def test_fires_once_then_counts_afresh():
    detector = MesoCapDetector()
    first = _feed(detector, [(t * 0.2, STRONG, (1157, 604)) for t in range(MESO_CONFIRM_HITS)])
    assert first[-1] is True and detector.hit_count == 0
    again = _feed(detector, [(5 + t * 0.2, STRONG, (1157, 604)) for t in range(MESO_CONFIRM_HITS)])
    assert again == [False] * (MESO_CONFIRM_HITS - 1) + [True]


def test_reset_clears_hits():
    detector = MesoCapDetector()
    _feed(detector, [(0.0, STRONG, (1157, 604)), (0.1, STRONG, (1157, 604))])
    detector.reset()
    assert detector.hit_count == 0 and detector.peak_score == 0.0
    assert detector.update(STRONG, (1157, 604), now=0.2) is False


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
NO_BANNER_MAX = 0.75   # best non-message seen: 0.72 over 26k frames of farming


def _client_frame(name):
    crop = cv2.imread(str(_FIXTURES / name))
    frame = np.zeros((768, 1366, 3), np.uint8)
    x, y = _CROP_ORIGIN
    frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


@pytest.mark.parametrize('name', ['h2.jpg', 'h28.jpg', 'h36.jpg'])
def test_banner_found_on_live_frames(name):
    score, loc = match_banner(_client_frame(name), templates.MAX_MESO_RED)
    assert score >= MESO_HIT_SCORE
    assert loc is not None


@pytest.mark.parametrize('name', ['h3.jpg', 'h31.jpg', 'h35.jpg'])
def test_no_banner_stays_well_below_a_hit(name):
    score, _loc = match_banner(_client_frame(name), templates.MAX_MESO_RED)
    assert score < NO_BANNER_MAX


def test_misaligned_text_is_rejected():
    frame = _client_frame('h2.jpg')
    shifted = np.zeros_like(frame)
    shifted[:, :-40] = frame[:, 40:]  # same text 40 px further left
    assert match_banner(shifted, templates.MAX_MESO_RED) == (0.0, None)
