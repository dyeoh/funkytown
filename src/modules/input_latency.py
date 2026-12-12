"""Input latency test: key press -> first captured image that shows the game reacting.

Enabled with FUNKYTOWN_INPUT_BENCH=1; runs once per bot process, in town right
after login (before travel and start), while the notifier is inactive (Idle).

Esc toggles the game's MENU window: a large, unambiguous change in the middle
of the client. Each trial presses Esc, waits for the centre region to differ
from the baseline (opened), then presses Esc again and waits for it to match
again (closed). Per press it logs:

* press -> captured: the capture time (WGC, QPC clock) of the first image that
  shows the change, minus the moment the key went down. This is input path +
  game reaction + render + composition; capture itself adds ~3 ms (measured).
* press -> seen: when this process had that image.

Compare with the walker's learned reaction (press -> first minimap pixel of
movement, ~290 ms on Maple2): the difference is movement start + minimap.
"""

import os
import random
import time

import numpy as np

from src.common import config
from src.common.vkeys import key_down, key_up

BENCH_ENV = 'FUNKYTOWN_INPUT_BENCH'
KEY = 'esc'
TRIALS = 8
KEY_HOLD_S = 0.05
REGION = (480, 260, 400, 250)  # client x, y, w, h (reference 1366x768): inside the MENU window
CHANGED = 25.0  # mean absolute grey difference that means the MENU opened
SETTLED = 8.0   # ...and below which it is closed again
TIMEOUT_S = 2.0
POLL_S = 0.002
GAP_S = (0.6, 1.2)

_ran = False


def _region(frame):
    sx = config.capture.window.get('scale_x', 1.0)
    sy = config.capture.window.get('scale_y', 1.0)
    x, y, w, h = (int(REGION[0] * sx), int(REGION[1] * sy), int(REGION[2] * sx), int(REGION[3] * sy))
    return frame[y:y + h, x:x + w].mean(axis=2)


def _wait_change(baseline, opened, pressed_at):
    """(captured_at, seen_at) of the first new image whose region crossed the threshold, or None."""
    last = config.capture.frame
    deadline = time.perf_counter() + TIMEOUT_S
    while time.perf_counter() < deadline:
        frame = config.capture.frame
        if frame is None or frame is last:
            time.sleep(POLL_S)
            continue
        last = frame
        captured_at = config.capture.image_time
        diff = float(np.abs(_region(frame) - baseline).mean())
        crossed = diff > CHANGED if opened else diff < SETTLED
        if crossed and captured_at is not None and captured_at >= pressed_at - 0.5:
            return captured_at, time.perf_counter()
    return None


def _press():
    pressed_at = time.perf_counter()
    key_down(KEY)
    time.sleep(KEY_HOLD_S)
    key_up(KEY)
    return pressed_at


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)


def run_once_if_requested(log=print):
    """Run the test when FUNKYTOWN_INPUT_BENCH is set (once per process). Returns True if it ran."""
    global _ran
    if _ran or not os.environ.get(BENCH_ENV, '').strip():
        return False
    _ran = True
    if config.capture is None or config.capture.frame is None:
        log('[InputLatency] no capture frame: skipped')
        return False
    baseline = _region(config.capture.frame)
    captured, seen, misses = [], [], 0
    log(f'[InputLatency] {TRIALS} trials: {KEY} toggles the MENU window')
    for _ in range(TRIALS):
        for opened in (True, False):
            pressed_at = _press()
            hit = _wait_change(baseline, opened, pressed_at)
            if hit is None:
                misses += 1
                continue
            captured.append((hit[0] - pressed_at) * 1000)
            seen.append((hit[1] - pressed_at) * 1000)
        time.sleep(random.uniform(*GAP_S))
    _close_if_open(baseline)
    log(f'[InputLatency] press->captured p50 {_pct(captured, 0.5)} / p95 {_pct(captured, 0.95)} ms, '
        f'press->seen p50 {_pct(seen, 0.5)} / p95 {_pct(seen, 0.95)} ms, '
        f'n={len(captured)} misses={misses}; samples {[round(v) for v in captured]}')
    return True


def _close_if_open(baseline):
    """Leave the screen as it was: close the MENU if a trial left it open."""
    frame = config.capture.frame
    if frame is not None and float(np.abs(_region(frame) - baseline).mean()) > SETTLED:
        _press()
        time.sleep(0.5)
