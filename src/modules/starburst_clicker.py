"""Click the Lie Detector starburst notice, one click at a time, until it goes.

Runs on the notifier thread, which owns the mouse meanwhile
(config.cursor_owner): the bot is stopped and every other mouse call is
dropped, so nothing else moves the cursor off the notice (on 2026-12-01 a
human lost it that way).

* Each click: a fresh frame, the notice found again (it moves), one
  vkeys.smooth_click at its text centre (the whole box is clickable).
* The notice may be drawn turned (Maple2 2026-12-09, ~12 degrees): it is
  looked for at the tilt it was last seen at, then at every other tilt
  (starburst.NoticeTracker). Every log line carries the tilt ('angle').
* Then wait for the click's effect (the notice moved, changed or went) for at
  least MIN_CLICK_GAP_S and at most CLICK_WAIT_S: never a quick second click.
* A click counts once the notice has left the clicked spot (it jumps after
  each one that registers). The tracker is told, and looks for it where it
  jumped to, also at scores under the usual bar (Maple2 2026-12-13: over
  monsters and damage numbers it scored 0.40 and was taken for gone after
  one click; the character was jailed).
* Stops when it has been gone for GONE_S (and GONE_FRAMES frames), after
  MAX_CLICKS, or after MAX_RUN_S (the notice's own 60 s). With clicks still
  owed (one made, fewer than CLICKS_NEEDED counted) "gone" takes much
  longer: the countdown may still be running, and farming again would bury
  the notice under new damage numbers. ``interrupted`` ends the run at once
  when something else has opened; it is asked on every frame in which the
  notice is not seen at its full score.
* ``run`` can be called again on the same clicker when the notice turns out
  not to be gone (it was only hidden): the limits and the gap since the last
  click carry over.
* Log in the folder it is given (one per notice): notice.jsonl (every frame
  looked at: score, box, cursor, state) with a lossless crop around the text
  for each, clicks.jsonl, a marked crop of each clicked frame and of the
  frame after it, summary.json. Images are written by a background thread:
  the clicks never wait on the disk.
* Coordinates in the logs are frame px (the game client's image); 'target'
  and the cursor positions are screen px (frame px + 'client').
"""

import json
import os
import queue
import threading
import time

import cv2
import numpy as np

from src.common import config
from src.common.vkeys import release_all_keys, smooth_click
from src.detection.starburst import (
    TRACK_AVOID_PX,
    TRACK_MIN,
    NoticeTracker,
    edge_map,
    notice_crop,
    still_notice,
)
from src.modules.burst_recorder import cursor_pos

LOG_DIR = os.path.join('logs', 'debug', 'starburst')   # when no round folder is given
MAX_CLICKS = 10
MAX_RUN_S = 60.0
MIN_CLICK_GAP_S = 0.8     # never two clicks closer than this
CLICK_WAIT_S = 2.0        # after a click with no visible effect, click again
GONE_FRAMES = 6           # new frames without the notice, and ...
GONE_S = 1.0              # ... this long without it: it has gone (damage numbers hide it for less)
CLICKS_NEEDED = 5         # what the notice asks for ("Click 5 times")
LEFT_SPOT_S = 0.4         # not at the clicked spot for this long: the click counted, the notice jumped
OWED_FIRST_S = 35.0       # with clicks owed it is looked for until this long after it was first seen ...
OWED_LAST_S = 25.0        # ... and this long after it was last seen
MOVED_PX = 40             # the text centre moved this far: the click took effect
TEXT_CHANGED = 0.08       # share of the text box's edge pixels that changed (e.g. "Click 4" -> "3")
POLL_S = 0.01
RELEASE_AGAIN_S = 0.05    # then release every key once more before the first click
CROP = 150                # half size of the logged click crops
NOTICE_CROPS_MAX = 300    # crops of one notice (~14 s of frames, ~45 MB)
CROP_QUEUE_MAX = 60       # crops waiting for the disk; past it they are dropped, the clicks never wait
CLICK_CROP_RESERVE = 12   # ... of which this many places are for the click crops only
PNG_COMPRESSION = 1
WRITER_POLL_S = 0.2       # how often an idle writer checks whether it is done
WRITER_JOIN_S = 10.0
CLICK, WAITING, MISSING = 'click', 'waiting', 'missing'   # what a frame led to (notice.jsonl 'state')


class StarburstClicker:
    """One notice: click it until it goes; ``run`` blocks and returns the summary."""

    def __init__(self, log_dir=LOG_DIR, click=None, clock=time.perf_counter, tilt=0.0, seen=None,
                 interrupted=None):
        self._log_dir = log_dir
        # TILT: degrees clockwise the notice was detected at; SEEN: that sighting (it is held from there)
        self._tracker = NoticeTracker(tilt, seen)
        self._click = click or (lambda xy: smooth_click(xy, speed='fast'))
        self._clock = clock
        self._interrupted = interrupted   # (frame) -> True when something else opened: stop looking
        self._first_seen = None  # when this clicker first / last had the notice in a frame
        self._last_seen = None
        self._crops = None       # this run's image writer
        self._writers = []       # every run's (see finish_writing)
        self._started = None     # the first run: the limits count over the whole notice
        self._pending = None     # the last click, until its effect is seen (kept across runs)
        self._last_box = None    # where the text was last found
        self.lines = []          # one per click
        self.frames = []         # one per frame looked at
        self.summary = {'clicks': 0, 'registered': 0, 'gone_after_s': None, 'stopped': None, 'runs': 0,
                        'frames': 0, 'crops': 0, 'crops_dropped': 0, 'started_at': None}

    def run(self):
        """Click until the notice is gone, MAX_CLICKS or MAX_RUN_S; returns the summary."""
        os.makedirs(self._log_dir, exist_ok=True)
        if self._started is None:
            time.sleep(RELEASE_AGAIN_S)
            release_all_keys()   # again: the bot thread may have pressed one mid-action since the first
            self._started = self._clock()
            self.summary['started_at'] = self._started   # the clock of 'captured_at'; 't' counts from here
        self.summary['runs'] += 1
        # a writer of its own for each run: one stuck on the disk never meets the next run's images
        self._crops = _CropWriter(self._log_dir, NOTICE_CROPS_MAX - self.summary['crops'])
        self._writers.append(self._crops)
        try:
            self.summary['stopped'] = self._click_until_gone()
            return self.summary
        finally:
            self._crops.close()   # not waited for: what the clicks opened is watched for next
            self.summary['frames'] = len(self.frames)
            self.summary['crops'] += self._crops.saved
            self.summary['crops_dropped'] += self._crops.dropped
            self._write_logs()

    def finish_writing(self, timeout=WRITER_JOIN_S):
        """Wait until the queued images are on disk (tests and offline runs; the bot never waits)."""
        for writer in self._writers:
            writer.join(timeout)

    def _click_until_gone(self):
        """The click loop; returns why it stopped: 'gone', 'opened', 'max_clicks' or 'timeout'."""
        last_frame, misses, missing_since = None, 0, None
        while self._clock() - self._started < MAX_RUN_S:
            frame = self._next_frame(last_frame)
            if frame is None:   # no new image (capture stalled): never click an old one
                continue
            last_frame = frame
            now = self._clock()
            best, found = self._tracker.find(frame, now)
            # A low sighting may be something else that has opened where the notice was
            unsure = not (found and still_notice(best))
            if unsure and self._interrupted is not None and self._interrupted(frame):
                self._log_frame(frame, best, MISSING)
                return 'opened'
            if not found:
                misses += 1
                missing_since = now if missing_since is None else missing_since
                self._log_frame(frame, best, MISSING)
                self._count_if_left(now, missing_since, best)
                if misses >= GONE_FRAMES and self._has_gone(now, missing_since):
                    self.summary['gone_after_s'] = round(now - self._started, 2)
                    return 'gone'
                time.sleep(POLL_S)
                continue
            misses, missing_since = 0, None
            self._first_seen = now if self._first_seen is None else self._first_seen
            self._last_seen = now
            self._last_box = best.box
            if self._pending is not None and not self._may_click_again(self._pending, best, frame):
                self._log_frame(frame, best, WAITING)
                time.sleep(POLL_S)   # waiting on the click's effect: no busy loop
                continue
            if self.summary['clicks'] >= MAX_CLICKS:
                return 'max_clicks'
            self._log_frame(frame, best, CLICK)
            self._pending = self._click_once(best, frame)
        return 'timeout'

    def _has_gone(self, now, missing_since):
        """True when the notice has been missing long enough to give it up."""
        if now - missing_since < GONE_S:
            return False
        if not self.clicks_owed:
            return True
        first = self._started if self._first_seen is None else self._first_seen
        last = first if self._last_seen is None else self._last_seen
        return now - first >= OWED_FIRST_S and now - last >= OWED_LAST_S

    @property
    def clicks_owed(self):
        """True once a click was made while fewer have counted than the notice asks for."""
        return self.summary['clicks'] > 0 and self.summary['registered'] < CLICKS_NEEDED

    def _count_if_left(self, now, missing_since, best):
        """The last click counts once the notice has stayed away from its spot for LEFT_SPOT_S.

        BEST: this frame's best match. One that is still at the clicked spot,
        even too weak to be held, may be the notice that has not jumped: the
        click is not counted while it is there.
        """
        pending = self._pending
        if pending is None or pending['line'].get('effect') is not None:
            return
        if best is not None and best.score >= TRACK_MIN and _near(best.centre, pending['found'].centre):
            pending['at_spot'] = now
        away_since = max(pending['at'], missing_since, pending.get('at_spot', 0.0))
        if now - away_since < LEFT_SPOT_S:
            return
        pending['line'].update(effect='left', effect_after_s=round(now - pending['at'], 2),
                               effect_frame=len(self.frames))
        self._counted(pending['line'])
        self._tracker.jumped()

    def _counted(self, line):
        self.summary['registered'] += 1
        print(f"[Starburst] click {line['n']} counted ({line['effect']}): "
              f"{self.summary['registered']} of {CLICKS_NEEDED}")

    def _may_click_again(self, pending, found, frame):
        """After a click: wait for its effect (MIN_CLICK_GAP_S..CLICK_WAIT_S); log the effect once seen."""
        waited = self._clock() - pending['at']
        if waited < MIN_CLICK_GAP_S:
            return False
        effect = _effect(pending['found'], pending['frame'], found, frame)
        line = pending['line']
        if line.get('effect') is None and effect:
            crop, origin = _marked_crop(frame, found.centre)
            self._crops.put(f"click{line['n']:02d}_after.png", crop, always=True)
            line.update(effect=effect, effect_after_s=round(waited, 2), effect_frame=len(self.frames),
                        effect_box=list(found.box), effect_crop_at=list(origin))
            self._counted(line)
        return bool(effect) or waited >= CLICK_WAIT_S

    def _click_once(self, found, frame):
        client = _client_origin()
        target = (client[0] + found.centre[0], client[1] + found.centre[1])
        self.summary['clicks'] += 1
        n = self.summary['clicks']
        cursor_before = cursor_pos()
        at = self._clock()
        self._click(target)
        took = self._clock() - at
        crop, origin = _marked_crop(frame, found.centre)
        self._crops.put(f'click{n:02d}.png', crop, always=True)
        line = {'n': n, 't': round(at - self._started, 3), 'score': round(found.score, 3),
                'angle': found.angle, 'box': list(found.box), 'target': list(target), 'effect': None,
                'frame': len(self.frames) - 1, 'cursor_before': cursor_before,
                'cursor_after': cursor_pos(), 'click_took_s': round(took, 3), 'crop_at': list(origin)}
        self.lines.append(line)
        self._tracker.clicked(found.centre)
        print(f'[Starburst] click {n} at {target} (score {found.score:.2f})')
        return {'at': at, 'found': found, 'frame': frame, 'line': line}

    def _log_frame(self, frame, best, state):
        """One notice.jsonl line for a frame looked at, and a lossless crop around the text.

        The crop is where the text is, or where it was last found while it is
        missing (so what hides it is in the picture).
        """
        line = {'i': len(self.frames), 't': round(self._clock() - self._started, 3),
                'captured_at': getattr(config.capture, 'image_time', None),
                'score': None if best is None else round(best.score, 3),
                'box': None if best is None else list(best.box),
                'angle': None if best is None else best.angle,
                'state': state, 'cursor': cursor_pos(), 'client': list(_client_origin()),
                'crop': None, 'crop_at': None}
        self.frames.append(line)
        box = None if best is None else best.box
        if state == MISSING and self._last_box is not None:
            box = self._last_box
        if box is None:
            return
        crop, origin = notice_crop(frame, box)
        name = f"notice_{line['i']:04d}.png"
        if self._crops.put(name, crop):
            line['crop'], line['crop_at'] = name, list(origin)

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
            _write_jsonl(os.path.join(self._log_dir, 'clicks.jsonl'), self.lines)
            _write_jsonl(os.path.join(self._log_dir, 'notice.jsonl'), self.frames)
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(self.summary, f, indent=1)
        except OSError as e:
            print(f'[Starburst] logs not written: {e}')


class _CropWriter:
    """Lossless images written off the clicking thread; a full queue drops the image and counts it.

    ``budget``: how many frame crops it may take (the click crops always go in).
    """

    def __init__(self, folder, budget):
        self._folder = folder
        self._budget = budget
        self._queue = queue.Queue(maxsize=CROP_QUEUE_MAX)
        self._closed = threading.Event()
        self.saved = 0
        self.dropped = 0
        self._thread = threading.Thread(target=self._write, daemon=True)
        self._thread.start()

    def put(self, name, image, always=False):
        """Queue IMAGE to be written as NAME; False past the budget or when the disk is behind."""
        if not always and self.saved >= self._budget:
            return False
        if not always and self._queue.qsize() >= CROP_QUEUE_MAX - CLICK_CROP_RESERVE:
            self.dropped += 1   # the disk is behind: what room is left is for the click crops
            return False
        try:
            self._queue.put_nowait((name, image))
        except queue.Full:
            self.dropped += 1
            return False
        if not always:
            self.saved += 1
        return True

    def close(self):
        """No more images: the writer ends once the queue is written. Never waits."""
        self._closed.set()

    def join(self, timeout):
        self._thread.join(timeout)

    def _write(self):
        while True:
            try:
                name, image = self._queue.get(timeout=WRITER_POLL_S)
            except queue.Empty:
                if self._closed.is_set():
                    return
                continue
            path = os.path.join(self._folder, name)
            try:
                cv2.imwrite(path, image, [cv2.IMWRITE_PNG_COMPRESSION, PNG_COMPRESSION])
            except cv2.error:
                pass


def _write_jsonl(path, lines):
    with open(path, 'w', encoding='utf-8') as f:
        for line in lines:
            f.write(json.dumps(line) + '\n')


def _near(a, b):
    """True when two points (frame px) are closer than the tracker's clicked-spot radius."""
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 < TRACK_AVOID_PX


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


def _marked_crop(frame, centre):
    """(FRAME around CENTRE with a cross on it, the crop's top-left in frame px)."""
    x, y = int(centre[0]), int(centre[1])
    x0, y0 = max(0, x - CROP), max(0, y - CROP)
    crop = frame[y0:y + CROP, x0:x + CROP].copy()
    cv2.drawMarker(crop, (x - x0, y - y0), (0, 0, 255), cv2.MARKER_CROSS, 24, 2)
    return crop, (x0, y0)


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
