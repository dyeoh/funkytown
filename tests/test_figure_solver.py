"""Figure-tracking Lie Detector: lock-on, standby rejection, tracking and the cursor guards."""

from pathlib import Path

import cv2
import numpy as np

from src.detection import figure_tracker as ft
from src.modules import figure_solver as fs

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


def test_lock_on_finds_the_white_v_in_a_real_countdown_frame():
    play = cv2.imread(str(FIX / 'figure_countdown_play.jpg'))   # Maple 2026-11-30, digit "1" on screen
    lock = ft.find_lock(play)
    assert lock is not None and abs(lock[0] - 515) <= 4 and abs(lock[1] - 196) <= 4


def test_no_lock_once_the_round_runs():
    assert ft.find_lock(cv2.imread(str(FIX / 'figure_round_play.jpg'))) is None


def test_the_standby_window_is_not_the_game():
    window = cv2.imread(str(FIX / 'figure_standby_window.png'))   # standby window at (20, 20)
    assert ft.is_standby(window, (20, 20, 448, 396))
    assert not ft.is_standby(cv2.imread(str(FIX / 'figure_countdown_play.jpg')), (0, 0, 758, 508))


def _scene(t, size=(508, 758)):
    """Panning random-block relief with a disc that moves and fades out."""
    rng = np.random.default_rng(7)
    blocks = rng.integers(40, 200, (size[0] // 24 + 4, size[1] // 24 + 4), dtype=np.uint8)
    big = cv2.resize(blocks, None, fx=24, fy=24, interpolation=cv2.INTER_NEAREST)
    ox, oy = int(20 + 15 * np.cos(t)), int(20 + 15 * np.sin(t))
    frame = cv2.cvtColor(big[oy:oy + size[0], ox:ox + size[1]], cv2.COLOR_GRAY2BGR).astype(np.float32)
    centre = (int(380 + 120 * np.sin(0.6 * t)), int(250 + 80 * np.cos(0.5 * t)))
    alpha = max(0.25, 1.0 - 0.08 * t)
    disc = np.zeros(size, np.uint8)
    cv2.circle(disc, centre, 40, 1, -1)
    frame[disc > 0] = frame[disc > 0] * (1 - alpha) + 255 * alpha
    cv2.circle(frame, centre, 40, (30, 30, 30), 3)                  # the embossed rim stays visible
    return frame.astype(np.uint8), centre


def test_tracker_follows_a_moving_fading_shape_over_a_panning_relief():
    tracker = ft.FigureTracker()
    errors = []
    for i in range(150):                                            # 5 s at 30 fps
        t = i / 30
        frame, centre = _scene(t)
        lock = centre if i == 0 else None
        est = tracker.update(frame, t, lock=lock)
        if t > 1.0:                                                 # after the background warm-up
            errors.append(np.hypot(est[0] - centre[0], est[1] - centre[1]))
    assert np.median(errors) < 20 and np.percentile(errors, 90) < 45


def _state(now, confident_age=0.0):
    return {'xy': (500.0, 300.0), 'vel': (100.0, 0.0), 'at': now - 0.01,
            'confident_xy': (480.0, 290.0), 'last_confident_at': now - confident_age,
            'bounds': (100, 100, 700, 500)}


def test_cursor_leads_the_estimate_by_its_velocity():
    x, y = fs.cursor_target(_state(10.0), 10.0)
    assert abs(x - (500 + 100 * (0.01 + fs.LEAD_S))) < 1e-6 and y == 300


def test_cursor_holds_the_last_confident_point_when_unsure():
    assert fs.cursor_target(_state(10.0, confident_age=fs.HOLD_AFTER_S + 0.1), 10.0) == (480.0, 290.0)


def test_cursor_stays_inside_the_play_area():
    state = _state(10.0)
    state['xy'] = (900.0, -50.0)
    assert fs.cursor_target(state, 10.0) == (700, 100)


def test_solver_never_clicks_and_stops_when_the_window_goes(monkeypatch, tmp_path):
    frames = [cv2.imread(str(FIX / 'figure_countdown_play.jpg'))]
    moves = []

    class Capture:
        window = {'left': 0, 'top': 0}
        calls = 0

        @property
        def image_time(self):
            return Capture.calls * 0.04          # 25 fps: the still V is seen for > 0.8 s

        @property
        def frame(self):
            Capture.calls += 1
            return frames[0].copy() if Capture.calls < 40 else np.zeros((10, 10, 3), np.uint8)
    monkeypatch.setattr(fs.config, 'capture', Capture(), raising=False)
    monkeypatch.setattr(fs, 'window_rect', lambda frame, family, last=None:
                        (-ft.PLAY_RECT[0], -ft.PLAY_RECT[1], 768, 599) if frame.shape[0] > 100 else None)
    monkeypatch.setattr(fs, 'is_standby', lambda frame, rect: False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.0)
    monkeypatch.setattr(fs, 'cursor_pos', lambda: None)
    import src.common.vkeys as vk
    monkeypatch.setattr(vk, 'mouse_left_click', lambda *a, **k: (_ for _ in ()).throw(AssertionError('clicked')))
    solver = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: moves.append((x, y)))
    summary = solver.run()
    assert summary['lock'] is not None and summary['frames'] > 0
    assert (tmp_path / 'summary.json').exists() and (tmp_path / 'solver.jsonl').exists()


def test_fast_nan_median_matches_numpy():
    rng = np.random.default_rng(1)
    stack = rng.random((7, 20, 30)).astype(np.float32)
    stack[rng.random(stack.shape) < 0.3] = np.nan
    stack[:, 0, 0] = np.nan
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        expected = np.nanmedian(stack, axis=0)
    got = ft.nan_median(stack)
    assert np.array_equal(np.isnan(got), np.isnan(expected))
    assert np.allclose(got[~np.isnan(got)], expected[~np.isnan(expected)])


def test_lock_waits_for_the_still_shape_not_the_countdown_digit():
    """Maple 2026-12-01: a large white shape (11.6k px) under a glowing "2" / "1" / START."""
    import json
    folder = FIX / 'figure_countdown_maple_2012'
    meta = json.loads((folder / 'frames.json').read_text())
    finder, lock, singles = ft.LockFinder(), None, []
    for item in meta['frames']:
        crop = cv2.imread(str(folder / item['file']))
        x0, y0, x1, y1 = ft.PLAY_RECT
        play = crop[y0:y1, x0:x1]
        singles.append(ft.find_lock(play))
        lock = lock or finder.update(play, item['t'])
    assert lock is not None and abs(lock[0] - 318) <= 6 and abs(lock[1] - 327) <= 6
    assert all(s is None or not (330 <= s[0] <= 430 and 90 <= s[1] <= 180) for s in singles)   # never the digit
