"""Record a Lie Detector minigame window at the full capture rate, losslessly.

Used for the figure-tracking minigame (the target fades out over ~10 s): to
build a tracker offline we need every image, and its faint outline must
survive, so the game window alone is saved as PNG (fast compression, ~11 ms
and ~180 KB per 770x600 crop) instead of the whole screen as JPEG.

* The window moves between frames: its "LIE DETECTOR" title is found again
  every frame near where it was (cheap), or anywhere on the frame when lost.
* Encoding and writing run on WRITERS threads behind a bounded queue, so the
  polling loop never waits on the disk; a full queue drops the image and
  counts it.
* frames.jsonl, one line per saved image: capture sequence and time, when it
  was saved, the window rect, the cursor position, the capture's torn counts.
* Each burst goes to its own folder (debug_shots.new_minigame_session): nothing
  is overwritten; old rounds are pruned there.
"""

import ctypes
import json
import os
import queue
import threading
import time

import cv2

from src.common import config
from src.detection.lie_detector_variants import THRESHOLD, title_match

# Per minigame: the "LIE DETECTOR" title's top-left inside the window, and the window size
GEOMETRY = {
    'figure': ((8, 9), (768, 599)),       # UIWindow8.img/figureTrackingLieDetector/game/backgrnd
    'violetta': ((182, 5), (441, 318)),   # UIWindow7.img/lieDetector (back1)
}
WINDOW_W, WINDOW_H = GEOMETRY['figure'][1]
TITLE_OFFSET = GEOMETRY['figure'][0]
NO_WINDOW_EVERY_S = 0.1              # window not found (result screen, standby moved): full screen, 10 fps
TRACK_PAD = 80                       # px searched around the last title position
PNG_COMPRESSION = 1
FULL_JPEG_QUALITY = 90               # full-screen mode: ~150 KB a frame
WRITERS = 2
QUEUE_MAX = 90                       # ~3 s of images waiting to be written
POLL_S = 0.003


class _Point(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


def cursor_pos():
    """Screen cursor position (x, y), or None."""
    point = _Point()
    try:
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
            return point.x, point.y
    except (AttributeError, OSError):
        pass
    return None


def window_rect(frame, family, last=None):
    """(x, y, w, h) of the minigame window in the frame, or None (title near ``last`` first)."""
    (off_x, off_y), (win_w, win_h) = GEOMETRY.get(family, GEOMETRY['figure'])
    found = None
    if last is not None:
        x, y = last[0] + off_x, last[1] + off_y
        x0, y0 = max(0, x - TRACK_PAD), max(0, y - TRACK_PAD)
        roi = frame[y0:y + 40 + TRACK_PAD, x0:x + 140 + TRACK_PAD]
        score, loc = title_match(roi, family)
        if score >= THRESHOLD:
            found = (loc[0] + x0, loc[1] + y0)
    if found is None:
        score, loc = title_match(frame, family)
        if score < THRESHOLD:
            return None
        found = loc
    left, top = found[0] - off_x, found[1] - off_y
    left, top = max(0, left), max(0, top)
    width = min(win_w, frame.shape[1] - left)
    height = min(win_h, frame.shape[0] - top)
    return left, top, width, height


class BurstRecorder:
    """Saves every new image of the minigame window between two times, then writes frames.jsonl."""

    def __init__(self, root, writers=WRITERS, queue_max=QUEUE_MAX):
        self._root = root
        self._writers = writers
        self._queue = queue.Queue(maxsize=queue_max)
        self.saved = 0
        self.dropped = 0

    def run(self, family, until, full_frame=False, every_s=0.0, stop=None):
        """Record until the perf_counter time ``until``; returns the number of images saved.

        ``full_frame``: the whole screen as JPEG (FULL_JPEG_QUALITY) instead of the
        minigame window as PNG; ``every_s``: at most one image this often (0: all);
        ``stop``: a threading.Event that ends the recording early once set.
        """
        os.makedirs(self._root, exist_ok=True)
        threads = [threading.Thread(target=self._write, daemon=True) for _ in range(self._writers)]
        for thread in threads:
            thread.start()
        lines, last_frame, rect, seq, last_saved = [], None, None, 0, 0.0
        try:
            while time.perf_counter() < until and not (stop is not None and stop.is_set()):
                frame = config.capture.frame if config.capture is not None else None
                if frame is None or frame is last_frame:
                    time.sleep(POLL_S)
                    continue
                last_frame = frame
                seq += 1
                captured_at = getattr(config.capture, 'image_time', None)
                if every_s and time.perf_counter() - last_saved < every_s:
                    continue
                whole = full_frame
                if not full_frame:
                    rect = window_rect(frame, family, rect)
                    if rect is None:   # result screen / window moved: the whole screen, at 10 fps
                        if time.perf_counter() - last_saved < NO_WINDOW_EVERY_S:
                            continue
                        whole = True
                if whole:
                    region = (0, 0, frame.shape[1], frame.shape[0])
                else:
                    region = rect
                x, y, w, h = region
                name = f'{seq:05d}.jpg' if whole else f'{seq:05d}.png'
                last_saved = time.perf_counter()
                try:
                    self._queue.put_nowait((name, frame[y:y + h, x:x + w].copy()))
                except queue.Full:
                    self.dropped += 1
                    continue
                self.saved += 1
                camera = getattr(config.capture, 'camera', None)
                lines.append({'file': name, 'seq': seq, 'captured_at': captured_at,
                              'queued_at': time.perf_counter(), 'window': list(region),
                              'whole_screen': whole,
                              'client': _client_origin(), 'cursor': cursor_pos(),
                              'torn': dict(getattr(camera, 'torn', {}))})
        finally:
            for _ in threads:
                self._queue.put(None)
            for thread in threads:
                thread.join(timeout=10)
            with open(os.path.join(self._root, 'frames.jsonl'), 'w', encoding='utf-8') as f:
                for line in lines:
                    f.write(json.dumps(line) + '\n')
        return self.saved

    def _write(self):
        while True:
            item = self._queue.get()
            if item is None:
                return
            name, crop = item
            if name.endswith('.jpg'):
                params = [cv2.IMWRITE_JPEG_QUALITY, FULL_JPEG_QUALITY]
            else:
                params = [cv2.IMWRITE_PNG_COMPRESSION, PNG_COMPRESSION]
            cv2.imwrite(os.path.join(self._root, name), crop, params)


def _client_origin():
    """The client's screen position, to turn window coordinates into cursor coordinates."""
    window = getattr(config.capture, 'window', None) or {}
    return [window.get('left'), window.get('top')]
