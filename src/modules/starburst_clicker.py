"""Click the Lie Detector starburst notice, one click at a time, until it goes.

Runs on the notifier thread, which owns the mouse meanwhile
(config.cursor_owner): the bot is stopped and every other mouse call is
dropped, so nothing else moves the cursor off the notice (on 2026-12-01 a
human lost it that way).

* Each click: a fresh frame, the notice found again (it moves), one
  vkeys.smooth_click at its text centre (the whole box is clickable).
* Then wait for the click's effect (the notice moved, changed or went) for at
  least MIN_CLICK_GAP_S and at most CLICK_WAIT_S: never a quick second click.
* Stops when it has been gone for GONE_FRAMES frames, after MAX_CLICKS, or
  after MAX_RUN_S (the notice's own 60 s).
* Log in logs/debug/starburst/: clicks.jsonl, a crop around each click (target
  marked) and of the frame after it, summary.json.
"""

import json
import os
import time

import cv2
import numpy as np

from src.common import config
from src.common.vkeys import release_all_keys, smooth_click
from src.detection.starburst import edge_map, find_starburst

LOG_DIR = os.path.join('logs', 'debug', 'starburst')
MAX_CLICKS = 10
MAX_RUN_S = 60.0
MIN_CLICK_GAP_S = 0.8     # never two clicks closer than this
CLICK_WAIT_S = 2.0        # after a click with no visible effect, click again
GONE_FRAMES = 6           # new frames without the notice: it has gone
MOVED_PX = 40             # the text centre moved this far: the click took effect
TEXT_CHANGED = 0.08       # share of the text box's edge pixels that changed (e.g. "Click 4" -> "3")
POLL_S = 0.01
RELEASE_AGAIN_S = 0.05    # then release every key once more before the first click
CROP = 150                # half size of the logged crops


class StarburstClicker:
    """One notice: click it until it goes; ``run`` blocks and returns the summary."""

    def __init__(self, log_dir=LOG_DIR, click=None, clock=time.perf_counter):
        self._log_dir = log_dir
        self._click = click or (lambda xy: smooth_click(xy, speed='fast'))
        self._clock = clock
        self.lines = []
        self.summary = {'clicks': 0, 'gone_after_s': None, 'stopped': None}

    def run(self):
        """Click until the notice is gone, MAX_CLICKS or MAX_RUN_S; returns the summary."""
        os.makedirs(self._log_dir, exist_ok=True)
        time.sleep(RELEASE_AGAIN_S)
        release_all_keys()   # again: the bot thread may have pressed one mid-action after the first release
        started = self._clock()
        last_frame, misses, pending = None, 0, None
        try:
            while self._clock() - started < MAX_RUN_S:
                frame = self._next_frame(last_frame)
                if frame is None:   # no new image (capture stalled): never click an old one
                    continue
                last_frame = frame
                found = find_starburst(frame)
                if found is None:
                    time.sleep(POLL_S)
                    misses += 1
                    if misses >= GONE_FRAMES:
                        self.summary['gone_after_s'] = round(self._clock() - started, 2)
                        self.summary['stopped'] = 'gone'
                        return self.summary
                    continue
                misses = 0
                if pending is not None and not self._may_click_again(pending, found, frame):
                    time.sleep(POLL_S)   # waiting on the click's effect: no busy loop
                    continue
                if self.summary['clicks'] >= MAX_CLICKS:
                    self.summary['stopped'] = 'max_clicks'
                    return self.summary
                pending = self._click_once(found, frame, started)
            self.summary['stopped'] = self.summary['stopped'] or 'timeout'
            return self.summary
        finally:
            self._write_logs()

    def _may_click_again(self, pending, found, frame):
        """After a click: wait for its effect (MIN_CLICK_GAP_S..CLICK_WAIT_S); log the effect once seen."""
        waited = self._clock() - pending['at']
        if waited < MIN_CLICK_GAP_S:
            return False
        effect = _effect(pending['found'], pending['frame'], found, frame)
        if pending['line'].get('effect') is None and effect:
            pending['line']['effect'] = effect
            pending['line']['effect_after_s'] = round(waited, 2)
            _save_crop(self._log_dir, f"click{pending['line']['n']:02d}_after", frame, found.centre)
        return bool(effect) or waited >= CLICK_WAIT_S

    def _click_once(self, found, frame, started):
        client = _client_origin()
        target = (client[0] + found.centre[0], client[1] + found.centre[1])
        self.summary['clicks'] += 1
        n = self.summary['clicks']
        at = self._clock()
        self._click(target)
        line = {'n': n, 't': round(at - started, 3), 'score': round(found.score, 3),
                'box': list(found.box), 'target': list(target), 'effect': None}
        self.lines.append(line)
        _save_crop(self._log_dir, f'click{n:02d}', frame, found.centre)
        print(f'[Starburst] click {n} at {target} (score {found.score:.2f})')
        return {'at': at, 'found': found, 'frame': frame, 'line': line}

    def _next_frame(self, last):
        """The next capture image (a new object than LAST), or None if none came within a second."""
        deadline = self._clock() + 1.0
        while self._clock() < deadline:
            frame = config.capture.frame if config.capture is not None else None
            if frame is not None and frame is not last:
                return frame
            time.sleep(POLL_S)
        return None

    def _write_logs(self):
        try:
            with open(os.path.join(self._log_dir, 'clicks.jsonl'), 'w', encoding='utf-8') as f:
                for line in self.lines:
                    f.write(json.dumps(line) + '\n')
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(self.summary, f, indent=1)
        except OSError as e:
            print(f'[Starburst] logs not written: {e}')


def _effect(before, before_frame, after, after_frame):
    """'moved' / 'changed' if the notice reacted between two sightings, else None."""
    dx = after.centre[0] - before.centre[0]
    dy = after.centre[1] - before.centre[1]
    if (dx * dx + dy * dy) ** 0.5 >= MOVED_PX:
        return 'moved'
    if _text_change(before, before_frame, after, after_frame) >= TEXT_CHANGED:
        return 'changed'
    return None


def _text_change(before, before_frame, after, after_frame):
    """Share of edge pixels that differ between the two sightings' text boxes (each at its own place)."""
    a = _box_edges(before_frame, before.box)
    b = _box_edges(after_frame, after.box)
    if a.shape != b.shape or not a.any():
        return 0.0
    return float(np.logical_xor(a, b).sum()) / float(a.sum())


def _box_edges(frame, box):
    x, y, w, h = box
    x, y = max(0, x), max(0, y)
    return edge_map(frame[y:y + h, x:x + w]) > 60


def _save_crop(log_dir, name, frame, centre):
    x, y = int(centre[0]), int(centre[1])
    crop = frame[max(0, y - CROP):y + CROP, max(0, x - CROP):x + CROP].copy()
    cx, cy = x - max(0, x - CROP), y - max(0, y - CROP)
    cv2.drawMarker(crop, (cx, cy), (0, 0, 255), cv2.MARKER_CROSS, 24, 2)
    try:
        cv2.imwrite(os.path.join(log_dir, f'{name}.png'), crop)
    except cv2.error:
        pass


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
