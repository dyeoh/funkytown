"""Figure-tracking Lie Detector: lock-on, standby rejection, tracking and the cursor."""

import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection.figure import lock as fl
from src.detection.figure.motion import STEP_FRAMES, StepClock
from src.detection.figure.tracker import FigureTracker
from src.modules import figure_solver as fs

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
PLAY_H, PLAY_W = 508, 758
FPS = 20
LAUNCH_S = 1.2


def test_lock_on_finds_the_white_v_in_a_real_countdown_frame():
    play = cv2.imread(str(FIX / 'figure_countdown_play.jpg'))   # Maple 2026-11-30, digit "1" on screen
    lock = fl.find_lock(play)
    assert lock is not None and abs(lock[0] - 515) <= 4 and abs(lock[1] - 196) <= 4


def test_no_lock_once_the_round_runs():
    assert fl.find_lock(cv2.imread(str(FIX / 'figure_round_play.jpg'))) is None


def test_the_standby_window_is_not_the_game():
    window = cv2.imread(str(FIX / 'figure_standby_window.png'))   # standby window at (20, 20)
    assert fl.is_standby(window, (20, 20, 448, 396))
    assert not fl.is_standby(cv2.imread(str(FIX / 'figure_countdown_play.jpg')), (0, 0, 758, 508))


def test_lock_waits_for_the_still_shape_not_the_countdown_digit():
    """Maple 2026-12-01: a large white shape (11.6k px) under a glowing "2" / "1" / START."""
    folder = FIX / 'figure_countdown_maple_2012'
    meta = json.loads((folder / 'frames.json').read_text())
    finder, lock, singles = fl.LockFinder(), None, []
    x0, y0, x1, y1 = fl.PLAY_RECT
    for item in meta['frames']:
        play = cv2.imread(str(folder / item['file']))[y0:y1, x0:x1]
        singles.append(fl.find_lock(play))
        lock = lock or finder.update(play, item['t'])
    assert lock is not None and abs(lock[0] - 318) <= 6 and abs(lock[1] - 327) <= 6
    assert all(s is None or not (330 <= s[0] <= 430 and 90 <= s[1] <= 180) for s in singles)   # not the digit
    assert finder.mask.shape == (PLAY_H, PLAY_W) and 10500 <= int(finder.mask.sum()) <= 12500
    assert finder.mask[int(round(lock[1])), int(round(lock[0]))]


def _still_frames(draw, seconds=1.0):
    """(play-area frame, t) of a still scene drawn by ``draw(frame)`` on a grey field."""
    for i in range(int(seconds * FPS) + 1):
        frame = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        draw(frame)
        yield frame, i / FPS


def test_lock_mask_is_whole_under_our_own_crosshair():
    def draw(frame):
        cv2.circle(frame, (300, 320), 40, (255, 255, 255), -1)
        cv2.circle(frame, (310, 320), 11, (0, 0, 0), -1)            # the crosshair's dark outline
        cv2.circle(frame, (310, 320), 8, (0, 255, 0), -1)
    finder, lock = fl.LockFinder(), None
    for frame, t in _still_frames(draw):
        lock = lock or finder.update(frame, t)
    assert lock is not None and abs(lock[0] - 300) <= 2 and abs(lock[1] - 320) <= 2
    assert finder.mask[320, 310] and abs(int(finder.mask.sum()) - np.pi * 40 ** 2) < 150


def test_lock_joins_the_pieces_of_a_thin_shape():
    def draw(frame):
        cv2.rectangle(frame, (280, 300), (360, 308), (255, 255, 255), -1)     # crossbar
        cv2.rectangle(frame, (316, 312), (324, 380), (255, 255, 255), -1)     # stem, 3 px short of it
    finder, lock = fl.LockFinder(), None
    for frame, t in _still_frames(draw):
        lock = lock or finder.update(frame, t)
    assert lock is not None and finder.mask[304, 290] and finder.mask[360, 320]


def test_lock_takes_the_whole_shape_when_the_countdown_glow_hides_part_of_it():
    finder, lock = fl.LockFinder(), None
    for i in range(2 * FPS):
        frame = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        cv2.rectangle(frame, (300, 200), (310, 300), (255, 255, 255), -1)
        if i >= 12:
            cv2.rectangle(frame, (290, 190), (320, 214), (255, 200, 120), -1)    # START's glow over its top
        lock = lock or finder.update(frame, i / FPS)
    assert lock is not None and int(finder.mask.sum()) == 11 * 101 and finder.mask[205, 305]
    assert abs(lock[1] - 250) <= 1


def test_lock_keeps_the_current_shape_when_it_turns_in_place():
    finder, lock = fl.LockFinder(), None
    for i in range(FPS + 1):
        frame = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        box = cv2.boxPoints(((300, 320), (90, 30), 2.0 * i))                  # 40 degrees a second
        cv2.fillPoly(frame, [box.round().astype(np.int32)], (255, 255, 255))
        lock = lock or finder.update(frame, i / FPS)
        if lock is not None:
            current = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) == 255
            assert int((finder.mask & current).sum()) >= 0.97 * int(current.sum())
            break
    assert lock is not None


def test_step_clock_counts_game_frames_from_how_far_the_field_moved():
    clock = StepClock()
    for _ in range(STEP_FRAMES):
        assert clock.dt(0.062, 4.0) == 0.062                      # the first gaps pass unchanged
    assert clock.dt(0.062, 4.0) == pytest.approx(0.062)
    assert clock.dt(0.110, 4.1) == pytest.approx(0.062)          # a late capture of one game frame
    assert clock.dt(0.125, 8.2) == pytest.approx(0.124)          # two game frames
    assert clock.dt(0.400, 40.0) == pytest.approx(0.186)         # never more than three


def _relief():
    rng = np.random.default_rng(7)
    blocks = rng.integers(60, 190, (PLAY_H // 24 + 8, PLAY_W // 24 + 16), dtype=np.uint8)
    coarse = cv2.resize(blocks, None, fx=24, fy=24, interpolation=cv2.INTER_NEAREST).astype(np.float32)
    grain = cv2.GaussianBlur(rng.normal(0, 25, coarse.shape).astype(np.float32), (0, 0), 1.5)
    return np.clip(coarse + grain, 0, 240).astype(np.uint8)


RELIEF = _relief()


def _outline(kind, centre, angle):
    if kind == 'disc':
        return None
    turn = np.radians(angle + np.array([90.0, 210.0, 330.0]))
    points = np.stack([centre[0] + 52 * np.cos(turn), centre[1] - 52 * np.sin(turn)], 1)
    return points.round().astype(np.int32)


def _round_frame(kind, t):
    """A panning relief with a shape that waits white, then launches, fades and turns; its centre."""
    pan = 45.0 * t
    ox, oy = int(40 + pan), int(40 + 0.4 * pan)
    frame = cv2.cvtColor(RELIEF[oy:oy + PLAY_H, ox:ox + PLAY_W], cv2.COLOR_GRAY2BGR).astype(np.float32)
    since = max(0.0, t - LAUNCH_S)
    centre = (250.0 + 110 * since - 9 * since ** 2, 330.0 - 60 * np.sin(0.9 * since))
    alpha = max(0.22, 1.0 - 0.7 * since)
    mask = np.zeros((PLAY_H, PLAY_W), np.uint8)
    points = _outline(kind, centre, 25.0 * since)
    spot = (int(round(centre[0])), int(round(centre[1])))
    if points is None:
        cv2.circle(mask, spot, 42, 1, -1)
    else:
        cv2.fillPoly(mask, [points], 1)
    frame[mask > 0] = frame[mask > 0] * (1 - alpha) + 255 * alpha
    if since > 0 and points is None:
        cv2.circle(frame, spot, 42, (35, 35, 35), 2)                # the embossed rim stays visible
    elif since > 0:
        cv2.polylines(frame, [points], True, (35, 35, 35), 2)
    return frame.astype(np.uint8), centre, mask > 0


@pytest.mark.parametrize('kind', ['triangle', 'disc'])
def test_tracker_stays_on_a_shape_that_launches_fades_and_turns(kind):
    finder, tracker, on, errors = fl.LockFinder(), None, [], []
    for i in range(int(6.0 * FPS)):
        t = i / FPS
        frame, centre, mask = _round_frame(kind, t)
        if tracker is None:
            lock = finder.update(frame, t)
            if lock is not None:
                assert abs(lock[0] - 250) <= 3 and abs(lock[1] - 330) <= 14
                tracker = FigureTracker(lock, finder.mask, t)
            continue
        x, y = tracker.update(frame, t)
        if t <= LAUNCH_S:
            assert abs(x - 250) <= 6 and abs(y - 330) <= 14        # held on the lock through the countdown
            continue
        on.append(bool(mask[int(np.clip(round(y), 0, PLAY_H - 1)), int(np.clip(round(x), 0, PLAY_W - 1))]))
        errors.append(np.hypot(x - centre[0], y - centre[1]))
    assert tracker is not None and tracker.launched
    assert tracker.round == (kind == 'disc')
    assert np.mean(on) >= 0.95 and np.median(errors) < 15


def test_a_motion_tracker_that_jumped_restarts_once_and_proposes_again_only_after_settling():
    from src.detection.figure import tracker as ft
    mask = np.zeros((PLAY_H, PLAY_W), bool)
    cv2.fillPoly(mask.view(np.uint8), [_outline('triangle', (300.0, 300.0), 0.0)], 1)
    tracker = FigureTracker((300.0, 300.0), mask, 0.0)
    tracker.pf.p = np.zeros((4, 6), np.float32)                     # launched, as far as the gate cares
    motion, restarts = tracker.motion, []
    motion.restart = lambda xy, velocity, t: restarts.append(t)
    motion.dt_used = 0.05

    def step(dx):
        motion.x[0] += dx
        motion.n_new += 1
        tracker._check_speed(float(motion.n_new))

    step(2.0)
    assert tracker.quiet == 0 and not restarts
    step(20.0)                                                      # 400 half px / s: faster than any shape
    assert tracker.quiet == ft.PROPOSE_SETTLE and len(restarts) == 1
    step(20.0)                                                      # still fast: not restarted again
    assert tracker.quiet == ft.PROPOSE_SETTLE and len(restarts) == 1
    for _ in range(ft.PROPOSE_SETTLE):
        step(2.0)
    assert tracker.quiet == 0
    tracker._check_speed(99.0)                                      # a repeated field changes nothing
    assert tracker.quiet == 0 and len(restarts) == 1


def _state(now, age=0.01):
    return {'origin': (100.0, 50.0), 'xy': (400.0, 250.0), 'angle': 0.0, 'vel': (100.0, 0.0), 'spin': 0.0,
            'aim_off': (0.0, 0.0), 't': now - age, 'bounds': (112, 62, 846, 546)}


def test_cursor_is_carried_on_by_the_shapes_travel():
    x, y = fs.cursor_target(_state(10.0, age=0.03), 10.0)
    assert x == pytest.approx(500 + 100 * 0.03) and y == pytest.approx(300)


def test_cursor_follows_the_shapes_turn():
    state = _state(10.0, age=0.05)
    state.update(vel=(0.0, 0.0), spin=180.0, aim_off=(20.0, 0.0))     # 9 degrees in 50 ms, counter-clockwise
    x, y = fs.cursor_target(state, 10.0)
    turn = np.radians(9)
    assert x == pytest.approx(500 + 20 * (np.cos(turn) - 1)) and y == pytest.approx(300 - 20 * np.sin(turn))


def test_cursor_carry_is_capped_in_time_and_distance():
    old = fs.cursor_target(_state(10.0, age=1.0), 10.0)               # a stale frame: MAX_AGE_S at most
    assert old[0] == pytest.approx(500 + 100 * fs.MAX_AGE_S)
    fast = _state(10.0, age=0.06)
    fast['vel'] = (0.0, 900.0)
    assert fs.cursor_target(fast, 10.0) == pytest.approx((500, 300 + fs.MAX_AHEAD_PX))


def test_cursor_stays_inside_the_play_area():
    state = _state(10.0)
    state['xy'] = (900.0, -50.0)
    assert fs.cursor_target(state, 10.0) == (846, 62)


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
                        (-fl.PLAY_RECT[0], -fl.PLAY_RECT[1], 768, 599) if frame.shape[0] > 100 else None)
    monkeypatch.setattr(fs, 'is_standby', lambda frame, rect: False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.0)
    monkeypatch.setattr(fs, 'CLOCK_SLACK_S', 1e12)                  # this capture's clock is the test's own
    monkeypatch.setattr(fs, 'cursor_pos', lambda: None)
    import src.common.vkeys as vk
    def clicked(*args, **kwargs):
        raise AssertionError('clicked')
    monkeypatch.setattr(vk, 'mouse_left_click', clicked)
    solver = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: moves.append((x, y)))
    summary = solver.run()
    assert 'error' not in summary and summary['lock'] is not None and summary['frames'] > 0
    assert summary['fields'] == 1                                   # the same still frame: then repeats
    assert all(abs(x - 515) <= 6 and abs(y - 196) <= 6 for x, y in moves)   # held on the lock
    for name in ('summary.json', 'solver.jsonl', 'lock_mask.png'):
        assert (tmp_path / name).exists()


def test_solver_stops_when_the_mouse_cannot_be_moved(monkeypatch, tmp_path):
    frame = cv2.imread(str(FIX / 'figure_countdown_play.jpg'))

    class Capture:
        window = {'left': 0, 'top': 0}
        calls = 0

        @property
        def image_time(self):
            return time.perf_counter()

        @property
        def frame(self):
            Capture.calls += 1
            return frame.copy()
    monkeypatch.setattr(fs.config, 'capture', Capture(), raising=False)
    monkeypatch.setattr(fs, 'window_rect', lambda frame, family, last=None:
                        (-fl.PLAY_RECT[0], -fl.PLAY_RECT[1], 768, 599))
    monkeypatch.setattr(fs, 'is_standby', lambda frame, rect: False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.0)
    monkeypatch.setattr(fs, 'cursor_pos', lambda: None)
    monkeypatch.setattr(fs, 'MAX_RUN_S', 5.0)

    def broken(x, y):
        raise OSError('no driver')
    summary = fs.FigureSolver(log_dir=str(tmp_path), move=broken).run()
    assert summary['lock'] is not None and summary['error'].startswith('mouse')
    assert (tmp_path / 'summary.json').exists()


def test_capture_time_from_another_clock_is_not_trusted(monkeypatch):
    class Capture:
        image_time = 1.79e9                                         # wall-clock seconds, not perf_counter
    monkeypatch.setattr(fs.config, 'capture', Capture(), raising=False)
    assert abs(fs._capture_time() - time.perf_counter()) < 0.5
    Capture.image_time = time.perf_counter() - 0.02
    assert fs._capture_time() == Capture.image_time


def test_solver_gives_up_without_a_lock(monkeypatch, tmp_path):
    blank = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)             # the game window, no white shape

    class Capture:
        window = {'left': 0, 'top': 0}
        image_time = None

        @property
        def frame(self):
            return blank.copy()
    monkeypatch.setattr(fs.config, 'capture', Capture(), raising=False)
    monkeypatch.setattr(fs, 'window_rect', lambda frame, family, last=None:
                        (-fl.PLAY_RECT[0], -fl.PLAY_RECT[1], 768, 599))
    monkeypatch.setattr(fs, 'is_standby', lambda frame, rect: False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.0)
    monkeypatch.setattr(fs, 'NO_LOCK_GIVE_UP_S', 0.2)
    moves = []
    summary = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: moves.append((x, y))).run()
    assert summary['lock'] is None and summary['frames'] == 0 and not moves
