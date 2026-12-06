"""Play the figure-tracking Lie Detector: keep the cursor on the fading shape (best effort).

Started by the Notifier when the figure minigame window shows (the bot is
already stopped, the siren sounded). Interim solver: the research tracker
(src/detection/figure_tracker.py, ~95% of simulated rounds) on our real
rounds, while every round is logged to make it accurate.

* Solver thread: the latest capture image only (never a queue). Finds the game
  window (its title) and skips the standby window; locks on the solid-white
  target during the countdown; then tracks it every frame.
* Cursor thread (~100 Hz): the last estimate moved on by its velocity
  (capture/solve latency + LEAD_S), lightly smoothed, clamped inside the play
  area, through vkeys.mouse_move_to. No clicks or keys, ever.
* Guards: before the lock, or when the evidence has been weak for HOLD_AFTER_S,
  the cursor holds the last confident point instead of coasting away. Stops
  when the game window is gone for GONE_FRAMES frames, ROUND_S after the lock,
  or after MAX_RUN_S.
* Log: solver.jsonl (one line per solved frame) and summary.json (lock, result
  from the game's own success/fail sprites) in logs/debug/figure_solver/.
"""

import json
import math
import os
import threading
import time

import cv2
import numpy as np

from src.common import config
from src.common.vkeys import mouse_move_to
from src.detection.figure_tracker import PLAY_RECT, FigureTracker, LockFinder, is_standby
from src.modules.burst_recorder import cursor_pos, window_rect

LOG_DIR = os.path.join('logs', 'debug', 'figure_solver')
FAMILY = 'figure'
CURSOR_HZ = 100
LEAD_S = 0.04               # capture + solve + input latency, predicted ahead
SMOOTH_TAU_S = 0.015        # cursor low-pass time constant
EDGE_MARGIN = 12            # px kept inside the play area
HOLD_AFTER_S = 0.25         # weak evidence this long: hold the last confident point
GONE_FRAMES = 3
ROUND_S = 25.0              # after the lock
MAX_RUN_S = 60.0            # from start, whatever happens
NO_LOCK_AFTER_S = 4.0       # game window up this long without a still white blob: start at the known spawn
DEFAULT_SPAWN = (515.0, 196.0)   # play-area px; both VMs' first rounds (2026-11-30)
RESULT_WATCH_S = 4.0
RESULT_MIN = 0.9
POLL_S = 0.002
RESULT_SPRITES = {'success': 'assets/game/ui.figure.success.png', 'fail': 'assets/game/ui.figure.fail.png'}


class FigureSolver:
    """One figure round: track the shape and steer the cursor; ``run`` blocks until done."""

    def __init__(self, log_dir=LOG_DIR, move=mouse_move_to):
        self._log_dir = log_dir
        self._move = move
        self._lock = threading.Lock()
        self._state = None          # dict: screen xy, velocity, confident xy, play rect, time
        self._stop = threading.Event()
        self.lines = []
        self.summary = {'lock': None, 'lock_at': None, 'frames': 0, 'solve_ms': [], 'result': None}

    def run(self):
        """Solve until the round ends; returns the summary."""
        cursor = threading.Thread(target=self._cursor_loop, daemon=True)
        cursor.start()
        try:
            self._solve_loop()
        except Exception as e:  # never leave the cursor thread running on an error
            print(f'[FigureSolver] stopped on error: {e}')
            self.summary['error'] = str(e)
        finally:
            self._stop.set()
            cursor.join(timeout=2)
            self.summary['result'] = self._watch_result()
            self._write_logs()
        return self.summary

    # --- solver ---------------------------------------------------------------

    def _solve_loop(self):
        started = time.perf_counter()
        tracker, rect, last, gone, locked_at, game_since = FigureTracker(), None, None, 0, None, None
        lock_finder = LockFinder()
        while time.perf_counter() - started < MAX_RUN_S:
            if locked_at is not None and time.perf_counter() - locked_at > ROUND_S:
                return
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(POLL_S)
                continue
            last = frame
            rect = window_rect(frame, FAMILY, rect)
            if rect is None:
                gone += 1
                if locked_at is not None and gone >= GONE_FRAMES:
                    return
                continue
            gone = 0
            if locked_at is None and is_standby(frame, rect):
                continue
            play, origin = self._play_area(frame, rect)
            if play is None:
                continue
            t = getattr(config.capture, 'image_time', None) or time.perf_counter()
            game_since = game_since or time.perf_counter()
            if locked_at is None:
                lock = lock_finder.update(play, t)
                if lock is None and time.perf_counter() - game_since >= NO_LOCK_AFTER_S:
                    lock = DEFAULT_SPAWN
                    self.summary['lock_fallback'] = True
                if lock is None:
                    continue
                locked_at = time.perf_counter()
                self.summary['lock'], self.summary['lock_at'] = list(lock), round(locked_at - started, 3)
                print(f'[FigureSolver] locked on at play-area {tuple(round(v) for v in lock)}')
            else:
                lock = None
            solve_start = time.perf_counter()
            est = tracker.update(play, t, lock=lock)
            solve_ms = (time.perf_counter() - solve_start) * 1000
            self._publish(est, tracker, origin, play.shape)
            self._log_frame(t, est, tracker, origin, solve_ms)

    @staticmethod
    def _play_area(frame, rect):
        """(play-area crop, its top-left in client px) or (None, None) if the window is clipped."""
        x, y, w, h = rect
        x0, y0, x1, y1 = PLAY_RECT
        if w < x1 or h < y1:
            return None, None
        return frame[y + y0:y + y1, x + x0:x + x1], (x + x0, y + y0)

    def _publish(self, est, tracker, origin, play_shape):
        client = _client_origin()
        screen = (client[0] + origin[0] + est[0], client[1] + origin[1] + est[1])
        now = time.perf_counter()
        confident = tracker.mode in ('residual', 'warmup', 'init')
        with self._lock:
            previous = self._state or {}
            self._state = {
                'xy': screen,
                'vel': tracker.velocity,
                'at': now,
                'confident_xy': screen if confident else previous.get('confident_xy', screen),
                'last_confident_at': now if confident else previous.get('last_confident_at', now),
                'bounds': (client[0] + origin[0] + EDGE_MARGIN, client[1] + origin[1] + EDGE_MARGIN,
                           client[0] + origin[0] + play_shape[1] - EDGE_MARGIN,
                           client[1] + origin[1] + play_shape[0] - EDGE_MARGIN),
                'commanded': previous.get('commanded'),      # the cursor loop's last move, for the log
            }

    def _log_frame(self, t, est, tracker, origin, solve_ms):
        self.summary['frames'] += 1
        self.summary['solve_ms'].append(round(solve_ms, 2))
        with self._lock:
            commanded = self._state and self._state.get('commanded')
        self.lines.append({'t': t, 'est_play': [round(est[0], 1), round(est[1], 1)], 'play_origin': list(origin),
                           'vel': [round(v, 1) for v in tracker.velocity], 'evidence': round(tracker.evidence, 3),
                           'mode': tracker.mode, 'solve_ms': round(solve_ms, 2),
                           'commanded': commanded, 'cursor': cursor_pos()})

    # --- cursor ---------------------------------------------------------------

    def _cursor_loop(self):
        period = 1.0 / CURSOR_HZ
        pos, last_tick = None, time.perf_counter()
        while not self._stop.is_set():
            now = time.perf_counter()
            with self._lock:
                state = dict(self._state) if self._state else None
            if state is not None:
                target = cursor_target(state, now)
                if pos is None:
                    pos = target
                alpha = 1.0 - math.exp(-(now - last_tick) / SMOOTH_TAU_S)
                pos = (pos[0] + alpha * (target[0] - pos[0]), pos[1] + alpha * (target[1] - pos[1]))
                point = (int(round(pos[0])), int(round(pos[1])))
                self._move(*point)
                with self._lock:
                    if self._state is not None:
                        self._state['commanded'] = list(point)
            last_tick = now
            time.sleep(period)

    # --- result and logs ---------------------------------------------------------

    def _watch_result(self):
        """'success' / 'fail' from the game's own result sprites shown after the round, else None."""
        deadline = time.perf_counter() + RESULT_WATCH_S
        sprites = {k: cv2.imread(p, cv2.IMREAD_UNCHANGED) for k, p in RESULT_SPRITES.items()}
        last = None
        while time.perf_counter() < deadline:
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(0.05)
                continue
            last = frame
            for name, sprite in sprites.items():
                if sprite is not None and _sprite_score(frame, sprite) >= RESULT_MIN:
                    return name
        return None

    def _write_logs(self):
        try:
            os.makedirs(self._log_dir, exist_ok=True)
            with open(os.path.join(self._log_dir, 'solver.jsonl'), 'w', encoding='utf-8') as f:
                for line in self.lines:
                    f.write(json.dumps(line) + '\n')
            summary = dict(self.summary)
            times = summary.pop('solve_ms')
            summary['solve_ms_p50'] = float(np.median(times)) if times else None
            summary['solve_ms_p95'] = float(np.percentile(times, 95)) if times else None
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(summary, f, indent=1)
            print(f'[FigureSolver] round over: result={summary["result"]}, {summary["frames"]} frames, '
                  f'solve p50 {summary["solve_ms_p50"]} ms')
        except OSError as e:
            print(f'[FigureSolver] logs not written: {e}')


def cursor_target(state, now):
    """Where the cursor should be now: predicted estimate, or the held point when unsure; clamped."""
    if now - state['last_confident_at'] > HOLD_AFTER_S:
        x, y = state['confident_xy']
    else:
        ahead = now - state['at'] + LEAD_S
        x = state['xy'][0] + state['vel'][0] * ahead
        y = state['xy'][1] + state['vel'][1] * ahead
    left, top, right, bottom = state['bounds']
    return min(max(x, left), right), min(max(y, top), bottom)


def _sprite_score(frame, sprite):
    bgr = np.ascontiguousarray(sprite[..., :3])
    mask = cv2.merge([sprite[..., 3]] * 3)
    if frame.shape[0] < bgr.shape[0] or frame.shape[1] < bgr.shape[1]:
        return 0.0
    result = cv2.matchTemplate(frame, bgr, cv2.TM_CCORR_NORMED, mask=mask)
    result[~np.isfinite(result)] = 0
    return float(result.max())


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
