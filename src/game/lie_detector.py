"""
Lie Detector Controller: an adapter over maple_solver.lie_detector (ADR-0009)
==============================================================================

Answers the v255 text captcha. Called by the Notifier once the panel is
confirmed, with the bot already IDLE and every key released.

What to do next and what each frame shows is decided by maple_solver: the
attempts (``attempts.run_attempts``), which frames go into a reading
(``strips.StripReading``), what follows an answer (``attempts.OutcomeWatch``),
the panel and its strip (``panel``), the pass notice (``pass_notice``) and the
answer to type (``keys``). This module does what the library may not:

* it takes the frames from the capture, waiting for new ones;
* it sends the input: the click on the answer box, the typing, the click on
  the notice's OK button, the cursor parked off the strip;
* it sleeps where the game needs time;
* it reads the setting ``lie_detector.name_list``;
* it records each appearance to logs/captcha/<timestamp>/ for training data and
  debugging: a full screenshot every second, every strip crop (npz, with its
  attempt number), and session.json with the readings, clicks and outcome; a
  passed attempt logs ``passed_answer``, a verified label. When the solver
  fails, ``record_until_gone`` keeps recording while a human answers.

The names, return values, printed lines and recorded events are legacy's.
"""

import json
import os
import threading
import time

import cv2
import numpy as np
from maple_solver.lie_detector.attempts import (
    ANSWER_BUDGET_S,
    FIND_PANEL_S,
    GONE_FOR_S,
    MAX_ATTEMPTS,
    MAX_RELOCATIONS,
    AttemptReading,
    HumanWatch,
    Outcome,
    OutcomeWatch,
    farthest_corner,
    run_attempts,
    shown_panel,
    slice_deadline,
    strip_shows,
)
from maple_solver.lie_detector.keys import PLAIN_SYMBOLS, SHIFTED_SYMBOLS, answer_to_type, key_of
from maple_solver.lie_detector.pass_notice import (
    PASSED_OK_THRESHOLD,
    PASSED_TEXT_OFFSET,
    PASSED_TEXT_SLACK,
    PASSED_TEXT_THRESHOLD,
    PassNotice,
)
from maple_solver.lie_detector.strips import (
    MIN_READ_FRAMES,
    PANEL_CHECK_EVERY,
    PANEL_GONE_CHECKS,
    StripReading,
    next_low_checks,
)

from src.common import config
from src.common.local_settings import local_settings
from src.common.templates import LIE_DETECTOR_OK_SPRITES, LIE_DETECTOR_PASSED_TEXT
from src.common.ui_interfaces import CursorSafety
from src.common.vkeys import key_down, key_up, mouse_move_to, operational_click, operational_press
from src.detection.captcha_solver import MIN_ANSWER_LEN, READ_FRAMES, ClipReader, crop_strip
from src.detection.lie_detector import (
    MATCH_THRESHOLD,
    PANEL_FINDER,
    STRIP_THRESHOLD,
    input_point,
    strip_box,
)

__all__ = ['ANSWER_BUDGET_S', 'FAILED', 'FALSE_ALARM', 'FIND_PANEL_S', 'GONE_FOR_S', 'MATCH_THRESHOLD',
           'MAX_ATTEMPTS', 'MAX_RELOCATIONS', 'MIN_ANSWER_LEN', 'MIN_READ_FRAMES', 'PANEL_CHECK_EVERY',
           'PANEL_GONE_CHECKS', 'PASSED', 'PASSED_OK_THRESHOLD', 'PASSED_TEXT_OFFSET', 'PASSED_TEXT_SLACK',
           'PASSED_TEXT_THRESHOLD', 'PASS_NOTICE', 'PLAIN_SYMBOLS', 'READ_FRAMES', 'SHIFTED_SYMBOLS',
           'STRIP_THRESHOLD', 'CaptchaRecorder', 'ClipReader', 'LieDetectorSolver', 'crop_strip',
           'find_pass_notice', 'lie_detector_solver', 'pass_notice_at']

POLL_S = 0.05
FRAME_POLL_S = 0.005        # new-frame wait while reading: 0.05 s missed ~1/3 of the 30 fps images
SETTLE_S = 1.0              # after Enter: let the old panel close / the next one open
OUTCOME_S = 8.0             # then watch this long for the pass notice or a new panel (a wrong answer shows one at once)
CLEAR_BACKSPACES = 12
TYPE_DOWN_S = 0.04
TYPE_GAP_S = 0.06
# Type the answer with the NPC/monster names weighed in (Reading.listed) instead of the networks'
# vote; both are logged either way ('votes' event). On unless the setting says false (the owner's
# word, 2026-12-18): see maple_solver.lie_detector.keys.
SETTING_NAME_LIST = 'lie_detector.name_list'
NAME_LIST_DEFAULT = True
CLICK_SETTLE_S = 0.25
# The cursor's hand hid a letter of the strip for a whole reading (Maple
# 2026-12-09: the last click on the notice was where the strip then opened).
CURSOR_CORNERS = ('top_left', 'top_right', 'bottom_left', 'bottom_right')
CURSOR_PARK_SETTLE_S = 0.05   # cursor moved -> the next frames show the strip without it
FULL_SHOT_EVERY_S = 1.0
RECORD_TAIL_S = 4.0
HUMAN_RECORD_S = 180.0      # recording while a human answers after a failed solve
RECORD_ROOT = os.path.join('logs', 'captcha')

# solve() outcomes
PASSED = 'passed'
FAILED = 'failed'
FALSE_ALARM = 'false_alarm'   # gone before one reading and not back: not a real panel

# The "You have successfully passed the Lie Detector test" notice, with the pictures the asset
# registry serves (src/common/templates.py).
PASS_NOTICE = PassNotice(LIE_DETECTOR_PASSED_TEXT, LIE_DETECTOR_OK_SPRITES)
_OK_SPRITES = PASS_NOTICE.ok_sprites   # (BGR, 3-channel alpha mask) of each OK sprite


class _PerfClock:
    """time.perf_counter as maple_core's Clock, read through this module's ``time``."""

    def now(self):
        return time.perf_counter()


_CLOCK = _PerfClock()


class CaptchaRecorder:
    """Screenshots and strip crops of one captcha appearance, for training and debugging."""

    def __init__(self, root=RECORD_ROOT):
        self.dir = os.path.join(root, time.strftime('%Y%m%d_%H%M%S'))
        os.makedirs(self.dir, exist_ok=True)
        self._strips = []
        self._strip_attempt = []
        self._last_full = 0.0
        self._full_count = 0
        self.events = []

    def frame(self, frame, force=False):
        """Save a full screenshot at most once per FULL_SHOT_EVERY_S (or now if forced)."""
        now = time.perf_counter()
        if not force and now - self._last_full < FULL_SHOT_EVERY_S:
            return
        self._last_full = now
        self._full_count += 1
        cv2.imwrite(os.path.join(self.dir, f'full_{self._full_count:03d}.png'), frame)

    def strip(self, crop, attempt):
        self._strips.append(crop)
        self._strip_attempt.append(attempt)

    def event(self, kind, **data):
        self.events.append({'t': round(time.time(), 3), 'event': kind, **data})
        print(f"[LieDetector] {kind} {data}")

    def close(self):
        if self._strips:
            np.savez_compressed(os.path.join(self.dir, 'strips.npz'), strips=np.stack(self._strips),
                                attempt=np.array(self._strip_attempt))
        with open(os.path.join(self.dir, 'session.json'), 'w', encoding='utf-8') as f:
            json.dump(self.events, f, indent=1)
        print(f"[LieDetector] Recorded to '{self.dir}'")


class LieDetectorSolver:
    """Reads and answers the captcha panel. ``solve`` returns PASSED, FAILED or FALSE_ALARM."""

    def __init__(self, reader=None):
        self._reader = reader or ClipReader()

    @property
    def available(self):
        return self._reader.available

    def solve(self, first_frame, panel_loc):
        """Answer the panel found at ``panel_loc``: PASSED, FAILED or FALSE_ALARM.

        FALSE_ALARM: the "panel" vanished before a single reading and did not
        come back; a real captcha stays up until answered (scenery that lines
        up with the panel layout for a moment does not)."""
        recorder = CaptchaRecorder()
        recorder.frame(first_frame, force=True)
        recorder.event('detected', panel=list(panel_loc), model=self.available)
        outcome = FAILED
        try:
            outcome = self._attempts(panel_loc, recorder)
        finally:
            # A failed solve returns at once: the Notifier's siren is what a person needs now, and
            # record_until_gone records the screen from here. The tail cost them RECORD_TAIL_S of the
            # countdown (the solve can use 55 of its 60 s, so they had about a second left).
            if outcome != FAILED:
                self._record_tail(recorder)
            recorder.event('outcome', result=outcome)
            recorder.close()
        return outcome

    # ------------------------------------------------------------------

    def _attempts(self, panel_loc, recorder):
        if not self.available:
            recorder.event('no_model')
            return FAILED
        verdict = run_attempts(panel_loc, _Steps(self, recorder), clock=_CLOCK, budget_s=ANSWER_BUDGET_S)
        return verdict.value

    def _frames(self, deadline):
        """New capture frames (copies) until ``deadline``."""
        last = None
        while time.perf_counter() < deadline:
            frame = config.capture.frame
            if frame is None or frame is last:
                time.sleep(FRAME_POLL_S)
                continue
            last = frame
            yield frame.copy()

    def _read(self, panel_loc, attempt, deadline, recorder):
        """Collect READ_FRAMES strip frames (fewer if ``deadline`` comes first) and read them:
        (answer, share of the networks that read it, frames, why: 'frames' or 'time').

        None if the panel left ``panel_loc`` meanwhile, or fewer than MIN_READ_FRAMES strip frames
        came before ``deadline``.
        """
        reading = StripReading(panel_loc)
        for frame in self._frames(deadline):
            recorder.frame(frame)
            step = reading.add(frame)
            if step.dipped:
                # Recorded with the frame number, to match against the screenshots.
                recorder.event('panel_dip', attempt=attempt, frame=step.frame, score=round(float(step.score), 3))
            if step.gone:
                recorder.event('panel_moved_or_gone', attempt=attempt, frame=step.frame,
                               score=round(float(step.score), 3))
                return None
            if step.crop is not None:
                recorder.strip(step.crop, attempt)
            if step.full:
                break
        if not reading.enough:
            recorder.event('too_few_frames', attempt=attempt, frames=len(reading.crops))
            return None
        read = self._reader.read(reading.crops)
        # Each network's own text: shows later which of them a wrong (or right) answer came from;
        # and the answer with and without the names, typed or not.
        recorder.event('votes', attempt=attempt, texts=list(read.texts), vote=read.answer, listed=read.listed)
        return _answer_to_type(read), read.agreement, len(reading.crops), reading.end.value

    def _find_panel(self, deadline, recorder):
        """The panel's current top-left, or None if none shows before ``deadline``."""
        for frame in self._frames(deadline):
            match = shown_panel(PANEL_FINDER, frame)
            if match is not None:
                recorder.event('panel', at=list(match.at), score=round(match.score, 3))
                return match.at
        return None

    def _enter(self, answer, panel_loc, clear):
        """Focus the answer box under the strip, type the answer, press Enter."""
        window = config.capture.window
        x, y = input_point(panel_loc)
        operational_click((x + window['left'], y + window['top']), button='left')
        time.sleep(CLICK_SETTLE_S)
        if clear:
            operational_press('backspace', CLEAR_BACKSPACES, down_time=TYPE_DOWN_S, up_time=TYPE_DOWN_S)
        for ch in answer:
            _type_char(ch)
        operational_press('enter', 1, down_time=TYPE_DOWN_S)

    def _outcome(self, recorder):
        """(True, None) when passed, else (False, next panel's top-left or None)."""
        time.sleep(SETTLE_S)
        last_panel = time.perf_counter()
        watch = OutcomeWatch(PANEL_FINDER, PASS_NOTICE)
        for frame in self._frames(time.perf_counter() + OUTCOME_S):
            recorder.frame(frame)
            seen = watch.look(frame)
            if seen is None:
                continue
            if seen.ok_button is not None:
                self._click_ok(frame, seen.ok_button, recorder)
                return True, None
            return False, seen.next_panel
        # No pass notice and no new panel: not a pass (e.g. 4 wrong answers -> Room of Truth).
        recorder.event('gone_no_notice', waited_s=round(time.perf_counter() - last_panel, 1))
        return False, None

    def _click_ok(self, frame, point, recorder):
        recorder.frame(frame, force=True)
        window = config.capture.window
        operational_click((point[0] + window['left'], point[1] + window['top']), button='left')
        recorder.event('passed_notice_closed', at=list(point))

    def record_until_gone(self, panel_loc, on_passed=None):
        """Keep recording a panel the solver could not pass while a human answers it.

        Runs in the background (the Notifier's siren blocks); stops once no
        panel has shown for GONE_FOR_S, or after HUMAN_RECORD_S. If the pass
        notice shows, it is closed and ``on_passed`` is called (the Notifier
        resumes farming); a wrong or missed answer leaves the bot stopped."""
        thread = threading.Thread(target=self._record_human, args=(panel_loc, on_passed), daemon=True)
        thread.start()
        return thread

    def _record_human(self, panel_loc, on_passed):
        recorder = CaptchaRecorder()
        recorder.event('human_answering', panel=panel_loc and list(panel_loc))
        watch = HumanWatch(PANEL_FINDER, PASS_NOTICE, panel_loc, clock=_CLOCK)
        passed = False
        try:
            for frame in self._frames(time.perf_counter() + HUMAN_RECORD_S):
                recorder.frame(frame)
                look = watch.look(frame)
                if look.crop is not None:
                    recorder.strip(look.crop, 0)
                    continue
                if look.ok_button is not None:
                    self._click_ok(frame, look.ok_button, recorder)
                    passed = True
                if look.over:
                    break
        finally:
            recorder.event('human_done', passed=passed)
            recorder.close()
        if passed and on_passed is not None:
            on_passed()

    def _record_tail(self, recorder):
        """A few more screenshots after the attempt: notices, the next panel, the map."""
        for frame in self._frames(time.perf_counter() + RECORD_TAIL_S):
            recorder.frame(frame)
            time.sleep(POLL_S * 4)


class _Steps:
    """The steps maple_solver's attempts hand this controller (AttemptSteps): its own methods, looked up per call."""

    def __init__(self, solver, recorder):
        self._solver = solver
        self._recorder = recorder

    def park_cursor(self, at):
        _park_cursor(at)

    def read(self, at, attempt, until):
        reading = self._solver._read(at, attempt, until, self._recorder)
        return None if reading is None else AttemptReading(*reading)

    def find_panel(self, until):
        return self._solver._find_panel(until, self._recorder)

    def panel_on_screen(self, at):
        return _panel_on_screen(at)

    def enter(self, answer, at, *, clear):
        self._solver._enter(answer, at, clear=clear)

    def outcome(self):
        return Outcome(*self._solver._outcome(self._recorder))

    def note(self, note, data):
        self._recorder.event(note.value, **data)


def _slice_deadline(deadline, attempt):
    """This attempt's share of the time left: the rest split over the attempts still to come."""
    return slice_deadline(deadline, attempt, time.perf_counter())


def _next_low_checks(low_checks, score):
    """Consecutive strip checks below STRIP_THRESHOLD, counting this one (0 once it scores again)."""
    return next_low_checks(low_checks, score)


def _panel_on_screen(panel_loc):
    """True when the latest frame still shows the strip at PANEL_LOC (or there is no frame to tell by)."""
    frame = getattr(config.capture, 'frame', None)
    if frame is None:
        return True
    return strip_shows(frame, panel_loc)


def _park_cursor(panel_loc):
    """Move the cursor to the client corner farthest from the panel's strip (a failure only logs)."""
    window = getattr(config.capture, 'window', None)
    if panel_loc is None or not window:
        return
    x, y, w, h = strip_box(panel_loc)
    strip_x, strip_y = window['left'] + x + w / 2, window['top'] + y + h / 2
    try:
        corners = [(corner, CursorSafety.get_safe_position(corner)) for corner in CURSOR_CORNERS]
        target = CursorSafety.get_safe_position(farthest_corner((strip_x, strip_y), corners))
        mouse_move_to(target[0], target[1])
    except Exception as e:   # the reading goes on with the cursor where it is
        print(f"[LieDetector] cursor not parked: {e}")
        return
    time.sleep(CURSOR_PARK_SETTLE_S)


def _answer_to_type(reading):
    """The answer with the names weighed in; the networks' vote if SETTING_NAME_LIST is off, there
    is no such answer, or it holds a character the typer has no key for."""
    use_names = bool(local_settings.get(SETTING_NAME_LIST, NAME_LIST_DEFAULT))
    return answer_to_type(reading, use_names=use_names)


def _key_of(ch):
    """(key, with Shift) that types CH, or None if the typer has none."""
    return key_of(ch)


def _type_char(ch):
    """One answer character; capitals and symbols such as & with Shift held."""
    typed = _key_of(ch)
    if typed is None:
        print(f"[LieDetector] no key for {ch!r}: left out")
        return
    key, shift = typed
    if not shift:
        operational_press(key, 1, down_time=TYPE_DOWN_S, up_time=TYPE_GAP_S)
        return
    key_down('shift')
    try:
        operational_press(key, 1, down_time=TYPE_DOWN_S, up_time=TYPE_GAP_S)
    finally:
        key_up('shift')


def _find_pass_notice(frame, region=None):
    """Centre of the OK button of the "successfully passed" notice, or None (see PassNotice.find).

    REGION (x0, y0, x1, y1): only a notice whose OK button lies there counts.
    """
    return PASS_NOTICE.find(frame, region)


def find_pass_notice(frame, region=None):
    """Centre of the pass notice's OK button in FRAME (searched in REGION if given), or None.

    The same notice ends every Lie Detector: the text captcha and the
    minigames (Violetta on Maple 2026-12-09).
    """
    return _find_pass_notice(frame, region)


def pass_notice_at(frame, ok_centre):
    """True if the "successfully passed" line is still above the OK button centred at OK_CENTRE.

    The line sits 91 px above the button, so a cursor resting on the button
    does not cover it: this is the check made right before a click.
    """
    return PASS_NOTICE.shows_at(frame, ok_centre)


lie_detector_solver = LieDetectorSolver()
