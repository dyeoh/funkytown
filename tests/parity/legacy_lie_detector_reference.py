# ruff: noqa: E402, E501 (verbatim legacy lines, two modules in one file)
"""Frozen copy of the legacy text Lie Detector, for parity tests and the live check only.

Copied verbatim from ``main`` @ 2f4d9b96 (= ``develop`` @ f355c36c, the base of this port; both
files are the same at 21c7abf7, the base of the captcha reference), with the one legacy fix made
since (#77, ``main`` @ 3c41dd3a: a failed solve returns without the tail recording, so the siren
comes 4 s sooner): ``src/detection/lie_detector.py``
(the panel and its strip), then ``src/game/lie_detector.py`` (the controller: the attempts, typing,
the pass notice, the recording). The legacy copies were reduced to adapters over
``maple_solver.lie_detector`` (ADR-0009); this file keeps what they did, so
``test_lie_detector_parity.py`` can go on comparing the new code with it. Do not edit it and do
not import it outside ``tests/parity`` and ``tests/live``.

Verbatim, except the lines marked ``# reference:``: the controller imported the panel functions,
which are the first part of this file, and the captcha reader's names, which come from the frozen
reader (``legacy_captcha_reference``); and the module-level solver it made at import, which loaded
the captcha networks, is not made. The controller still uses the bot's own config, settings,
templates (served by the asset registry), cursor corners and input functions: they are not part of
this port, and the parity tests give both sides the same ones.
"""

# --- src/detection/lie_detector.py ------------------------------------------------------------

"""Detect the v255 Lie Detector captcha panel by its layout.

The panel ("Type in what you see ...", an animated distorted-text strip, a
60 s countdown) is drawn over the map while the bot keeps farming.
Unanswered, it moves the character to the Room of Truth for 3 hours and
flags the account (Maple2, 2026-11-29).

Its colours change on every appearance (blue panel + yellow text, green +
red, tan + purple, red + blue; strips yellow-green, dark green, cyan, white)
and so does its position (centre, top-right, right, bottom). The layout
does not: a 240x220 panel with the 196x44 strip at (25, 132) (Maple and
Maple2 recordings, 2026-11-29). Since 2026-12-09 the panel has a countdown
row on top: its top side lies 23 px higher, everything else is where it
was. So it is found by its two rectangles:

1. Half-resolution edge map matched against the two outlines: the best spot.
2. Full-resolution check of that spot. Borders: the strip's four sides and
   three of the panel's four must be sharp edges along most of their length.
   Margins: the panel bands beside the strip are flat tint (a wall of damage
   numbers has sharp "borders" everywhere but no flat margins).
   score = 0.7 * borders + 0.3 * flatness. Real panels >= 0.84 (borders
   >= 0.94, flatness >= 0.48 with skill effects behind a translucent panel);
   ordinary frames <= 0.69 (400 frames of the two recordings).

Once found, a panel is followed by its strip alone (strip_score): the
strip's border is the part of the layout that has never changed.
"""

import cv2
import numpy as np

PANEL_W, PANEL_H = 240, 220
TALL_PANEL_EXTRA = 23               # px the panel with the countdown row reaches above the classic one
STRIP = (25, 132, 196, 44)          # x, y, w, h inside the panel
INPUT_DY = 20                       # click/typing line under the strip ("Please click and enter.")

SEARCH_SCALE = 0.5
OUTLINE_PX = 2
PANEL_OUTLINE_WEIGHT = 0.5          # the strip border is the more reliable of the two
REFINE_PX = 2                       # full-res search around the half-res hit
# Frame kept around a checked box. With 2 px the border response of a panel
# edge 1-2 px outside the assumed box was cut off at the crop (0.0-0.12
# instead of 0.8-1.0), and one spot scored 0.29 where the search scored 0.87
# on the same frame (Maple 2026-12-09: the solver gave up on a live panel).
CHECK_PAD = 4
CANDIDATES = 3                      # half-res peaks verified at full res
NMS_PX = 20                         # half-res px suppressed around a taken peak
MARGIN = (5, 21)                    # px from the panel side: the flat band beside the strip
MARGIN_ROWS_ABOVE = 40              # the band runs from 40 px above the strip to its bottom
EDGE_THRESHOLD = 60                 # Sobel magnitude (max over channels) that counts as a border pixel
BORDER_INSET = 3                    # skip rounded corners
BORDER_WEIGHT = 0.7                 # score = 0.7 * borders + 0.3 * margin flatness
MATCH_THRESHOLD = 0.78    # panel still there (solver tracking): fading-in panels dip to ~0.77-0.79
# A new sighting must clear a higher bar: settled real panels score 0.85+, while
# the Laboratory map's window lattice once lined up at 0.80 (Maple, 2026-11-29).
DETECT_THRESHOLD = 0.82
# strip_score while a panel is followed: 0.90-1.00 on every recorded panel
# frame (old and new look, the cursor on the strip included), <= 0.53 at a
# spot the panel has left.
STRIP_THRESHOLD = 0.75
STRIP_SLACK_PX = 2                  # the search lands a pixel or two off the true spot
CONFIRM_CHECKS = 2                  # consecutive positive checks before acting


def _outline_template(scale):
    """Blurred outlines of the panel and strip at ``scale`` (float32)."""
    pad = 4
    w, h = int(PANEL_W * scale), int(PANEL_H * scale)
    sx, sy, sw, sh = (int(v * scale) for v in STRIP)
    t = np.zeros((h + 2 * pad, w + 2 * pad), np.float32)
    cv2.rectangle(t, (pad, pad), (pad + w - 1, pad + h - 1), PANEL_OUTLINE_WEIGHT, OUTLINE_PX)
    cv2.rectangle(t, (pad + sx, pad + sy), (pad + sx + sw - 1, pad + sy + sh - 1), 1.0, OUTLINE_PX)
    return cv2.GaussianBlur(t, (5, 5), 0), pad


_TEMPLATE, _TEMPLATE_PAD = _outline_template(SEARCH_SCALE)


def _edge_magnitude(bgr):
    gx = cv2.convertScaleAbs(cv2.Sobel(bgr, cv2.CV_16S, 1, 0))
    gy = cv2.convertScaleAbs(cv2.Sobel(bgr, cv2.CV_16S, 0, 1))
    return cv2.max(gx, gy).max(axis=2).astype(np.float32)


def _candidates(frame):
    """Up to CANDIDATES panel top-lefts from the half-resolution outline match."""
    small = cv2.resize(frame, None, fx=SEARCH_SCALE, fy=SEARCH_SCALE, interpolation=cv2.INTER_AREA)
    edges = _edge_magnitude(small)
    if edges.shape[0] < _TEMPLATE.shape[0] or edges.shape[1] < _TEMPLATE.shape[1] or not edges.any():
        return []
    result = cv2.matchTemplate(edges, _TEMPLATE, cv2.TM_CCOEFF_NORMED)
    found = []
    for _ in range(CANDIDATES):
        _, _, _, (x, y) = cv2.minMaxLoc(result)
        found.append((int((x + _TEMPLATE_PAD) / SEARCH_SCALE), int((y + _TEMPLATE_PAD) / SEARCH_SCALE)))
        result[max(0, y - NMS_PX):y + NMS_PX + 1, max(0, x - NMS_PX):x + NMS_PX + 1] = -1.0
    return found


def _directional_edges(bgr):
    blurred = cv2.GaussianBlur(bgr, (3, 3), 0).astype(np.float32)
    gx = np.abs(cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)).max(axis=2)
    gy = np.abs(cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)).max(axis=2)
    return gx, gy


def _sides(gx, gy, x, y, w, h):
    """Fraction of each side (top, bottom, left, right) of a box that is a sharp edge."""
    i = BORDER_INSET
    top = gy[y - 1:y + 2, x + i:x + w - i].max(axis=0)
    bottom = gy[y + h - 2:y + h + 1, x + i:x + w - i].max(axis=0)
    left = gx[y + i:y + h - i, x - 1:x + 2].max(axis=1)
    right = gx[y + i:y + h - i, x + w - 2:x + w + 1].max(axis=1)
    return [float((side > EDGE_THRESHOLD).mean()) for side in (top, bottom, left, right)]


def _margin_flatness(gx, gy, x, y):
    """1 - edge density of the panel margins beside the strip (flat tint on a real panel)."""
    sx, sy, _sw, sh = STRIP
    m0, m1 = MARGIN
    rows = slice(y + sy - MARGIN_ROWS_ABOVE, y + sy + sh)
    bands = [np.maximum(gx[rows, x + m0:x + m1], gy[rows, x + m0:x + m1]),
             np.maximum(gx[rows, x + PANEL_W - m1:x + PANEL_W - m0], gy[rows, x + PANEL_W - m1:x + PANEL_W - m0])]
    busy = np.mean([float((band > EDGE_THRESHOLD).mean()) for band in bands])
    return 1.0 - busy


def _borders(gx, gy, x, y, tall):
    """The strip's weakest side and the panel's second weakest (one may sit on a same-colour scene).

    TALL: the edge maps reach TALL_PANEL_EXTRA px above the box, so the
    panel's top side may be the classic one or the taller panel's.
    """
    sx, sy, sw, sh = STRIP
    strip = _sides(gx, gy, x + sx, y + sy, sw, sh)
    panel = _sides(gx, gy, x, y, PANEL_W, PANEL_H)
    if tall:
        panel[0] = max(panel[0], _top_side(gx, gy, x, y - TALL_PANEL_EXTRA, PANEL_W))
    return min(min(strip), sorted(panel)[1])


def _top_side(gx, gy, x, y, w):
    """Fraction of the row at Y, from X over W px, that is a sharp horizontal edge."""
    i = BORDER_INSET
    top = gy[y - 1:y + 2, x + i:x + w - i].max(axis=0)
    return float((top > EDGE_THRESHOLD).mean())


def layout_score(frame, panel_loc):
    """How well the panel layout sits at ``panel_loc``: 0..1."""
    return _best_near(frame, panel_loc, 0)[0]


def _best_near(frame, panel_loc, radius):
    """Best (score, loc) within ``radius`` px of ``panel_loc``; edges computed once."""
    x, y = panel_loc
    height, width = frame.shape[:2]
    pad = max(radius + 2, CHECK_PAD)
    x0, y0 = x - pad, y - pad
    if x0 < 0 or y0 < 0 or x + PANEL_W + pad > width or y + PANEL_H + pad > height:
        return 0.0, None
    above = min(y0, TALL_PANEL_EXTRA)   # rows kept above the box, for the taller panel's top side
    tall = above >= TALL_PANEL_EXTRA - pad + radius + 1    # ...enough of them for every spot tried
    gx, gy = _directional_edges(frame[y0 - above:y + PANEL_H + pad, x0:x + PANEL_W + pad])
    best, best_at = -1.0, (pad, pad + above)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            border = _borders(gx, gy, pad + dx, pad + above + dy, tall)
            if border > best:
                best, best_at = border, (pad + dx, pad + above + dy)
    flat = _margin_flatness(gx, gy, *best_at)
    score = BORDER_WEIGHT * best + (1 - BORDER_WEIGHT) * flat
    return score, (x0 + best_at[0], y0 - above + best_at[1])


def find_panel(frame):
    """(score, panel top-left) of the most panel-like spot, or (0.0, None)."""
    best, best_loc = 0.0, None
    for candidate in _candidates(frame):
        score, loc = _best_near(frame, candidate, REFINE_PX)
        if score > best:
            best, best_loc = score, loc
    return best, best_loc


def strip_score(frame, panel_loc):
    """How well the strip of a panel at ``panel_loc`` shows, 0..1 (the layout score less the outer box).

    The check for a panel that is being read. The outer box changed with
    the countdown row; the strip's border and the flat margins beside it
    never have (the margins keep a wall of damage numbers, sharp edges
    everywhere, from passing for a strip). The best spot within
    STRIP_SLACK_PX counts.
    """
    x, y = panel_loc
    sx, sy, sw, sh = STRIP
    pad = CHECK_PAD + STRIP_SLACK_PX
    top = y + sy - MARGIN_ROWS_ABOVE - pad       # the margins start above the strip
    height, width = frame.shape[:2]
    if x - pad < 0 or top < 0 or x + PANEL_W + pad > width or y + sy + sh + pad > height:
        return 0.0
    gx, gy = _directional_edges(frame[top:y + sy + sh + pad, x - pad:x + PANEL_W + pad])
    origin_y = pad - (sy - MARGIN_ROWS_ABOVE)    # the panel's top-left row in the crop (above it)
    slack = range(-STRIP_SLACK_PX, STRIP_SLACK_PX + 1)
    best, best_at = -1.0, (pad, origin_y)
    for dy in slack:
        for dx in slack:
            border = min(_sides(gx, gy, pad + dx + sx, origin_y + dy + sy, sw, sh))
            if border > best:
                best, best_at = border, (pad + dx, origin_y + dy)
    flat = _margin_flatness(gx, gy, *best_at)
    return BORDER_WEIGHT * best + (1 - BORDER_WEIGHT) * flat


def strip_box(panel_loc):
    """(x, y, w, h) of the captcha strip for a panel at ``panel_loc``."""
    sx, sy, sw, sh = STRIP
    return panel_loc[0] + sx, panel_loc[1] + sy, sw, sh


def input_point(panel_loc):
    """Frame point to click to focus the answer box under the strip."""
    x, y, w, h = strip_box(panel_loc)
    return x + w // 2, y + h + INPUT_DY


class CaptchaDetector:
    """Confirms the panel over CONFIRM_CHECKS consecutive checks; fires once per appearance."""

    def __init__(self, threshold=DETECT_THRESHOLD, confirm=CONFIRM_CHECKS):
        self._threshold = threshold
        self._confirm = confirm
        self._hits = 0
        self._fired = False
        self.last_score = 0.0
        self.last_loc = None

    def present(self, frame, panel_loc=None):
        """Single check: is a panel on this frame (at ``panel_loc`` if given)?"""
        if panel_loc is not None:
            return layout_score(frame, panel_loc) >= self._threshold
        return find_panel(frame)[0] >= self._threshold

    def update(self, frame):
        """Feed one frame; True exactly once when the panel is confirmed."""
        self.last_score, self.last_loc = find_panel(frame)
        if self.last_score < self._threshold:
            self._hits = 0
            self._fired = False  # panel gone: the next one fires again
            return False
        self._hits += 1
        if self._hits < self._confirm or self._fired:
            return False
        self._fired = True
        return True


# --- src/game/lie_detector.py ---------------------------------------------------------------

"""
Lie Detector Controller
========================

Answers the v255 text captcha. Called by the Notifier once the panel is
confirmed, with the bot already IDLE and every key released.

Observed flow (Maple, 2026-11-29): a wrong answer brings a new captcha in a
new panel (new tint, new position, "Ntimes left"); the countdown carries on
across attempts; a right answer closes the panel and shows "You have
successfully passed the Lie Detector test." with an OK button.

Each attempt:
1. Read the strip of the panel over many frames; the strip is animated and
   one frame never shows the whole answer.
2. Click the answer box under the strip, type the answer (Shift for
   capitals), press Enter.
3. Pass notice -> click OK, passed. A panel again (anywhere) -> next
   attempt on it. No panel for a while -> passed.

Everything is recorded to logs/captcha/<timestamp>/ for training data and
debugging: a full screenshot every second, every strip crop (npz, with its
attempt number), and session.json with the readings, clicks and outcome; a
passed attempt logs ``passed_answer``, a verified label. When the solver
fails, ``record_until_gone`` keeps recording while a human answers.
"""

import json
import os
import threading
import time

import cv2
import numpy as np

from src.common import config
from src.common.local_settings import local_settings
from src.common.templates import LIE_DETECTOR_OK_SPRITES, LIE_DETECTOR_PASSED_TEXT
from src.common.ui_interfaces import CursorSafety
from src.common.vkeys import key_down, key_up, mouse_move_to, operational_click, operational_press
from .legacy_captcha_reference import MIN_ANSWER_LEN, READ_FRAMES, ClipReader, crop_strip  # reference: was `from src.detection.captcha_solver import ...` (the frozen reader)
# reference: `from src.detection.lie_detector import (MATCH_THRESHOLD, STRIP_THRESHOLD, find_panel, input_point, strip_box, strip_score)` dropped: they are defined above

# The game gives ONE 60 s countdown for all four tries (a wrong answer shows a new
# captcha, the clock keeps running); timeout and a 4th wrong answer both mean the
# Room of Truth. Detection, typing and the outcome wait come out of the margin.
ANSWER_BUDGET_S = 55.0      # from the solver's start, all attempts together
POLL_S = 0.05
FRAME_POLL_S = 0.005        # new-frame wait while reading: 0.05 s missed ~1/3 of the 30 fps images
# A reading is READ_FRAMES strip frames in a row (~2.5 s), collected first and
# read once at the end: that is what the networks were tested with, and running
# them while collecting would drop frames. Offline (bubut, 2026-12-11, 18 real
# captchas each read by networks that had not seen it): 16 right; fewer, spread
# frames read worse (16 frames: 13 right).
# Fewer frames than this by the deadline: no answer (a guess would use up a try and bring a new strip).
MIN_READ_FRAMES = 16
MAX_ATTEMPTS = 4
PANEL_CHECK_EVERY = 5       # frames between panel-still-there checks while reading
# A panel being read is followed by its strip's border alone (strip_score):
# the outer box grew a countdown row and the old whole-panel check then
# called a live panel gone nine times in 5 s (Maple 2026-12-09, no answer typed).
# Mobs and effects passing over the panel dip the score for a moment;
# on Maple2 (2026-11-30, panel bottom-left under the mobs) every dip restarted
# the reading and cost an attempt, so all four went in 5 s without an answer.
PANEL_GONE_CHECKS = 3       # consecutive low checks (~0.5 s) before the panel counts as gone
MAX_RELOCATIONS = 8         # re-finds of the panel (which cost no attempt) per solve
FIND_PANEL_S = 3.0          # time to find the panel again before giving up
SETTLE_S = 1.0              # after Enter: let the old panel close / the next one open
OUTCOME_S = 8.0             # then watch this long for the pass notice or a new panel (a wrong answer shows one at once)
GONE_FOR_S = 2.5            # no panel this long: the human-answer recording stops
CLEAR_BACKSPACES = 12
TYPE_DOWN_S = 0.04
TYPE_GAP_S = 0.06
# Type the answer with the NPC/monster names weighed in (Reading.listed) instead of the networks'
# vote; both are logged either way ('votes' event). On unless the setting says false (the owner's
# word, 2026-12-18): logged on the VMs first, the names were right on 5 of 5 readings and the vote
# on 4 (it typed 'lmpe' for 'Impe': capital I and small L look alike to the networks).
SETTING_NAME_LIST = 'lie_detector.name_list'
NAME_LIST_DEFAULT = True
# Symbols of the names typed with Shift (US layout): the key under each. The others (' . - / [ ]
# \ , ; = `) are keys of their own, like digits and letters.
SHIFTED_SYMBOLS = {'!': '1', '%': '5', '&': '7', '*': '8', '(': '9', ')': '0', '_': '-', '+': '=',
                   ':': ';', '<': ',', '>': '.', '?': '/', '"': "'"}
PLAIN_SYMBOLS = set("'.-/[]\\,;=`")
CLICK_SETTLE_S = 0.25
# The cursor's hand hid a letter of the strip for a whole reading (Maple
# 2026-12-09: the last click on the notice was where the strip then opened).
CURSOR_CORNERS = ('top_left', 'top_right', 'bottom_left', 'bottom_right')
CURSOR_PARK_SETTLE_S = 0.05   # cursor moved -> the next frames show the strip without it
# The pass notice is known by its text line: 1.000 on the real notice, 0.49 at most on 62
# frames without it (both VMs, 2026-12-08 to 2026-12-14). The OK button under it only gives
# the place to click. It cannot be what decides: the mouse cursor resting on it lowers its
# match from 0.998 to 0.974 (Maple 2026-12-14: the notice went unseen at the old 0.98 limit
# and a passed test was counted as failed) and, lying across its middle, to 0.88.
PASSED_TEXT_THRESHOLD = 0.85  # the "successfully passed" line
PASSED_OK_THRESHOLD = 0.88    # the OK sprite under it; below this the button is taken to be where the text puts it
PASSED_TEXT_OFFSET = (-121, -91)  # text line top-left from the OK button's top-left (real notice)
PASSED_TEXT_SLACK = 30            # px around that offset: the box is sized to its text
FULL_SHOT_EVERY_S = 1.0
RECORD_TAIL_S = 4.0
HUMAN_RECORD_S = 180.0      # recording while a human answers after a failed solve
RECORD_ROOT = os.path.join('logs', 'captcha')

# solve() outcomes
PASSED = 'passed'
FAILED = 'failed'
FALSE_ALARM = 'false_alarm'   # gone before one reading and not back: not a real panel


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
            if outcome != FAILED:  # reference: legacy fix #77, applied here as on main
                self._record_tail(recorder)
            recorder.event('outcome', result=outcome)
            recorder.close()
        return outcome

    # ------------------------------------------------------------------

    def _attempts(self, panel_loc, recorder):
        if not self.available:
            recorder.event('no_model')
            return FAILED
        deadline = time.perf_counter() + ANSWER_BUDGET_S
        _park_cursor(panel_loc)
        read_any = False
        attempt, relocations = 1, 0
        while attempt <= MAX_ATTEMPTS:
            if panel_loc is None and not read_any:
                recorder.event('false_alarm', attempt=attempt)
                return FALSE_ALARM
            if panel_loc is None or time.perf_counter() >= deadline or relocations > MAX_RELOCATIONS:
                recorder.event('gave_up', attempt=attempt, relocations=relocations)
                return FAILED
            reading = self._read(panel_loc, attempt, _slice_deadline(deadline, attempt), recorder)
            if reading is None:
                # Lost the panel mid-reading: find it again; only answers use up attempts.
                relocations += 1
                panel_loc = self._find_panel(time.perf_counter() + FIND_PANEL_S, recorder)
                continue
            read_any = True
            answer, confidence, frames, why = reading
            this_attempt = attempt  # the strips of this reading are recorded under it
            recorder.event('reading', attempt=this_attempt, panel=list(panel_loc), answer=answer,
                           confidence=round(confidence, 3), frames=frames, why=why,
                           left_s=round(deadline - time.perf_counter(), 1))
            if len(answer) < MIN_ANSWER_LEN:
                continue  # nothing typed: the game has not counted a try, read the same captcha again
            if not _panel_on_screen(panel_loc):
                # it closed during the last frames of the reading: never type into the game itself
                recorder.event('panel_gone_before_typing', attempt=this_attempt)
                relocations += 1
                panel_loc = self._find_panel(time.perf_counter() + FIND_PANEL_S, recorder)
                continue
            attempt += 1
            self._enter(answer, panel_loc, clear=this_attempt > 1)
            _park_cursor(panel_loc)   # the answer box is where the pass notice appears: leave nothing on it
            passed, panel_loc = self._outcome(recorder)
            if passed:
                recorder.event('passed_answer', attempt=this_attempt, answer=answer)  # a verified training label
                return PASSED
            recorder.event('wrong', attempt=this_attempt, next_panel=panel_loc and list(panel_loc))
        return FAILED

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
        box = strip_box(panel_loc)
        crops = []
        count, low_checks = 0, 0
        for frame in self._frames(deadline):
            count += 1
            recorder.frame(frame)
            if count % PANEL_CHECK_EVERY == 0:
                score = strip_score(frame, panel_loc)
                low_checks = _next_low_checks(low_checks, score)
                if low_checks:
                    # Recorded with the frame number, to match against the screenshots.
                    recorder.event('panel_dip', attempt=attempt, frame=count, score=round(float(score), 3))
            if low_checks >= PANEL_GONE_CHECKS:
                recorder.event('panel_moved_or_gone', attempt=attempt, frame=count, score=round(float(score), 3))
                return None
            if low_checks:
                continue  # covered for the moment: keep these frames out of the reading
            crop = crop_strip(frame, box)
            recorder.strip(crop, attempt)
            crops.append(crop)
            if len(crops) >= READ_FRAMES:
                break
        if len(crops) < MIN_READ_FRAMES:
            recorder.event('too_few_frames', attempt=attempt, frames=len(crops))
            return None
        reading = self._reader.read(crops)
        # Each network's own text: shows later which of them a wrong (or right) answer came from;
        # and the answer with and without the names, typed or not.
        recorder.event('votes', attempt=attempt, texts=list(reading.texts), vote=reading.answer,
                       listed=reading.listed)
        why = 'frames' if len(crops) >= READ_FRAMES else 'time'
        return _answer_to_type(reading), reading.agreement, len(crops), why

    def _find_panel(self, deadline, recorder):
        """The panel's current top-left, or None if none shows before ``deadline``."""
        for frame in self._frames(deadline):
            score, loc = find_panel(frame)
            if score >= MATCH_THRESHOLD:
                recorder.event('panel', at=list(loc), score=round(score, 3))
                return loc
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
        for frame in self._frames(time.perf_counter() + OUTCOME_S):
            recorder.frame(frame)
            ok_button = _find_pass_notice(frame)
            if ok_button is not None:
                self._click_ok(frame, ok_button, recorder)
                return True, None
            score, loc = find_panel(frame)
            if score >= MATCH_THRESHOLD:
                return False, loc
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
        last_seen = time.perf_counter()
        passed = False
        try:
            for frame in self._frames(time.perf_counter() + HUMAN_RECORD_S):
                recorder.frame(frame)
                if panel_loc is None or strip_score(frame, panel_loc) < STRIP_THRESHOLD:
                    panel_loc = self._panel_now(frame)
                if panel_loc is not None:
                    last_seen = time.perf_counter()
                    recorder.strip(crop_strip(frame, strip_box(panel_loc)), 0)
                    continue
                passed = self._closed_pass_notice(frame, recorder)
                if passed or time.perf_counter() - last_seen >= GONE_FOR_S:
                    break
        finally:
            recorder.event('human_done', passed=passed)
            recorder.close()
        if passed and on_passed is not None:
            on_passed()

    def _closed_pass_notice(self, frame, recorder):
        """Close the pass notice if it shows; True when it did."""
        ok_button = _find_pass_notice(frame)
        if ok_button is None:
            return False
        self._click_ok(frame, ok_button, recorder)
        return True

    @staticmethod
    def _panel_now(frame):
        score, loc = find_panel(frame)
        return loc if score >= MATCH_THRESHOLD else None

    def _record_tail(self, recorder):
        """A few more screenshots after the attempt: notices, the next panel, the map."""
        for frame in self._frames(time.perf_counter() + RECORD_TAIL_S):
            recorder.frame(frame)
            time.sleep(POLL_S * 4)


def _slice_deadline(deadline, attempt):
    """This attempt's share of the time left: the rest split over the attempts still to come."""
    now = time.perf_counter()
    attempts_left = MAX_ATTEMPTS - attempt + 1
    return now + max(0.0, deadline - now) / max(1, attempts_left)


def _next_low_checks(low_checks, score):
    """Consecutive strip checks below STRIP_THRESHOLD, counting this one (0 once it scores again)."""
    if score >= STRIP_THRESHOLD:
        return 0
    return low_checks + 1


def _panel_on_screen(panel_loc):
    """True when the latest frame still shows the strip at PANEL_LOC (or there is no frame to tell by)."""
    frame = getattr(config.capture, 'frame', None)
    if frame is None:
        return True
    return strip_score(frame, panel_loc) >= STRIP_THRESHOLD


def _park_cursor(panel_loc):
    """Move the cursor to the client corner farthest from the panel's strip (a failure only logs)."""
    window = getattr(config.capture, 'window', None)
    if panel_loc is None or not window:
        return
    x, y, w, h = strip_box(panel_loc)
    strip_x, strip_y = window['left'] + x + w / 2, window['top'] + y + h / 2

    def distance(corner):
        corner_x, corner_y = CursorSafety.get_safe_position(corner)
        return (corner_x - strip_x) ** 2 + (corner_y - strip_y) ** 2

    try:
        target = CursorSafety.get_safe_position(max(CURSOR_CORNERS, key=distance))
        mouse_move_to(target[0], target[1])
    except Exception as e:   # the reading goes on with the cursor where it is
        print(f"[LieDetector] cursor not parked: {e}")
        return
    time.sleep(CURSOR_PARK_SETTLE_S)


def _answer_to_type(reading):
    """The answer with the names weighed in; the networks' vote if SETTING_NAME_LIST is off, there
    is no such answer, or it holds a character the typer has no key for."""
    if not local_settings.get(SETTING_NAME_LIST, NAME_LIST_DEFAULT):
        return reading.answer
    if not reading.listed or not all(_key_of(ch) for ch in reading.listed):
        return reading.answer
    return reading.listed


def _key_of(ch):
    """(key, with Shift) that types CH, or None if the typer has none."""
    if ch.isascii() and ch.isalpha():
        return ch.lower(), ch.isupper()
    if (ch.isascii() and ch.isdigit()) or ch in PLAIN_SYMBOLS:
        return ch, False
    if ch in SHIFTED_SYMBOLS:
        return SHIFTED_SYMBOLS[ch], True
    return None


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
    """Centre of the OK button of the "successfully passed" notice, or None.

    Only that notice is a pass: it is known by its line "You have successfully
    passed the Lie Detector test". The same popup and button carry other
    messages, which are not a pass. The OK button is then looked for where the
    notice puts it under that line; a cursor lying on the button can hide it
    from the match, and then that place itself is the answer.

    REGION (x0, y0, x1, y1): only a notice whose OK button lies there counts
    (a full frame costs ~85 ms, the middle of the screen a quarter of that).
    """
    text = _find_passed_text(frame, region)
    if text is None:
        return None
    width, height = _OK_SIZE
    ok_x, ok_y = text[0] - PASSED_TEXT_OFFSET[0], text[1] - PASSED_TEXT_OFFSET[1]
    seen = _find_ok_sprite(frame, (ok_x - PASSED_TEXT_SLACK, ok_y - PASSED_TEXT_SLACK,
                                   ok_x + width + PASSED_TEXT_SLACK, ok_y + height + PASSED_TEXT_SLACK))
    if seen is not None:
        (ok_x, ok_y), (width, height) = seen
    if region is not None and not (region[0] <= ok_x and ok_x + width <= region[2]
                                   and region[1] <= ok_y and ok_y + height <= region[3]):
        return None
    return ok_x + width // 2, ok_y + height // 2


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
    sizes = {bgr.shape[:2] for bgr, _mask in _OK_SPRITES}      # the centre was found with one of them
    return any(_passed_text_above(frame, ok_centre[0] - width // 2, ok_centre[1] - height // 2)
               for height, width in sizes)


# (BGR, 3-channel alpha mask) of each OK sprite, built once
_OK_SPRITES = [(np.ascontiguousarray(sprite[..., :3]), cv2.merge([sprite[..., 3]] * 3))
               for sprite in LIE_DETECTOR_OK_SPRITES]


_OK_SIZE = max(((bgr.shape[1], bgr.shape[0]) for bgr, _mask in _OK_SPRITES), default=(83, 26))   # width, height


def _find_passed_text(frame, region=None):
    """Top-left of the "successfully passed" line in FRAME, or None.

    REGION (x0, y0, x1, y1) is where the notice's OK button may lie; the line
    is looked for where such a button would have it.
    """
    if LIE_DETECTOR_PASSED_TEXT is None:
        return None
    th, tw = LIE_DETECTOR_PASSED_TEXT.shape[:2]
    left, top, area = 0, 0, frame
    if region is not None:
        ok_w, ok_h = _OK_SIZE
        left = max(0, region[0] + PASSED_TEXT_OFFSET[0] - PASSED_TEXT_SLACK)
        top = max(0, region[1] + PASSED_TEXT_OFFSET[1] - PASSED_TEXT_SLACK)
        right = region[2] - ok_w + PASSED_TEXT_OFFSET[0] + tw + PASSED_TEXT_SLACK
        bottom = region[3] - ok_h + PASSED_TEXT_OFFSET[1] + th + PASSED_TEXT_SLACK
        area = frame[top:max(top, bottom), left:max(left, right)]
    if area.shape[0] < th or area.shape[1] < tw:
        return None
    result = cv2.matchTemplate(area, LIE_DETECTOR_PASSED_TEXT, cv2.TM_CCOEFF_NORMED)
    result[~np.isfinite(result)] = 0
    _, score, _, loc = cv2.minMaxLoc(result)
    if score < PASSED_TEXT_THRESHOLD:
        return None
    return loc[0] + left, loc[1] + top


def _find_ok_sprite(frame, region=None):
    """((x, y) top-left, (w, h)) of the best OK sprite match above PASSED_OK_THRESHOLD, or None.

    REGION (x0, y0, x1, y1) limits the search; the position is in frame pixels either way.
    """
    left, top, area = 0, 0, frame
    if region is not None:
        left, top = max(0, region[0]), max(0, region[1])
        area = frame[top:region[3], left:region[2]]
    best, found = 0.0, None
    for bgr, mask in _OK_SPRITES:
        if area.shape[0] < bgr.shape[0] or area.shape[1] < bgr.shape[1]:
            continue
        result = cv2.matchTemplate(area, bgr, cv2.TM_CCORR_NORMED, mask=mask)
        result[~np.isfinite(result)] = 0
        _, score, _, loc = cv2.minMaxLoc(result)
        if score > best:
            best, found = score, ((loc[0] + left, loc[1] + top), (bgr.shape[1], bgr.shape[0]))
    if best < PASSED_OK_THRESHOLD:
        return None
    return found


def _passed_text_above(frame, ok_x, ok_y):
    """True if the "successfully passed" line sits where the notice puts it above the OK button."""
    if LIE_DETECTOR_PASSED_TEXT is None:
        return False
    th, tw = LIE_DETECTOR_PASSED_TEXT.shape[:2]
    x0 = max(0, ok_x + PASSED_TEXT_OFFSET[0] - PASSED_TEXT_SLACK)
    y0 = max(0, ok_y + PASSED_TEXT_OFFSET[1] - PASSED_TEXT_SLACK)
    region = frame[y0:ok_y + PASSED_TEXT_OFFSET[1] + th + PASSED_TEXT_SLACK,
                   x0:ok_x + PASSED_TEXT_OFFSET[0] + tw + PASSED_TEXT_SLACK]
    if region.shape[0] < th or region.shape[1] < tw:
        return False
    result = cv2.matchTemplate(region, LIE_DETECTOR_PASSED_TEXT, cv2.TM_CCOEFF_NORMED)
    return float(result.max()) >= PASSED_TEXT_THRESHOLD


# reference: `lie_detector_solver = LieDetectorSolver()` dropped: it loaded a reader at import; a test makes its own solver
