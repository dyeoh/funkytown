"""Play the figure-tracking Lie Detector: keep the cursor on the fading shape.

Started by the Notifier when the figure minigame window shows (the bot is
already stopped, the siren sounded).

* Solver thread: the latest capture image only (never a queue). Finds the game
  window (its title) and skips the standby window; locks on the solid-white
  target during the countdown (src/detection/figure/lock.py); then tracks it
  every frame (src/detection/figure/tracker.py).
* Cursor thread (~100 Hz): the tracker's point, carried on by the shape's
  travel and turn for the age of the frame it came from (capped), lightly
  smoothed, clamped inside the play area, through vkeys.mouse_move_to. No
  clicks or keys, ever.
* Stops when the game window is gone for GONE_FRAMES frames, ROUND_S after the
  lock, NO_LOCK_GIVE_UP_S without a lock, or after MAX_RUN_S.
* Log: solver.jsonl (one line per solved frame), lock_mask.png and
  summary.json (lock, shape, timing, result from the game's own success/fail
  sprites) in the round's folder. With the recorder's frames the round can be
  re-run offline.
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
from src.detection.figure.lock import PLAY_RECT, LockFinder, is_standby
from src.detection.figure.template import aim_point
from src.detection.figure.tracker import FigureTracker
from src.modules.burst_recorder import cursor_pos, window_rect

LOG_DIR = os.path.join('logs', 'debug', 'figure_solver')
FAMILY = 'figure'
CURSOR_HZ = 100
MAX_AGE_S = 0.065           # the tracker's point is carried on for at most this much frame age
MAX_AHEAD_PX = 18.0         # ... and at most this far
SMOOTH_TAU_S = 0.015        # cursor low-pass time constant
EDGE_MARGIN = 12            # px kept inside the play area
GONE_FRAMES = 3
ROUND_S = 25.0              # after the lock
MAX_RUN_S = 60.0            # from start, whatever happens
NO_LOCK_GIVE_UP_S = 15.0    # game window up this long without a still white shape: it has faded by now
RESULT_WATCH_S = 4.0
RESULT_MIN = 0.9
POLL_S = 0.002
CLOCK_SLACK_S = 1.0         # a capture time further than this from now is not on the solver's clock
RESULT_SPRITES = {'success': 'assets/game/ui.figure.success.png', 'fail': 'assets/game/ui.figure.fail.png'}


class FigureSolver:
    """One figure round: track the shape and steer the cursor; ``run`` blocks until done."""

    def __init__(self, log_dir=LOG_DIR, move=mouse_move_to):
        self._log_dir = log_dir
        self._move = move
        self._lock = threading.Lock()
        self._state = None          # what the cursor thread follows (see _publish)
        self._stop = threading.Event()
        self._rect, self._last_frame, self._gone, self._window_gone = None, None, 0, False
        self._game_since, self._fields, self._lock_mask = None, -1, None
        self.lines = []
        self.summary = {'lock': None, 'lock_at': None, 'frames': 0, 'fields': 0, 'solve_ms': [],
                        'result': None}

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
            try:
                self.summary['result'] = self._watch_result()
            except Exception as e:  # the round's logs matter more than its result
                print(f'[FigureSolver] result not read: {e}')
            self._write_logs()
        return self.summary

    # --- solver ---------------------------------------------------------------

    def _solve_loop(self):
        started = time.perf_counter()
        lock_finder, tracker, locked_at = LockFinder(), None, None
        while time.perf_counter() - started < MAX_RUN_S and not self._round_over(locked_at):
            if self._stop.is_set():
                return
            view = self._next_view(locked_at is not None)
            if view is None:
                continue
            play, origin, t = view
            if tracker is None:
                tracker = self._lock_on(lock_finder, play, t, started)
                locked_at = None if tracker is None else time.perf_counter()
                continue
            solve_start = time.perf_counter()
            tracker.update(play, t)
            solve_ms = (time.perf_counter() - solve_start) * 1000
            new_field = self._publish(tracker, t, origin, play.shape)
            self._log_frame(t, tracker, origin, solve_ms, new_field)

    def _round_over(self, locked_at):
        now = time.perf_counter()
        if locked_at is not None:
            return self._window_gone or now - locked_at > ROUND_S
        return self._game_since is not None and now - self._game_since > NO_LOCK_GIVE_UP_S

    def _next_view(self, locked):
        """(play-area crop, its top-left in client px, capture time) of a new game frame, or None."""
        frame = config.capture.frame if config.capture is not None else None
        if frame is None or frame is self._last_frame:
            time.sleep(POLL_S)
            return None
        self._last_frame = frame
        self._rect = window_rect(frame, FAMILY, self._rect)
        if self._rect is None:
            self._gone += 1
            self._window_gone = locked and self._gone >= GONE_FRAMES
            return None
        self._gone = 0
        if not locked and is_standby(frame, self._rect):
            return None
        play, origin = self._play_area(frame, self._rect)
        if play is None:
            return None
        self._game_since = self._game_since or time.perf_counter()
        return play, origin, _capture_time()

    def _lock_on(self, lock_finder, play, t, started):
        """The tracker once the still white shape is found, else None."""
        lock = lock_finder.update(play, t)
        if lock is None:
            return None
        tracker = FigureTracker(lock, lock_finder.mask, t)
        self._lock_mask = lock_finder.mask
        self.summary.update({
            'lock': [round(lock[0], 1), round(lock[1], 1)],
            'lock_at': round(time.perf_counter() - started, 3),
            'lock_area': int(lock_finder.mask.sum()),
            'shape': {'period': tracker.pf.period, 'thin': bool(tracker.pf.smp.thin), 'round': tracker.round,
                      'size': round(tracker.size * 2, 1)},
        })
        print(f'[FigureSolver] locked on at play-area {tuple(round(v) for v in lock)}, '
              f'{self.summary["lock_area"]} px')
        return tracker

    @staticmethod
    def _play_area(frame, rect):
        """(play-area crop, its top-left in client px) or (None, None) if the window is clipped."""
        x, y, w, h = rect
        x0, y0, x1, y1 = PLAY_RECT
        if w < x1 or h < y1:
            return None, None
        return frame[y + y0:y + y1, x + x0:x + x1], (x + x0, y + y0)

    def _publish(self, tracker, t, origin, play_shape):
        """Hand the tracker's new point to the cursor thread; False for a repeated field.

        A repeated field changes nothing, and must not restart the cursor's
        carry-on from an old point.
        """
        if tracker.fields == self._fields:
            return False
        self._fields = tracker.fields
        client = _client_origin()
        left, top = client[0] + origin[0], client[1] + origin[1]
        state = tracker.aim_state()
        state['origin'] = (left, top)
        state['t'] = t
        state['bounds'] = (left + EDGE_MARGIN, top + EDGE_MARGIN,
                           left + play_shape[1] - EDGE_MARGIN, top + play_shape[0] - EDGE_MARGIN)
        with self._lock:
            state['commanded'] = (self._state or {}).get('commanded')    # the cursor loop's last move
            self._state = state
        return True

    def _log_frame(self, t, tracker, origin, solve_ms, new_field):
        self.summary['frames'] += 1
        if new_field:
            self.summary['fields'] += 1
            self.summary['solve_ms'].append(round(solve_ms, 2))
        with self._lock:
            commanded = self._state and self._state.get('commanded')
        row = tracker.snapshot()
        row.update({'t': t, 'new': new_field, 'play_origin': list(origin), 'solve_ms': round(solve_ms, 2),
                    'age_ms': round((time.perf_counter() - t) * 1000, 1),
                    'commanded': commanded, 'cursor': cursor_pos()})
        self.lines.append(row)
        self.summary.update(proposals=tracker.proposals, restarts=tracker.restarts, jumps=tracker.jumps)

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
                if not self._move_to(point):
                    return
                with self._lock:
                    if self._state is not None:
                        self._state['commanded'] = list(point)
            last_tick = now
            time.sleep(period)

    def _move_to(self, point):
        """Move the mouse; False (and the round stops) if the driver fails."""
        try:
            self._move(*point)
        except Exception as e:  # a solver steering a mouse that does not move is worse than none
            print(f'[FigureSolver] mouse move failed: {e}')
            self.summary['error'] = f'mouse: {e}'
            self._stop.set()
            return False
        return True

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
            if self._lock_mask is not None:
                mask_path = os.path.join(self._log_dir, 'lock_mask.png')
                cv2.imwrite(mask_path, self._lock_mask.astype(np.uint8) * 255)
            summary = dict(self.summary)
            times = summary.pop('solve_ms')
            summary['solve_ms_p50'] = float(np.median(times)) if times else None
            summary['solve_ms_p95'] = float(np.percentile(times, 95)) if times else None
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(summary, f, indent=1)
            print(f'[FigureSolver] round over: result={summary["result"]}, {summary["fields"]} fields, '
                  f'solve p50 {summary["solve_ms_p50"]} ms')
        except OSError as e:
            print(f'[FigureSolver] logs not written: {e}')


def aim_shift(state, age):
    """How far the aim point has travelled ``age`` seconds on (px): the shape's travel plus its turn.

    The aim point sits ``aim_off`` from the shape's centre, so a turning shape
    carries it sideways as well (a thin 'T' turning at 250 deg/s moves its
    strokes 5 px in 80 ms). Capped at MAX_AHEAD_PX.
    """
    before = aim_point(0.0, 0.0, state['angle'], state['aim_off'])
    after = aim_point(0.0, 0.0, state['angle'] + state['spin'] * age, state['aim_off'])
    dx = state['vel'][0] * age + after[0] - before[0]
    dy = state['vel'][1] * age + after[1] - before[1]
    far = math.hypot(dx, dy)
    if far > MAX_AHEAD_PX:
        dx, dy = dx * MAX_AHEAD_PX / far, dy * MAX_AHEAD_PX / far
    return dx, dy


def cursor_target(state, now):
    """Where the cursor should be now (screen px): the tracker's point carried on, inside the play area."""
    age = min(max(now - state['t'], 0.0), MAX_AGE_S)
    dx, dy = aim_shift(state, age)
    x = state['origin'][0] + state['xy'][0] + dx
    y = state['origin'][1] + state['xy'][1] + dy
    left, top, right, bottom = state['bounds']
    return min(max(x, left), right), min(max(y, top), bottom)


def _capture_time():
    """When the current image was captured (perf_counter clock)."""
    now = time.perf_counter()
    captured = getattr(config.capture, 'image_time', None)
    if captured is None or abs(now - captured) > CLOCK_SLACK_S:      # missing, or not on this clock
        return now
    return captured


def _sprite_score(frame, sprite):
    if sprite.ndim != 3 or sprite.shape[2] != 4:
        return 0.0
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
