"""The text check of a starburst sighting (src/detection/starburst_text.py) on the pictures the repository holds.

These pictures are regression checks: most of these notices were among the
ones the weights were fitted on. How the check does on notices it was not
fitted on is measured where the weights are made (see the module).
"""

from pathlib import Path

import cv2
import numpy as np
import pytest

from src.detection import starburst as sb
from src.detection import starburst_text as st

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
NOTICES = ['starburst_countdown09.jpg', 'starburst_green.jpg', 'starburst_pink.jpg', 'starburst_covered.jpg',
           'starburst_round.jpg', 'starburst_round_covered.jpg', 'starburst_lost_over_scenery.jpg',
           'starburst_tilted_1.png', 'starburst_tilted_2.png', 'starburst_tilted_3.png',
           'starburst_turned_faint_1.png', 'starburst_turned_faint_2.png',
           'starburst_rainbow_1.png', 'starburst_rainbow_2.png', 'starburst_rainbow_3.png']
BANNERS = ['starburst_neg_boss_banner_1.png', 'starburst_neg_boss_banner_2.png', 'starburst_neg_boss_banner_3.png']
ROUND = len(sb.TILTS) + sb.PIN_CHECKS + 1


def _confirmed(frame):
    """The sighting a fresh detector confirms on the still FRAME (None if it does not)."""
    detector = sb.StarburstDetector()
    for _ in range(ROUND):
        if detector.update(frame):
            return detector.last
    return None


@pytest.mark.parametrize('name', NOTICES)
def test_a_notice_is_the_notices_text(name):
    frame = cv2.imread(str(FIX / name))
    found = _confirmed(frame)
    assert found is not None
    score = st.text_score(frame, found)
    assert score >= 0.7                                     # upright, turned, dim, on rainbow stripes: 0.78 to 1.14
    assert not st.is_other_text(score)


def test_the_game_menu_is_confirmed_by_the_detector_and_is_other_text():
    """Four lines of text at the notice's pitch: the detector's score cannot tell (0.62), the text check can."""
    frame = cv2.imread(str(FIX / 'starburst_neg_game_menu.jpg'))
    found = _confirmed(frame)
    assert found is not None and found.score >= sb.MIN_SCORE
    score = st.text_score(frame, found)
    assert score <= -0.6
    assert st.is_other_text(score)


@pytest.mark.parametrize('name', BANNERS)
def test_a_boss_banner_is_other_text(name):
    frame = cv2.imread(str(FIX / name))
    found = sb.best_of(frame, (0,) + sb.TILTS)              # the detector refuses it: its best match at any tilt
    assert found.score >= sb.HOLD_MIN
    assert st.text_score(frame, found) <= -0.5


def test_a_notice_the_detector_scores_low_is_still_the_notices_text():
    """Lost over monsters (Maple2 2026-12-13): a match of 0.45, and the text is all there."""
    frame = cv2.imread(str(FIX / 'starburst_lost_over_monsters.jpg'))
    found = sb.best_of(frame, (0,) + sb.TILTS)
    assert found.score < sb.TILTED_PIN
    assert st.text_score(frame, found) >= 0.7


def test_the_small_turns_make_up_for_a_tilt_known_roughly():
    frame = cv2.imread(str(FIX / 'starburst_rainbow_1.png'))
    found = _confirmed(frame)
    weights = st._weights()
    each = [float(st.features(st.cutout(frame, found, turn)) @ weights) for turn in st.TURNS]
    assert st.text_score(frame, found) == pytest.approx(max(each))
    assert max(each) - min(each) > 0.02                      # they differ: the notice is turned 7 degrees, found at 5


def test_the_cut_out_is_the_text_block_upright_with_its_rim():
    frame = cv2.imread(str(FIX / 'starburst_tilted_1.png'))
    found = _confirmed(frame)
    cut = st.cutout(frame, found)
    assert cut.shape == (st.BLOCK_H + 2 * st.PAD, st.BLOCK_W + 2 * st.PAD, 3)
    upright = st.cutout(frame, sb.Starburst(score=found.score, box=found.box, centre=found.centre, angle=0.0))
    assert np.abs(cut.astype(int) - upright.astype(int)).mean() > 5      # it was turned back by the sighting's tilt
    features = st.features(cut)
    assert features.shape == st._weights().shape
    assert abs(float(features.mean())) < 1e-4 and float(np.linalg.norm(features)) == pytest.approx(1.0, abs=1e-3)


def test_a_sighting_at_the_frames_edge_can_be_scored():
    frame = cv2.imread(str(FIX / 'starburst_green.jpg'))
    corner = sb.Starburst(score=0.6, box=(-40, -30, 168, 144), centre=(44, 42))
    assert isinstance(st.text_score(frame, corner), float)


def test_a_flat_picture_says_nothing_either_way():
    flat = np.full((400, 400, 3), 90, np.uint8)
    score = st.text_score(flat, sb.Starburst(score=0.8, box=(116, 128, 168, 144), centre=(200, 200)))
    assert score == pytest.approx(0.0, abs=1e-3)
    assert not st.is_other_text(score)


def test_without_weights_nothing_is_told_and_nothing_is_refused(monkeypatch):
    frame = cv2.imread(str(FIX / 'starburst_neg_game_menu.jpg'))
    found = sb.best_match(frame)
    monkeypatch.setattr(st, '_cache', {'weights': None})
    assert st.text_score(frame, found) is None
    assert not st.is_other_text(None)


def test_nothing_is_told_without_a_frame_or_a_sighting():
    frame = cv2.imread(str(FIX / 'starburst_green.jpg'))
    assert st.text_score(None, sb.best_match(frame)) is None
    assert st.text_score(frame, None) is None


def test_weights_of_another_size_are_not_used(monkeypatch, tmp_path, capsys):
    wrong = tmp_path / 'weights.npy'
    np.save(wrong, np.zeros(100, np.float32))
    monkeypatch.setattr(st, 'WEIGHTS_PATH', str(wrong))
    assert st._read_weights() is None
    assert 'not used' in capsys.readouterr().out
    monkeypatch.setattr(st, 'WEIGHTS_PATH', str(tmp_path / 'missing.npy'))
    assert st._read_weights() is None


def test_the_check_only_records_unless_the_setting_says_so(monkeypatch):
    settings = {}
    monkeypatch.setattr(st.local_settings, 'get', lambda key, default=None: settings.get(key, default))
    assert st.check_refuses() is False
    settings[st.SETTING] = True
    assert st.check_refuses() is True


def test_the_bar_sits_far_under_every_notice_and_over_the_menu():
    assert st.is_other_text(st.TEXT_MIN - 0.01) and not st.is_other_text(st.TEXT_MIN)
    assert -0.6 < st.TEXT_MIN < 0.1                          # held-out notices: 0.12 and more; other text: -0.78 at the median
