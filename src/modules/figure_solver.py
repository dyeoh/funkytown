"""Play the figure-tracking Lie Detector: keep the cursor on the fading shape.

Started by the Notifier when the figure minigame window shows (the bot is
already stopped, the siren sounded).

* Solver thread: the latest capture image only (never a queue). Finds the game
  window (its title) and skips the standby window; locks on the solid-white
  target during the countdown (src/detection/figure/lock.py); then tracks it
  every frame (the tracker src/detection/figure/choice.py picks).
* Cursor thread (~100 Hz): the tracker's point, carried on by the shape's
  travel and turn for the age of the frame it came from (capped, turned back
  at the walls), lightly smoothed, clamped inside the play area, through
  vkeys.mouse_move_to. No clicks or keys, ever. It also keeps the last few
  captured frames (RecentFrames): a slow tracker measures motion against one
  of those and not against the last one it had time for.
* Stops when the game window is gone for GONE_FRAMES frames, ROUND_S after the
  lock, NO_LOCK_GIVE_UP_S without a lock, or after MAX_RUN_S.
* Log: solver.jsonl (one line per solved frame), lock_mask.png and
  summary.json (lock, shape, timing, result from the game's own success/fail
  sprites) in the round's folder. With the recorder's frames the round can be
  re-run offline.
* Result. A pass shows "SUCCESS!" in the middle of the play area for 0.6 s and
  it is over 0.7 s before the window closes (Maple 2026-12-10); no notice box
  follows. A look after the round never saw it, and the bot stayed stopped
  for 8 hours. So the banner's place is kept from every tracked frame
  (BannerRing) and matched once the round is over: nothing is matched while
  the tracker runs. ``result`` is what tells the Notifier the round was passed.
* Timing. The first live round (Maple 2026-12-09) was lost to it: 180 ms an
  update, where the same tracker takes 33 ms on the host PC. So every update
  is timed on three clocks: wall, this thread's CPU and the whole process's
  CPU (all its threads, on all cores). thread: the tracker's own work.
  wall - thread ('off_cpu'): the solver was not running, because another of
  our threads held the interpreter or because the guest gave the core to
  something else. process - thread ('others_cpu'): what the bot's other
  threads used meanwhile. Off the CPU a lot while the others used little:
  the machine was starved, not the bot busy. Windows counts CPU time in
  15.6 ms steps, so the CPU clocks are summed up as means over the round,
  never read off one update. The cursor thread's real tick is logged too,
  and ``benchmark`` gives a machine's baseline on recorded frames.
* The cursor thread runs at the highest thread priority, the solver above
  normal, and OpenCV on CV_THREADS thread(s) while the round lasts.
"""

import collections
import contextlib
import json
import math
import os
import threading
import time

import cv2
import numpy as np

from src.common import config, sysinfo, thread_priority
from src.common.vkeys import mouse_move_to
from src.detection.figure.choice import chosen_kind, make_tracker
from src.detection.figure.lock import PLAY_RECT, LockFinder, is_standby
from src.detection.figure.pose_filter import WALL
from src.detection.figure.template import aim_point
from src.modules.burst_recorder import cursor_pos, window_rect

LOG_DIR = os.path.join('logs', 'debug', 'figure_solver')
FAMILY = 'figure'
CURSOR_HZ = 100
# The tracker's point is carried on for its frame's age: in full up to FULL_AGE_S, then less and
# less (DAMP_TAU_S), and no further than MAX_AGE_S or MAX_AHEAD_PX. Replayed at 75 / 100 ms an
# update (2026-12-16) the mouse was on the shape 1.6 / 3.6 points more often than with the old
# 65 ms and 18 px, and no longer carry did worse; a shape may turn, so it still ends.
FULL_AGE_S, MAX_AGE_S, DAMP_TAU_S = 0.120, 0.160, 0.045
MAX_AHEAD_PX = 50.0
WALL_PX = 2 * WALL          # the shape's centre turns back this far inside the play area
SMOOTH_TAU_S = 0.015        # cursor low-pass time constant
EDGE_MARGIN = 12            # px kept inside the play area
GONE_FRAMES = 3
ROUND_S = 25.0              # after the lock
MAX_RUN_S = 60.0            # from start, whatever happens
NO_LOCK_GIVE_UP_S = 15.0    # game window up this long without a still white shape: it has faded by now
RESULT_WATCH_S = 4.0
# Masked TM_CCOEFF_NORMED of a result sprite. Over all recorded frames of three rounds the
# banner scored 0.63-0.92 on 21 frames in a row and everything else at most 0.29. The measure
# used before (TM_CCORR_NORMED, 0.9) gave 0.906 on a sand-coloured background without a banner.
RESULT_MIN = 0.5
# The look after the round searches whole frames (hundreds of thousands of places, not the
# banner's own): without a banner those scored up to 0.38 over 152 recorded frames, and a
# 'success' from there lets the bot farm again, so it needs far more than the patch does.
AFTER_RESULT_MIN = 0.72
SUCCESS, FAIL = 'success', 'fail'
BANNER_AT = (164, 191)      # the success sprite's top-left in the play area (Maple 2026-12-10)
BANNER_PAD = 8              # px kept around it: the play area was found to +-3 px of that
BANNER_RING_FRAMES = 150    # ~5 s of frames, 27 MB: the banner ends ~1.3 s before the loop does
BANNER_RUN = 4              # frames in a row (~150 ms of its 600 ms) before it counts
POLL_S = 0.002
RECENT_FRAMES = 8           # ~130 ms at 60 fps: what motion is measured against reaches 50-100 ms back
CLOCK_SLACK_S = 1.0         # a capture time further than this from now is not on the solver's clock
RESULT_SPRITES = {SUCCESS: 'assets/game/ui.figure.success.png', FAIL: 'assets/game/ui.figure.fail.png'}
# OpenCV's own threads while a round runs (restored after). On the host one thread was faster
# than sixteen (30.5 vs 33 ms an update) on these small arrays, and on a 4-core guest its pool
# competes with the cursor thread and the game.
CV_THREADS = 1
# 40 play-area frames of a recorded round (Maple 2026-12-02) from its lock-on, for ``benchmark``
BENCH_CLIP = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection', 'figure',
                          'bench_clip.npz')


class FigureSolver:
    """One figure round: track the shape and steer the cursor; ``run`` blocks until done."""

    def __init__(self, log_dir=LOG_DIR, move=mouse_move_to, detected_at=None):
        self._log_dir = log_dir
        self._move = move
        self._detected_at = detected_at      # perf_counter time the game window was detected
        self._ticks = []                     # the cursor thread's real periods, s
        self._cursor_cpu_s = None
        self._timed = {True: [], False: []}  # new field? -> (wall, process, thread, age at publish) ms
        self._stages = {}                    # tracker stage -> [(wall, thread) ms] of new fields
        self._seen = []                      # capture time of every frame the solver took
        self._lock = threading.Lock()
        self._state = None          # what the cursor thread follows (see _publish)
        self._stop = threading.Event()
        self._rect, self._last_frame, self._gone, self._window_gone = None, None, 0, False
        self._game_since, self._fields, self._lock_mask = None, -1, None
        self._banner = None                  # BannerRing, from the lock on
        self._recent = RecentFrames()        # what the capture delivered lately, solved or not
        self.lines = []
        self.summary = {'lock': None, 'lock_at': None, 'frames': 0, 'fields': 0, 'solve_ms': [],
                        'result': None}

    def run(self):
        """Solve until the round ends; returns the summary."""
        with _live['lock']:
            _live['rounds'] += 1
        try:
            return self._run()
        finally:
            with _live['lock']:
                _live['rounds'] -= 1

    def _run(self):
        priority_before = thread_priority.current()
        thread_priority.set_current(thread_priority.ABOVE_NORMAL)
        self.summary['free_mb_start'] = sysinfo.free_memory_mb()
        cursor = threading.Thread(target=self._cursor_loop, daemon=True)
        cursor.start()
        try:
            with few_cv_threads():
                self._solve_loop()
        except Exception as e:  # never leave the cursor thread running on an error
            print(f'[FigureSolver] stopped on error: {e}')
            self.summary['error'] = str(e)
        finally:
            self._stop.set()
            cursor.join(timeout=2)
            self._recent.clear()
            if priority_before is not None:      # matters when run() was called on a thread that lives on
                thread_priority.set_current(priority_before)
            self.summary['free_mb_end'] = sysinfo.free_memory_mb()
            try:
                self.summary['result'] = self._result()
            except Exception as e:  # the round's logs matter more than its result
                print(f'[FigureSolver] result not read: {e}')
            self._write_logs()
        return self.summary

    # --- solver ---------------------------------------------------------------

    def _solve_loop(self):
        started = time.perf_counter()
        if self._detected_at is not None:
            self.summary['detect_to_start_s'] = round(started - self._detected_at, 3)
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
            if self._banner is not None:
                self._banner.keep(play)
            self._seen.append(t)
            clocks = Clocks()
            age_start_ms = (time.perf_counter() - t) * 1000
            tracker.update(play, t, self._earlier(t, play.shape))
            took = clocks.ms()
            new_field = self._publish(tracker, t, origin, play.shape)
            self._log_frame(t, tracker, origin, took, age_start_ms, new_field)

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

    def _earlier(self, t, shape):
        """[(play area, capture time), ...] of the frames captured shortly before T, oldest first."""
        views = [(self._play_area(frame, self._rect)[0], at) for frame, at in self._recent.before(t)]
        return [(play, at) for play, at in views if play is not None and play.shape == shape]

    def _lock_on(self, lock_finder, play, t, started):
        """The tracker once the still white shape is found, else None."""
        lock = lock_finder.update(play, t)
        if lock is None:
            return None
        tracker = make_tracker(lock, lock_finder.mask, t)
        self._lock_mask = lock_finder.mask
        self.summary.update({
            'lock': [round(lock[0], 1), round(lock[1], 1)],
            'lock_at': round(time.perf_counter() - started, 3),
            'detect_to_lock_s': (None if self._detected_at is None
                                 else round(time.perf_counter() - self._detected_at, 3)),
            'lock_area': int(lock_finder.mask.sum()),
            'lock_bridged': lock_finder.bridged,   # the second way: the target was under the countdown
            'tracker': tracker.kind,
            'shape': tracker.describe(),
        })
        print(f'[FigureSolver] locked on at play-area {tuple(round(v) for v in lock)}, '
              f'{self.summary["lock_area"]} px ({tracker.kind} tracker)')
        self._banner = _new_banner_ring()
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

    def _log_frame(self, t, tracker, origin, took, age_start_ms, new_field):
        """One solver.jsonl row. TOOK: the update's (wall, process CPU, thread CPU) ms."""
        wall_ms, process_ms, thread_ms = took
        age_ms = (time.perf_counter() - t) * 1000
        stages = getattr(tracker, 'timings', None) or {}
        self.summary['frames'] += 1
        self._timed[bool(new_field)].append((wall_ms, process_ms, thread_ms, age_ms))
        if new_field:
            self.summary['fields'] += 1
            self.summary['solve_ms'].append(round(wall_ms, 2))
            for name, pair in stages.items():
                self._stages.setdefault(name, []).append(pair)
        with self._lock:
            commanded = self._state and self._state.get('commanded')
        row = tracker.snapshot()
        row.update({'t': t, 'new': new_field, 'play_origin': list(origin), 'solve_ms': round(wall_ms, 2),
                    'process_ms': round(process_ms, 2), 'thread_ms': round(thread_ms, 2),
                    'stages_ms': {name: [round(v, 2) for v in pair] for name, pair in stages.items()},
                    'age_start_ms': round(age_start_ms, 1), 'age_ms': round(age_ms, 1),
                    'commanded': commanded, 'cursor': cursor_pos()})
        self.lines.append(row)
        self.summary.update(tracker.counters())

    # --- cursor ---------------------------------------------------------------

    def _cursor_loop(self):
        thread_priority.set_current(thread_priority.HIGHEST)    # tiny work, and it must not wait
        try:
            self._steer()
        finally:
            self._cursor_cpu_s = time.thread_time()

    def _steer(self):
        period = 1.0 / CURSOR_HZ
        pos, last_tick = None, time.perf_counter()
        while not self._stop.is_set():
            now = time.perf_counter()
            self._ticks.append(now - last_tick)
            self._recent.look()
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

    def _result(self):
        """SUCCESS / FAIL / None: the banner kept from the round first, then a look at the screen."""
        if self._banner is not None and self._banner.seen():
            self.summary['result_from'] = 'banner'
            return SUCCESS
        result = self._watch_result()
        if result is not None:
            self.summary['result_from'] = 'after'
        return result

    def _watch_result(self):
        """SUCCESS / FAIL from the game's own result sprites shown after the round, else None."""
        deadline = time.perf_counter() + RESULT_WATCH_S
        sprites = {k: _result_sprite(k) for k in RESULT_SPRITES}
        last = None
        while time.perf_counter() < deadline:
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(0.05)
                continue
            last = frame
            for name, sprite in sprites.items():
                if sprite is not None and _sprite_score(frame, sprite) >= AFTER_RESULT_MIN:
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
            summary.update(self._timing_summary())
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(summary, f, indent=1)
            new = summary['timing']['new']
            print(f'[FigureSolver] round over: result={summary["result"]}, {summary["fields"]} fields, '
                  f'update p50 {new["wall_ms"][0]} ms wall (mean {new["wall_mean_ms"]}: '
                  f'own work {new["thread_mean_ms"]}, off the CPU {new["off_cpu_mean_ms"]}; '
                  f'other threads used {new["others_cpu_mean_ms"]}), '
                  f'frame age p50 {new["age_ms"][0]} ms, cursor tick p95 {summary["cursor_tick_ms"][1]} ms')
        except OSError as e:
            print(f'[FigureSolver] logs not written: {e}')


    def _timing_summary(self):
        """Where the round's time went (see the module text): percentiles as [p50, p95]; all in ms."""
        timing = {}
        for new_field, label in ((True, 'new'), (False, 'repeat')):
            rows = np.array(self._timed[new_field], np.float64).reshape(-1, 4)
            timing[label] = {'n': len(rows), 'wall_ms': _p50_p95(rows[:, 0]),
                             'wall_mean_ms': _mean(rows[:, 0]), 'process_mean_ms': _mean(rows[:, 1]),
                             'thread_mean_ms': _mean(rows[:, 2]), 'age_ms': _p50_p95(rows[:, 3]),
                             'off_cpu_mean_ms': _mean(np.maximum(0.0, rows[:, 0] - rows[:, 2])),
                             'others_cpu_mean_ms': _mean(np.maximum(0.0, rows[:, 1] - rows[:, 2]))}
        stages = {}
        for name, pairs in self._stages.items():
            both = np.array(pairs, np.float64).reshape(-1, 2)
            stages[name] = {'wall_ms': _p50_p95(both[:, 0]), 'wall_mean_ms': _mean(both[:, 0]),
                            'thread_mean_ms': _mean(both[:, 1])}
        ticks = np.array(self._ticks[1:], np.float64) * 1000      # the first is the wait for a state
        span = self._seen[-1] - self._seen[0] if len(self._seen) > 1 else 0.0
        return {
            'timing': timing, 'stages_ms': stages,
            'cursor_tick_ms': _p50_p95(ticks) + [round(float(ticks.max()), 2) if len(ticks) else None],
            'cursor_cpu_s': None if self._cursor_cpu_s is None else round(self._cursor_cpu_s, 3),
            'images_per_s': round((len(self._seen) - 1) / span, 1) if span > 0 else None,
            'cv_threads': CV_THREADS,
        }


_cv_guard = {'lock': threading.Lock(), 'users': 0, 'before': None}
_live = {'lock': threading.Lock(), 'rounds': 0}      # solvers running now (see round_running)


def round_running():
    """True while a FigureSolver is at work: nothing optional should take the CPU then."""
    return _live['rounds'] > 0


@contextlib.contextmanager
def few_cv_threads():
    """OpenCV on CV_THREADS thread(s) inside the block, as it was after the last such block ends.

    The setting is the whole process's, and a round and the benchmark may
    overlap: the count before the first block is what the last one puts back.
    """
    with _cv_guard['lock']:
        if _cv_guard['users'] == 0:
            _cv_guard['before'] = cv2.getNumThreads()
            cv2.setNumThreads(CV_THREADS)
        _cv_guard['users'] += 1
    try:
        yield
    finally:
        with _cv_guard['lock']:
            _cv_guard['users'] -= 1
            if _cv_guard['users'] == 0:
                cv2.setNumThreads(_cv_guard['before'])


class Clocks:
    """Wall, process-CPU and thread-CPU time since it was made."""

    def __init__(self):
        self._wall, self._process, self._thread = time.perf_counter(), time.process_time(), time.thread_time()

    def ms(self):
        """(wall, process CPU, thread CPU) in ms."""
        return ((time.perf_counter() - self._wall) * 1000, (time.process_time() - self._process) * 1000,
                (time.thread_time() - self._thread) * 1000)


def _p50_p95(values):
    if len(values) == 0:
        return [None, None]
    return [round(float(np.percentile(values, 50)), 2), round(float(np.percentile(values, 95)), 2)]


def _mean(values):
    return round(float(np.mean(values)), 2) if len(values) else None


def benchmark(clip_path=BENCH_CLIP, state='', kind=None):
    """Time the tracker on a bundled recorded clip; prints one line and returns the numbers.

    A machine's baseline: on the host PC an update of a new field takes
    about 30 ms. Meant for a low-priority thread; STATE (what the bot was
    doing) goes into the line. KIND: the tracker to time, else the configured one. None without a clip, and when a live round
    begins meanwhile: that one comes first.
    """
    if not os.path.exists(clip_path):
        print(f'[FigureSolver] benchmark: no clip at {clip_path}')
        return None
    clip = np.load(clip_path)
    frames, times = clip['frames'], clip['times']
    with few_cv_threads():
        kind = kind or chosen_kind()
        tracker = make_tracker(tuple(float(v) for v in clip['lock']), clip['mask'].astype(bool),
                               float(clip['t0']), kind)
        took, fields = [], tracker.fields
        for frame, t in zip(frames, times, strict=True):
            if round_running():
                print('[FigureSolver] benchmark: given up, a live round began')
                return None
            clocks = Clocks()
            tracker.update(frame, float(t))
            if tracker.fields != fields:
                took.append(clocks.ms())
            fields = tracker.fields
    rows = np.array(took, np.float64).reshape(-1, 3)
    result = {'tracker': kind, 'fields': len(rows), 'wall_ms': _p50_p95(rows[:, 0]), 'wall_mean_ms': _mean(rows[:, 0]),
              'process_mean_ms': _mean(rows[:, 1]), 'thread_mean_ms': _mean(rows[:, 2]),
              'free_mb': sysinfo.free_memory_mb(), 'cpus': os.cpu_count(), 'state': state}
    role = 'plays the rounds' if kind == chosen_kind() else 'not in use'
    print(f"[FigureSolver] benchmark: {kind} tracker ({role}), {result['fields']} fields, update p50 {result['wall_ms'][0]} ms wall "
          f"(p95 {result['wall_ms'][1]}, mean {result['wall_mean_ms']}, "
          f"own work {result['thread_mean_ms']}); "
          f"{result['cpus']} CPUs, {result['free_mb']} MB free, bot {state or 'state unknown'}")
    return result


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
    dx, dy = aim_shift(state, carried_age(now - state['t']))
    x, y = state['origin'][0] + state['xy'][0], state['origin'][1] + state['xy'][1]
    left, top, right, bottom = state['bounds']
    inset = WALL_PX - EDGE_MARGIN
    x = bounce(x, dx, left + inset, right - inset)
    y = bounce(y, dy, top + inset, bottom - inset)
    return min(max(x, left), right), min(max(y, top), bottom)


def carried_age(age):
    """The seconds of travel to add for a frame AGE seconds old."""
    age = min(max(age, 0.0), MAX_AGE_S)
    if age <= FULL_AGE_S:
        return age
    return FULL_AGE_S + DAMP_TAU_S * (1.0 - math.exp(-(age - FULL_AGE_S) / DAMP_TAU_S))


def bounce(start, step, low, high):
    """START moved by STEP, turned back at the walls LOW and HIGH as the shape is.

    A point that is already beyond a wall (the edge of a shape that touches it)
    is only moved: the wall is the centre's, not its own.
    """
    end = start + step
    if not low <= start <= high:
        return end
    if end < low:
        return min(2 * low - end, high)
    if end > high:
        return max(2 * high - end, low)
    return end


def _capture_time():
    """When the current image was captured (perf_counter clock)."""
    now = time.perf_counter()
    captured = getattr(config.capture, 'image_time', None)
    if captured is None or abs(now - captured) > CLOCK_SLACK_S:      # missing, or not on this clock
        return now
    return captured


class RecentFrames:
    """The last few frames the capture delivered, whether the solver had time for them or not.

    The cursor loop looks at every tick (~100 Hz), so it sees nearly every frame
    of a 60 fps capture. Only references are kept: the capture makes a new array
    for every frame and never writes to an old one.
    """

    def __init__(self, size=RECENT_FRAMES):
        self._lock = threading.Lock()                     # the cursor thread adds, the solver thread reads
        self._frames = collections.deque(maxlen=size)
        self._last = None

    def look(self):
        """Keep the current frame if it is new and its capture time is certain."""
        capture = config.capture
        if capture is None:
            return
        at = getattr(capture, 'image_time', None)
        frame = capture.frame
        if frame is None or frame is self._last or at is None:
            return
        if getattr(capture, 'image_time', None) != at:     # the next frame is arriving: whose time is this?
            return
        self._last = frame
        if abs(time.perf_counter() - at) > CLOCK_SLACK_S:  # not on the solver's clock: no gap could be told
            return
        with self._lock:
            if not self._frames or at > self._frames[-1][1]:
                self._frames.append((frame, at))

    def before(self, t):
        """[(frame, capture time), ...] older than T, oldest first."""
        with self._lock:
            return [(frame, at) for frame, at in self._frames if at < t]

    def clear(self):
        """Let go of the frames (about 3 MB each)."""
        with self._lock:
            self._frames.clear()
        self._last = None


class BannerRing:
    """The banner's place in the last BANNER_RING_FRAMES tracked frames, matched after the round.

    ``keep`` only copies a patch (180 KB); ``seen`` does the matching, newest
    frame first, and is called once the tracker has stopped.
    """

    def __init__(self, sprite, frames=BANNER_RING_FRAMES):
        height, width = sprite.shape[:2]
        self._parts = _sprite_parts(sprite)
        self._box = (BANNER_AT[0] - BANNER_PAD, BANNER_AT[1] - BANNER_PAD,
                     width + 2 * BANNER_PAD, height + 2 * BANNER_PAD)
        self._patches = np.empty((frames, self._box[3], self._box[2], 3), np.uint8)
        self._kept = 0

    def keep(self, play):
        """Copy the banner's place out of this play-area image (skipped if the image is too small)."""
        x, y, width, height = self._box
        patch = play[y:y + height, x:x + width]
        if patch.shape != self._patches.shape[1:]:
            return
        self._patches[self._kept % len(self._patches)] = patch
        self._kept += 1

    def newest_first(self):
        """The kept patches, the latest one first."""
        size = len(self._patches)
        for back in range(1, min(self._kept, size) + 1):
            yield self._patches[(self._kept - back) % size]

    def seen(self, run=BANNER_RUN):
        """True if the banner is on RUN kept frames in a row."""
        in_a_row = 0
        for patch in self.newest_first():
            in_a_row = in_a_row + 1 if _match_score(patch, *self._parts) >= RESULT_MIN else 0
            if in_a_row >= run:
                return True
        return False


def _new_banner_ring():
    """A BannerRing for the success sprite, or None if the sprite cannot be read."""
    sprite = _result_sprite(SUCCESS)
    if sprite is None or sprite.ndim != 3 or sprite.shape[2] != 4:
        print('[FigureSolver] no success sprite: the banner will not be looked for')
        return None
    return BannerRing(sprite)


def _result_sprite(name):
    return cv2.imread(RESULT_SPRITES[name], cv2.IMREAD_UNCHANGED)


def _sprite_score(frame, sprite):
    """Best masked TM_CCOEFF_NORMED of a BGRA SPRITE anywhere in FRAME (0 when it cannot be matched)."""
    if sprite.ndim != 3 or sprite.shape[2] != 4:
        return 0.0
    return _match_score(frame, *_sprite_parts(sprite))


def _sprite_parts(sprite):
    """(BGR image, 3-channel mask from its alpha) of a BGRA sprite, as matchTemplate takes them."""
    return np.ascontiguousarray(sprite[..., :3]), cv2.merge([sprite[..., 3]] * 3)


def _match_score(frame, bgr, mask):
    if frame.shape[0] < bgr.shape[0] or frame.shape[1] < bgr.shape[1]:
        return 0.0
    result = cv2.matchTemplate(frame, bgr, cv2.TM_CCOEFF_NORMED, mask=mask)
    result[~np.isfinite(result)] = 0
    return float(result.max())


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
