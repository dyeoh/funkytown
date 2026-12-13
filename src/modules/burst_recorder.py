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
* ``raw`` (the figure round): nothing is encoded while the round runs. On the
  first live round (Maple 2026-12-09) the PNG encoders ran beside the tracker,
  which took 180 ms a frame. Each image is appended as it is to one file,
  frames.bin (0.6 ms instead of 12 ms), its place noted in frames.jsonl line
  by line; ``convert_raw`` writes the usual image files afterwards and removes
  frames.bin, so a finished round folder looks as it always has. Not held in
  memory instead: the guests are short of it. An image identical to the last
  one kept is skipped and counted (identical only: a faint target moving over
  a still background changes a handful of pixels, and those frames matter most).
"""

import ctypes
import json
import os
import queue
import threading
import time

import cv2
import numpy as np

from src.common import config, thread_priority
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
RAW_FILE = 'frames.bin'              # the images of a raw burst, back to back, until converted
INDEX_FILE = 'frames.jsonl'
RAW_QUEUE_MAX = 30                   # ~1 s of images (40 MB) waiting for the disk
RAW_MAX_BYTES = 1536 * 1024 ** 2     # a round is ~0.9 GB; past this nothing more is written
REPEAT_KEEP_EVERY_S = 0.5            # of identical images one is kept this often (a still countdown)
END_MARK_WAIT_S = 10.0               # for room in the raw writer's queue to tell it to stop
END_MARK_TRY_S = 0.2
INDEX_FLUSH_EVERY = 30               # index lines between flushes: a killed bot loses at most these
CONVERT_PAUSE_S = 0.005              # between images while converting: whatever else runs comes first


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
        self.repeats = 0          # raw bursts: images skipped because they showed nothing new
        self._writer_dead = threading.Event()   # the raw writer gave up (the disk): queue nothing more

    def run(self, family, until, full_frame=False, every_s=0.0, stop=None, raw=False):
        """Record until the perf_counter time ``until``; returns the number of images saved.

        ``full_frame``: the whole screen as JPEG (FULL_JPEG_QUALITY) instead of the
        minigame window as PNG; ``every_s``: at most one image this often (0: all);
        ``stop``: a threading.Event that ends the recording early once set;
        ``raw``: no encoding now (see the module text), ``convert_raw`` later.
        """
        os.makedirs(self._root, exist_ok=True)
        if raw:
            self._queue = queue.Queue(maxsize=min(self._queue.maxsize, RAW_QUEUE_MAX))
            threads = [threading.Thread(target=self._write_raw, daemon=True)]   # one file, in order
        else:
            threads = [threading.Thread(target=self._write, daemon=True) for _ in range(self._writers)]
        for thread in threads:
            thread.start()
        lines, last_frame, rect, seq, last_saved, last_crop = [], None, None, 0, 0.0, None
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
                crop = frame[y:y + h, x:x + w]
                if self._writer_dead.is_set():
                    self.dropped += 1
                    continue
                recent = time.perf_counter() - last_saved < REPEAT_KEEP_EVERY_S
                if raw and recent and _repeats(crop, last_crop):
                    self.repeats += 1
                    continue
                crop = crop.copy()
                last_saved, last_crop = time.perf_counter(), crop
                line = {'file': name, 'seq': seq, 'captured_at': captured_at,
                        'queued_at': time.perf_counter(), 'window': list(region),
                        'whole_screen': whole,
                        'client': _client_origin(), 'cursor': cursor_pos(),
                        'torn': _torn_counts()}
                try:
                    self._queue.put_nowait((line, crop) if raw else (name, crop))
                except queue.Full:
                    self.dropped += 1
                    continue
                self.saved += 1
                lines.append(line)
        finally:
            for _ in threads:
                self._end_mark(raw)
            for thread in threads:
                thread.join(timeout=10)
            if not raw:                       # a raw burst's index is written as it goes
                with open(os.path.join(self._root, INDEX_FILE), 'w', encoding='utf-8') as f:
                    for line in lines:
                        f.write(json.dumps(line) + '\n')
        return self.saved

    def _end_mark(self, raw):
        """Tell one writer to stop. The raw writer may have died (the disk): then nobody empties its queue."""
        if not raw:
            self._queue.put(None)
            return
        deadline = time.perf_counter() + END_MARK_WAIT_S
        while not self._writer_dead.is_set() and time.perf_counter() < deadline:
            try:
                self._queue.put(None, timeout=END_MARK_TRY_S)
                return
            except queue.Full:
                continue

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

    def _write_raw(self):
        """Append each image to frames.bin and its line (with its place) to frames.jsonl.

        The index is written here, in file order and as it goes, so that
        what a killed bot leaves behind can still be converted.
        """
        thread_priority.set_current(thread_priority.BELOW_NORMAL)
        written = 0
        try:
            with open(os.path.join(self._root, RAW_FILE), 'ab') as images, \
                    open(os.path.join(self._root, INDEX_FILE), 'a', encoding='utf-8') as index:
                offset = images.tell()
                while True:
                    item = self._queue.get()
                    if item is None:
                        return
                    line, crop = item
                    if offset + crop.nbytes > RAW_MAX_BYTES:
                        self.dropped += 1
                        continue
                    crop.tofile(images)
                    line['offset'], line['shape'] = offset, list(crop.shape)
                    offset += crop.nbytes
                    index.write(json.dumps(line) + '\n')
                    written += 1
                    if written % INDEX_FLUSH_EVERY == 0:
                        images.flush()
                        index.flush()
        except OSError as e:
            print(f'[Burst] raw recording stopped: {e}')
        finally:
            self._writer_dead.set()      # run() then queues nothing more and does not wait for us


def _repeats(crop, last):
    """True when CROP is, pixel for pixel, LAST (the image kept before it)."""
    return last is not None and crop.shape == last.shape and np.array_equal(crop, last)


def convert_raw(folder, pause_s=CONVERT_PAUSE_S, keep_going=None):
    """Write the images of a raw burst in FOLDER as the usual files, then remove frames.bin.

    Returns how many were written (0 when there is no frames.bin). Runs
    after the round, at whatever priority its thread has; ``keep_going``
    (a callable) can stop it early. frames.bin stays for the next time
    then, and also when an image could not be written (a full disk).
    """
    raw_path, index_path = os.path.join(folder, RAW_FILE), os.path.join(folder, INDEX_FILE)
    if not os.path.exists(raw_path):
        return 0
    lines = _index_lines(index_path)
    size, done, failed = os.path.getsize(raw_path), 0, 0
    with open(raw_path, 'rb') as images:
        for line in lines:
            if keep_going is not None and not keep_going():
                return done
            outcome = _convert_one(images, size, line, folder)
            done += outcome == WRITTEN
            failed += outcome == FAILED
            if pause_s:
                time.sleep(pause_s)
    if failed:
        print(f'[Burst] {failed} image(s) not written in {folder}: {RAW_FILE} kept')
        return done
    os.remove(raw_path)
    return done


def _index_lines(index_path):
    """The readable lines of a frames.jsonl that have a place in frames.bin."""
    lines = []
    if not os.path.exists(index_path):
        return lines
    with open(index_path, encoding='utf-8') as f:
        for text in f:
            try:
                line = json.loads(text)
            except ValueError:
                continue                      # a last line cut short by a killed bot
            if 'offset' in line and 'shape' in line:
                lines.append(line)
    return lines


WRITTEN, SKIPPED, FAILED = 'written', 'skipped', 'failed'


def _convert_one(images, size, line, folder):
    """One image out of frames.bin into its file: WRITTEN, SKIPPED (there already, or cut short), FAILED."""
    target = os.path.join(folder, line['file'])
    count = int(np.prod(line['shape']))
    if os.path.exists(target) or line['offset'] + count > size:
        return SKIPPED
    images.seek(line['offset'])
    crop = np.frombuffer(images.read(count), np.uint8).reshape(line['shape'])
    if line['file'].endswith('.jpg'):
        params = [cv2.IMWRITE_JPEG_QUALITY, FULL_JPEG_QUALITY]
    else:
        params = [cv2.IMWRITE_PNG_COMPRESSION, PNG_COMPRESSION]
    try:
        return WRITTEN if cv2.imwrite(target, crop, params) else FAILED
    except cv2.error:
        return FAILED


def convert_leftovers(root, pause_s=CONVERT_PAUSE_S):
    """Convert every raw burst left under ROOT by a bot that was closed first; the number of folders."""
    if not os.path.isdir(root):
        return 0
    converted = 0
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if not os.path.exists(os.path.join(folder, RAW_FILE)):
            continue
        try:
            written = convert_raw(folder, pause_s)
        except (OSError, ValueError) as e:
            print(f'[Burst] {name}: raw images not converted: {e}')
            continue
        print(f'[Burst] {name}: {written} raw image(s) from an earlier run converted')
        converted += 1
    return converted


def _torn_counts():
    """The capture's running counts of unwritten images ({} before the capture exists)."""
    counts = getattr(config.capture, 'torn_counts', None)
    return dict(counts()) if counts else {}


def _client_origin():
    """The client's screen position, to turn window coordinates into cursor coordinates."""
    window = getattr(config.capture, 'window', None) or {}
    return [window.get('left'), window.get('top')]
