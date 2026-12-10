"""The figure round's SUCCESS banner is found after the round (Maple 2026-12-10).

The round was passed: "SUCCESS!" stood in the play area for 0.6 s and was gone
0.7 s before the window closed. The solver looked for it only after the window
had closed, reported no result, and the bot stayed stopped for 8 hours.
The fixtures are the banner's place cut from that round's frames (full, still
zooming in, and just before it) and from a failed round (9 Dec, no banner).
"""

from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection.figure.lock import PLAY_RECT
from src.modules import figure_solver as fs

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


def _patch(name):
    return cv2.imread(str(FIX / f'figure_banner_{name}.png'))


def _play(name, seed=0):
    """A play-area image with the fixture patch where the banner shows."""
    x0, y0, x1, y1 = PLAY_RECT
    play = np.random.default_rng(seed).integers(0, 255, (y1 - y0, x1 - x0, 3), dtype=np.uint8)
    patch = _patch(name)
    x, y = fs.BANNER_AT[0] - fs.BANNER_PAD, fs.BANNER_AT[1] - fs.BANNER_PAD
    play[y:y + patch.shape[0], x:x + patch.shape[1]] = patch
    return play


def _ring(names, frames=fs.BANNER_RING_FRAMES):
    ring = fs.BannerRing(fs._result_sprite(fs.SUCCESS), frames=frames)
    for name in names:
        ring.keep(_play(name))
    return ring


def test_the_banner_scores_high_and_everything_else_low():
    sprite = fs._result_sprite(fs.SUCCESS)
    assert fs._sprite_score(_patch('full'), sprite) > 0.85
    assert fs._sprite_score(_patch('zoom'), sprite) > fs.RESULT_MIN         # still zooming in
    assert fs._sprite_score(_patch('none'), sprite) < fs.RESULT_MIN - 0.15  # sand, 0.1 s before it
    assert fs._sprite_score(_patch('checker'), sprite) < fs.RESULT_MIN - 0.15


def test_the_measure_used_before_took_the_sand_for_the_banner():
    sprite = fs._result_sprite(fs.SUCCESS)
    bgr, mask = np.ascontiguousarray(sprite[..., :3]), cv2.merge([sprite[..., 3]] * 3)
    old = cv2.matchTemplate(_patch('none'), bgr, cv2.TM_CCORR_NORMED, mask=mask).max()
    assert old >= 0.9                                                       # the old threshold


def test_a_banner_that_ended_before_the_window_closed_is_still_found():
    # as on Maple: 0.6 s of banner, then 0.7 s of window without it
    ring = _ring(['none'] * 30 + ['zoom'] * 3 + ['full'] * 8 + ['none'] * 19)
    assert ring.seen() is True


def test_a_round_without_the_banner_is_not_a_pass():
    assert _ring(['checker'] * 40).seen() is False
    assert _ring(['none'] * 40).seen() is False
    assert _ring([]).seen() is False


def test_fewer_frames_in_a_row_than_the_run_do_not_count():
    assert _ring(['none'] * 5 + ['full'] * (fs.BANNER_RUN - 1) + ['none'] * 5).seen() is False
    assert _ring(['full', 'none'] * 10).seen() is False                     # never in a row
    assert _ring(['none'] * 5 + ['full'] * fs.BANNER_RUN + ['none'] * 5).seen() is True


def test_the_ring_keeps_only_its_last_frames_and_wraps_round():
    assert _ring(['full'] * 6 + ['none'] * 12, frames=10).seen() is False   # older than the ring
    assert _ring(['none'] * 25 + ['full'] * 5 + ['none'] * 3, frames=10).seen() is True
    newest = next(_ring(['none'] * 25 + ['full'], frames=10).newest_first())
    assert np.array_equal(newest, _patch('full'))


def test_a_play_area_too_small_for_the_banner_is_skipped():
    ring = fs.BannerRing(fs._result_sprite(fs.SUCCESS), frames=10)
    ring.keep(np.zeros((100, 100, 3), np.uint8))
    assert ring.seen() is False and list(ring.newest_first()) == []


def test_the_look_after_the_round_needs_more_than_the_banners_own_place(monkeypatch):
    # whole frames are searched there: 0.38 without a banner in the recordings, against 0.29 in the patch
    assert fs.AFTER_RESULT_MIN >= fs.RESULT_MIN + 0.2
    new_frame_each_look = property(lambda self: np.zeros((8, 8, 3), np.uint8))
    monkeypatch.setattr(fs.config, 'capture', type('C', (), {'frame': new_frame_each_look})(), raising=False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.05)
    made = fs.FigureSolver(log_dir='unused', move=lambda x, y: None)
    monkeypatch.setattr(fs, '_sprite_score', lambda frame, sprite: fs.AFTER_RESULT_MIN - 0.05)
    assert made._watch_result() is None
    monkeypatch.setattr(fs, '_sprite_score', lambda frame, sprite: fs.AFTER_RESULT_MIN + 0.05)
    assert made._watch_result() == fs.SUCCESS


@pytest.fixture
def solver(tmp_path, monkeypatch):
    made = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None)
    made.looked_after = []
    monkeypatch.setattr(made, '_watch_result', lambda: made.looked_after.append(1) or made.after)
    made.after = None
    return made


def test_the_solver_reports_success_from_the_banner_without_looking_again(solver):
    solver._banner = _ring(['none'] * 10 + ['full'] * 6 + ['none'] * 10)
    assert solver._result() == fs.SUCCESS
    assert solver.summary['result_from'] == 'banner' and solver.looked_after == []


def test_without_the_banner_the_look_after_the_round_still_decides(solver):
    solver._banner = _ring(['checker'] * 20)
    assert solver._result() is None and solver.looked_after == [1]
    solver.after = fs.FAIL
    assert solver._result() == fs.FAIL and solver.summary['result_from'] == 'after'
    solver._banner = None                                                   # never locked on
    assert solver._result() == fs.FAIL
