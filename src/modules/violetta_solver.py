"""Answer the Violetta Lie Detector: click the button under the made-up Violetta, each turn.

Started by the Notifier when the Violetta window shows (the bot is already
stopped and the siren sounded). Runs on its own thread, which owns the mouse
meanwhile (config.cursor_owner): nothing else moves or clicks it.

* Every new capture image: the window is found by its title
  (burst_recorder.window_rect), cropped to the client's 441x318 window and fed
  to the ViolettaTracker (src/detection/violetta_tracker.py).
* When the buttons turn cyan the tracker says where she is: one smooth_click on
  that button, then wait for the buttons to turn grey (the answer registered);
  if they stay cyan, one more click after RETRY_S. Never more than
  MAX_CLICKS_PER_TURN.
* Without a start slot (the reveal was not read) it never clicks: the siren
  already called a human.
* Stops when the window has been gone for GONE_FRAMES frames, after TURNS
  answers, or after MAX_RUN_S.
* Log: turns.jsonl (one line per turn) and summary.json in the round's folder
  (logs/minigames/<time>_violetta, next to its full-rate recording).
"""

import json
import os
import threading
import time

from src.common import config
from src.common.vkeys import smooth_click
from src.detection import violetta_tracker as vt
from src.modules.burst_recorder import window_rect

LOG_DIR = os.path.join('logs', 'debug', 'violetta')
FAMILY = 'violetta'
TURNS = 4
MAX_RUN_S = 75.0              # standby 15 s + reveal 4 s + 4 turns of ~9 s, with slack
GONE_FRAMES = 15
NO_WINDOW_FACTOR = 4          # gone this many times GONE_FRAMES before any turn: leave (~2.5 s)
CONFIRM_S = 0.8               # buttons turn grey this soon after an answer registers
RETRY_S = 0.3
MAX_CLICKS_PER_TURN = 2
POLL_S = 0.005
# Select button centres in the window (UIWindow7.img/lieDetector/button:select1..4, 102 px wide)
BUTTON_CENTRES = tuple((65 + 104 * i, 280) for i in range(vt.SLOTS))


_running = threading.Lock()            # one solver at a time (the title can be detected twice)


class ViolettaSolver:
    """One Violetta round; ``run`` blocks until it is over and returns the summary."""

    def __init__(self, log_dir=LOG_DIR, click=None, tracker=None):
        self._log_dir = log_dir
        self._click = click or (lambda xy: smooth_click(xy, speed='fast'))
        self._tracker = tracker or vt.ViolettaTracker(
            vt.MseaFinder(),
            reveal=vt.RevealReader(vt.load_sprite(vt.SPECIAL_PATH), vt.load_sprite(vt.PLAIN_PATH)),
            frame_sprite=vt.load_sprite(vt.FRAME_PATH))
        self._frame_sprite = vt.load_sprite(vt.FRAME_PATH)
        self.lines = []
        self.summary = {'turns': 0, 'clicks': 0, 'start_slot': None, 'stopped': None}

    def run(self):
        """Answer turns until the window goes; returns the summary (None if one is already running)."""
        if not _running.acquire(blocking=False):
            print('[Violetta] a solver is already running')
            return None
        me = threading.get_ident()
        config.cursor_owner = me
        try:
            self._loop()
        except Exception as e:  # never leave the mouse owned on an error
            print(f'[Violetta] stopped on error: {e}')
            self.summary['stopped'] = f'error: {e}'
        finally:
            if config.cursor_owner == me:
                config.cursor_owner = None
            _running.release()
            self._write_logs()
        return self.summary

    def _loop(self):
        started = time.perf_counter()
        last, rect, gone = None, None, 0
        while time.perf_counter() - started < MAX_RUN_S:
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(POLL_S)
                continue
            last = frame
            rect = window_rect(frame, FAMILY, rect)
            if rect is None:
                gone += 1
                if gone >= GONE_FRAMES and self.summary['turns'] > 0:
                    self.summary['stopped'] = 'window gone'
                    return
                if gone >= GONE_FRAMES * NO_WINDOW_FACTOR:       # never there / closed before turn 1
                    self.summary['stopped'] = 'no window'
                    return
                continue
            gone = 0
            window = _crop(frame, rect)
            if window is None:
                continue
            t = getattr(config.capture, 'image_time', None) or time.perf_counter()
            result = self._tracker.update(window, t)
            if result is not None:
                self._answer(result, rect)
                if self.summary['turns'] >= TURNS:
                    self.summary['stopped'] = 'all turns answered'
                    return
        self.summary['stopped'] = self.summary['stopped'] or 'timeout'

    def _answer(self, result, rect):
        self.summary['turns'] += 1
        if self.summary['start_slot'] is None and self._tracker.reveal is not None:
            self.summary['start_slot'] = self._tracker.reveal.slot()
        line = {'turn': result.turn, 'slot': result.slot, 'margin': round(result.margin, 3),
                'moves': result.moves, 'clicks': 0,
                'registered': False}
        if result.slot is None:
            print(f'[Violetta] turn {result.turn}: start slot unknown - not clicking (siren is on)')
            self.lines.append(line)
            return
        rect = self._fresh_rect(rect)        # the fit took a while: where is the window now
        if rect is None:
            print(f'[Violetta] turn {result.turn}: the window is gone - not clicking')
            self.lines.append(line)
            return
        client = _client_origin()
        bx, by = BUTTON_CENTRES[result.slot]
        target = (client[0] + rect[0] + bx, client[1] + rect[1] + by)
        print(f'[Violetta] turn {result.turn}: button {result.slot + 1} (margin {result.margin:.2f})')
        for _ in range(MAX_CLICKS_PER_TURN):
            self._click(target)
            line['clicks'] += 1
            self.summary['clicks'] += 1
            if self._wait_grey(rect):
                line['registered'] = True
                break
            time.sleep(RETRY_S)
        line['target'] = list(target)
        self.lines.append(line)

    def _wait_grey(self, rect):
        """True once the buttons turn grey (the answer registered) within CONFIRM_S."""
        deadline = time.perf_counter() + CONFIRM_S
        last = None
        while time.perf_counter() < deadline:
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(POLL_S)
                continue
            last = frame
            window = _crop(frame, rect)
            if window is None or not vt.window_present(window, self._frame_sprite):
                return False                # the window closed: not a confirmation
            if not vt.buttons_active(window):
                return True
        return False

    def _fresh_rect(self, last):
        """The window rect in the latest frame (searched near LAST), or None."""
        frame = config.capture.frame if config.capture is not None else None
        if frame is None:
            return None
        return window_rect(frame, FAMILY, last)

    def _write_logs(self):
        try:
            os.makedirs(self._log_dir, exist_ok=True)
            with open(os.path.join(self._log_dir, 'turns.jsonl'), 'w', encoding='utf-8') as f:
                for line in self.lines:
                    f.write(json.dumps(line) + '\n')
            with open(os.path.join(self._log_dir, 'summary.json'), 'w', encoding='utf-8') as f:
                json.dump(self.summary, f, indent=1)
            print(f"[Violetta] round over: {self.summary['turns']} turn(s), "
                  f"{self.summary['clicks']} click(s), {self.summary['stopped']}")
        except OSError as e:
            print(f'[Violetta] logs not written: {e}')


def _crop(frame, rect):
    """The 441x318 window crop at rect (x, y, w, h), or None if it is clipped by the screen edge."""
    x, y, w, h = rect
    if w < vt.WINDOW_W or h < vt.WINDOW_H:
        return None
    return frame[y:y + vt.WINDOW_H, x:x + vt.WINDOW_W]


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
