"""Figure-tracking Lie Detector: lock-on, standby rejection, tracking and the cursor."""

import json
import threading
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


def _under_the_digits():
    """(play-area frame, t) of the round whose target sat under the countdown (another machine, 2026-12-21)."""
    folder = FIX / 'figure_countdown_under_digits_2112'
    meta = json.loads((folder / 'frames.json').read_text())
    x, y = meta['at']
    for item in meta['frames']:
        crop = cv2.imread(str(folder / item['file']))
        play = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        play[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
        yield play, item['t']


def test_lock_finds_a_target_under_the_countdown_by_the_second_way():
    """A thin X whose centre is 3 px inside the countdown band, hidden in part by the digits' glow in turn:
    never one still candidate for the first way, so the round had no lock and was lost."""
    finder, lock, locked_at = fl.LockFinder(), None, None
    for play, t in _under_the_digits():
        if lock is None:
            lock = finder.update(play, t)
            locked_at = t if lock is not None else None
    assert lock is not None and finder.bridged
    assert abs(lock[0] - 334) <= 4 and abs(lock[1] - 177) <= 4
    assert 880 <= int(finder.mask.sum()) <= 1000                   # the whole X, not the part a digit left of it
    assert fl.LOCK_STILL_S + fl.BRIDGE_WAIT_S <= locked_at < 1.9   # the first way had its turn; START shows at 1.9 s


def test_the_first_way_alone_never_locks_on_that_target():
    tracks = fl.LockFinder()
    locks = [tracks._still_lock(found, {blob[3]: np.flatnonzero(labels == blob[3]) for blob in found}, white.shape, t)
             for play, t in _under_the_digits()
             for found, labels, white in [fl.white_blobs(play)]]
    assert locks and all(lock is None for lock in locks)


def test_the_second_way_does_not_take_a_lock_from_the_first():
    """Maple 2026-12-01: the first way locks this round; the second must leave time, place and mask as they are."""
    folder = FIX / 'figure_countdown_maple_2012'
    meta = json.loads((folder / 'frames.json').read_text())
    x0, y0, x1, y1 = fl.PLAY_RECT
    finder, lock = fl.LockFinder(), None
    for item in meta['frames']:
        lock = lock or finder.update(cv2.imread(str(folder / item['file']))[y0:y1, x0:x1], item['t'])
    assert lock is not None and not finder.bridged


def test_countdown_text_is_never_the_second_ways_lock():
    """A digit's white core and START's letters sit in the band in their glow, still for a second each."""
    def draw(frame):
        cv2.rectangle(frame, (350, 90), (410, 160), (255, 200, 120), -1)     # the glow
        cv2.rectangle(frame, (368, 100), (392, 150), (255, 255, 255), -1)    # the digit's white core, 1.3k px
    finder = fl.LockFinder()
    assert all(finder.update(frame, t) is None for frame, t in _still_frames(draw, seconds=3.0))


def test_a_white_blob_that_moves_is_not_one_blob_for_the_second_way():
    """After START the target moves: its pixels leave the shape it had, so it does not count as staying."""
    finder = fl.LockFinder()
    for i in range(3 * FPS):
        frame = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        x = 300 + 4 * i                                             # 4 px a frame, across the band
        cv2.rectangle(frame, (x, 120), (x + 10, 170), (255, 255, 255), -1)
        assert finder.update(frame, i / FPS) is None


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
    carried = fs.carried_age(1.0)
    assert fs.FULL_AGE_S < carried < fs.MAX_AGE_S
    assert old[0] == pytest.approx(500 + 100 * carried)
    assert fs.carried_age(0.1) == 0.1 and fs.carried_age(-1.0) == 0.0
    fast = _state(10.0, age=0.06)
    fast['vel'] = (0.0, 900.0)
    assert fs.cursor_target(fast, 10.0) == pytest.approx((500, 300 + fs.MAX_AHEAD_PX))


def test_cursor_turns_back_at_the_wall_like_the_shape():
    state = _state(10.0, age=0.1)
    wall = state['bounds'][2] + fs.EDGE_MARGIN - fs.WALL_PX
    state.update(xy=(wall - 5.0 - state['origin'][0], state['xy'][1]), vel=(200.0, 0.0))      # 20 px on, 5 to the wall
    assert fs.cursor_target(state, 10.0)[0] == pytest.approx(wall - 15.0)
    assert fs.bounce(3.0, -2.0, 5.0, 50.0) == 1.0                     # already beyond it: only moved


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


# --- timing, priorities, the benchmark (Maple 2026-12-09: 180 ms an update in the first live round) ---

def _still_round(monkeypatch):
    """A capture showing the countdown frame for 40 reads, then nothing (as in the test above)."""
    frame = cv2.imread(str(FIX / 'figure_countdown_play.jpg'))

    class Capture:
        window = {'left': 0, 'top': 0}
        calls = 0

        @property
        def image_time(self):
            return Capture.calls * 0.04

        @property
        def frame(self):
            Capture.calls += 1
            return frame.copy() if Capture.calls < 40 else np.zeros((10, 10, 3), np.uint8)
    monkeypatch.setattr(fs.config, 'capture', Capture(), raising=False)
    monkeypatch.setattr(fs, 'window_rect', lambda frame, family, last=None:
                        (-fl.PLAY_RECT[0], -fl.PLAY_RECT[1], 768, 599) if frame.shape[0] > 100 else None)
    monkeypatch.setattr(fs, 'is_standby', lambda frame, rect: False)
    monkeypatch.setattr(fs, 'RESULT_WATCH_S', 0.0)
    monkeypatch.setattr(fs, 'CLOCK_SLACK_S', 1e12)
    monkeypatch.setattr(fs, 'cursor_pos', lambda: None)


def test_every_update_is_timed_on_three_clocks_and_by_stage(monkeypatch, tmp_path):
    _still_round(monkeypatch)
    started = time.perf_counter()
    summary = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None, detected_at=started - 1.5).run()
    rows = [json.loads(line) for line in (tmp_path / 'solver.jsonl').read_text().splitlines()]
    timed = {'solve_ms', 'process_ms', 'thread_ms', 'stages_ms', 'age_start_ms', 'age_ms'}
    assert rows and all(timed <= set(row) for row in rows)
    saved = json.loads((tmp_path / 'summary.json').read_text())
    assert saved['timing']['new']['n'] == summary['fields'] == 1
    assert saved['timing']['repeat']['n'] == summary['frames'] - 1       # repeats are kept apart
    assert set(saved['timing']['new']) == {'n', 'wall_ms', 'wall_mean_ms', 'process_mean_ms',
                                           'thread_mean_ms', 'age_ms', 'off_cpu_mean_ms',
                                           'others_cpu_mean_ms'}
    assert 1.5 <= saved['detect_to_start_s'] < 3.0 and saved['detect_to_lock_s'] >= saved['detect_to_start_s']
    assert len(saved['cursor_tick_ms']) == 3 and saved['cursor_tick_ms'][0] is not None
    assert 'free_mb_start' in saved and 'free_mb_end' in saved and saved['cv_threads'] == fs.CV_THREADS


def test_the_cursor_gets_the_highest_priority_and_everything_is_put_back(monkeypatch, tmp_path):
    _still_round(monkeypatch)
    set_to = []
    monkeypatch.setattr(fs.thread_priority, 'current', lambda: 0)
    monkeypatch.setattr(fs.thread_priority, 'set_current',
                        lambda priority: set_to.append((threading.current_thread() is threading.main_thread(),
                                                        priority)))
    threads_before = cv2.getNumThreads()
    fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None).run()
    assert (True, fs.thread_priority.ABOVE_NORMAL) in set_to           # the solver (this thread, in the test)
    assert (False, fs.thread_priority.HIGHEST) in set_to               # the cursor thread
    assert set_to[-1] == (True, 0)                                     # the caller's own priority again
    assert cv2.getNumThreads() == threads_before


def test_opencv_threads_are_restored_when_the_solver_fails(monkeypatch, tmp_path):
    _still_round(monkeypatch)

    def broken(self):
        assert cv2.getNumThreads() == fs.CV_THREADS
        raise RuntimeError('capture gone')
    monkeypatch.setattr(fs.FigureSolver, '_solve_loop', broken)
    threads_before = cv2.getNumThreads()
    summary = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None).run()
    assert summary['error'] == 'capture gone' and cv2.getNumThreads() == threads_before


def test_the_clocks_give_wall_process_and_thread_time():
    clocks = fs.Clocks()
    sum(i * i for i in range(200000))
    wall, process, thread = clocks.ms()
    assert wall > 0 and process >= 0 and thread >= 0


def test_the_benchmark_times_the_tracker_on_the_bundled_clip(capsys):
    result = fs.benchmark()
    assert result['fields'] >= 30 and 0 < result['wall_ms'][0] <= result['wall_ms'][1]
    assert '[FigureSolver] benchmark:' in capsys.readouterr().out
    assert fs.benchmark('no/such/clip.npz') is None


def test_the_tracker_still_gives_the_estimates_recorded_for_the_bundled_clip():
    # the reference was written by the tracker of plan v32 (slow updates); speed-ups must not move it
    clip = np.load(fs.BENCH_CLIP)
    lock = tuple(float(v) for v in clip['lock'])
    tracker = FigureTracker(lock, clip['mask'].astype(bool), float(clip['t0']))
    clip_frames = zip(clip['frames'], clip['times'], strict=True)
    got = np.array([tracker.update(frame, float(t)) for frame, t in clip_frames])
    assert np.abs(got - clip['expected']).max() <= 0.01
    assert set(tracker.timings) == {'motion', 'background', 'filter'}
    assert all(wall >= 0 and cpu >= 0 for wall, cpu in tracker.timings.values())


def test_overlapping_users_of_few_opencv_threads_put_the_first_count_back():
    # a round and the start-up benchmark may overlap; the setting is the whole process's
    before = cv2.getNumThreads()
    with fs.few_cv_threads():
        with fs.few_cv_threads():
            assert cv2.getNumThreads() == fs.CV_THREADS
        assert cv2.getNumThreads() == fs.CV_THREADS       # the outer one still runs
    assert cv2.getNumThreads() == before


def test_time_off_the_cpu_and_the_other_threads_cpu_are_told_apart(tmp_path):
    # wall 100, the whole process 130, this thread 40: 60 ms not running, 90 ms used by other threads
    solver = fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None)
    solver._timed[True] = [(100.0, 130.0, 40.0, 120.0), (50.0, 30.0, 60.0, 70.0)]   # 2nd: clock rounding
    new = solver._timing_summary()['timing']['new']
    assert new['off_cpu_mean_ms'] == 30.0 and new['others_cpu_mean_ms'] == 45.0     # never negative


def test_the_benchmark_gives_way_to_a_live_round(monkeypatch, capsys):
    monkeypatch.setitem(fs._live, 'rounds', 1)
    assert fs.round_running() and fs.benchmark() is None
    assert 'a live round began' in capsys.readouterr().out


def test_a_running_solver_counts_as_a_live_round_and_no_longer_after(monkeypatch, tmp_path):
    _still_round(monkeypatch)
    seen = []
    real = fs.FigureSolver._solve_loop

    def loop(self):
        seen.append(fs.round_running())
        real(self)
    monkeypatch.setattr(fs.FigureSolver, '_solve_loop', loop)
    fs.FigureSolver(log_dir=str(tmp_path), move=lambda x, y: None).run()
    assert seen == [True] and not fs.round_running()


# --- slow updates: motion is measured against a frame captured shortly before ---------------

def _bench_tracker():
    clip = np.load(fs.BENCH_CLIP)
    lock = tuple(float(v) for v in clip['lock'])
    return clip, FigureTracker(lock, clip['mask'].astype(bool), float(clip['t0']))


def _slow_run(clip, tracker, every, with_earlier=True):
    """Every EVERY-th frame of the clip, with or without the frames between; the pair gap after each update."""
    frames, times, pairs = clip['frames'], clip['times'], []
    for k in range(0, len(frames), every):
        earlier = [(frames[j], float(times[j])) for j in range(max(0, k - 4), k)] if with_earlier else ()
        tracker.update(frames[k], float(times[k]), earlier)
        pairs.append(tracker.pf.pair_dt)
    return pairs


def test_a_slow_tracker_measures_motion_over_a_short_gap():
    clip, tracker = _bench_tracker()
    gaps = [gap for gap in _slow_run(clip, tracker, 4) if gap is not None]
    assert len(gaps) >= 5                                   # only once the target has left its place
    assert min(gaps) >= 0.010 and np.median(gaps) < 0.05    # the updates themselves are ~120 ms apart


def test_without_the_frames_between_a_slow_tracker_uses_the_last_one_it_solved():
    clip, tracker = _bench_tracker()
    assert set(_slow_run(clip, tracker, 4, with_earlier=False)) == {None}


def test_a_fast_tracker_is_not_changed_by_the_earlier_frames():
    clip, with_frames = _bench_tracker()
    _, without = _bench_tracker()
    assert set(_slow_run(clip, with_frames, 1)) == {None}
    _slow_run(clip, without, 1, with_earlier=False)
    assert with_frames.pf.pose == without.pf.pose


def test_a_repeated_picture_is_never_the_one_motion_is_measured_against():
    clip, tracker = _bench_tracker()
    frames, times = clip['frames'], clip['times']
    for k in range(0, 36, 4):
        tracker.update(frames[k], float(times[k]))
    now, repeat, real = float(times[40]), frames[40].copy(), frames[38]
    tracker.update(frames[40], now, [(real, now - 0.05), (repeat, now - 0.017)])     # the newest one is the same picture
    assert tracker.pf.pair_dt == pytest.approx(0.05)


def test_a_repeat_of_the_last_solved_picture_changes_nothing():
    clip, tracker = _bench_tracker()
    frames, times = clip['frames'], clip['times']
    for k in range(0, 37, 4):
        tracker.update(frames[k], float(times[k]))
    fields, pose = tracker.fields, tracker.pf.pose
    tracker.update(frames[36].copy(), float(times[36]) + 0.1, [(frames[30], float(times[36]) + 0.05)])
    assert tracker.fields == fields and tracker.pf.pose == pose


def test_a_long_step_is_predicted_as_several_ordinary_ones(monkeypatch):
    _, tracker = _bench_tracker()
    steps = []
    monkeypatch.setattr(tracker.pf, '_predict_field', steps.append)
    tracker.pf._predict(0.2)
    assert steps == pytest.approx([0.05] * 4)
    steps.clear()
    tracker.pf._predict(0.031)
    assert steps == [0.031]


def test_the_recent_frames_keep_what_the_solver_skipped(monkeypatch):
    class Capture:
        frame, image_time = None, None
    monkeypatch.setattr(fs.config, 'capture', Capture)
    recent = fs.RecentFrames(size=3)
    recent.look()
    assert recent.before(99.0) == []
    frames, start = [np.zeros((2, 2, 3), np.uint8) for _ in range(5)], time.perf_counter()
    for k, frame in enumerate(frames):
        Capture.frame, Capture.image_time = frame, start + k / 100
        recent.look()
        recent.look()                                       # the same frame again is not a new one
    assert [at for _, at in recent.before(start + 0.04)] == [start + 0.02, start + 0.03]
    assert recent.before(start + 0.04)[1][0] is frames[3]
    recent.clear()
    assert recent.before(start + 1.0) == []


def test_frames_stamped_on_another_clock_are_not_used(monkeypatch):
    class Capture:
        frame, image_time = np.zeros((2, 2, 3), np.uint8), 1.79e9     # wall-clock seconds, not perf_counter
    monkeypatch.setattr(fs.config, 'capture', Capture)
    recent = fs.RecentFrames()
    recent.look()
    assert recent.before(9e9) == []


def test_a_frame_whose_capture_time_is_changing_is_not_kept(monkeypatch):
    class Capture:
        frame = np.zeros((2, 2, 3), np.uint8)
        times = iter([time.perf_counter(), time.perf_counter() + 0.017])

        @property
        def image_time(self):
            return next(self.times)
    monkeypatch.setattr(fs.config, 'capture', Capture())
    recent = fs.RecentFrames()
    recent.look()
    assert recent.before(99.0) == []
