"""The Lie Detector "starburst" entry notice: an adapter over maple_solver.entry_notice (ADR-0009).

Find the notice, say when it is on screen, follow it through its jumps and give where to
click it. What it looks like, how it is matched, every bar and why it is where it is (the
history from 2026-12-01 to 2026-12-21) is in the package:

* ``maple_solver.entry_notice.strokes``: the edge and stroke pictures (rainbow stripes, 2026-12-21);
* ``maple_solver.entry_notice.matching``: the template match, the tilts, the text lines, the bars;
* ``maple_solver.entry_notice.track``: a run of sightings that drifts like the notice (2026-12-13);
* ``maple_solver.entry_notice.detector``: ``StarburstDetector``'s rules, upright, dim and turned;
* ``maple_solver.entry_notice.tracker``: ``NoticeTracker``'s rules for the clicker.

This module keeps the names legacy callers use (the Notifier, the clicker in
src/modules/starburst_clicker.py, src/detection/starburst_text.py, tools/make_starburst_template.py
and the tests), with legacy's signatures: the constants, ``Starburst``, ``score_frame``,
``best_match``, ``best_of``, ``lines_present``, ``has_every_line``, ``find_starburst``,
``StarburstDetector`` (``clock`` a function giving seconds), ``NoticeTracker`` and the rest. It
loads the template through the asset registry (``load_template``, pinned in the manifest),
at import.

The detector and the tracker see the matcher through this module's own functions, looked up at
every call as legacy's were: a test that replaces ``score_frame``, ``best_match`` or
``lines_present`` here is heard by them.
"""

import os
import time

from maple_solver.entry_notice import matching, tracker
from maple_solver.entry_notice.detector import (
    CONFIDENT,
    CONFIRM_CHECKS,
    DIM_LINES,
    DIM_MIN,
    DIM_RISE_PX,
    DIM_S,
    GONE_CHECKS,
    PIN_CHECKS,
    PIN_HITS,
    TILTED_PIN,
    TILTED_SURE,
    NoticeDetector,
)
from maple_solver.entry_notice.matching import (
    CONFIRM_LINES,
    LINE_GAP_ROWS,
    MIN_SCORE,
    NOTICE_PAD,
    SAME_PLACE_PX,
    TILT_FINE,
    TILT_MAX,
    TILT_STEP,
    TILTED_HOLD,
    TILTED_MIN,
    TILTS,
    WORK_SCALE,
    NoticeMatcher,
    is_notice,
    match_at_tilt,
    min_score,
    notice_crop,
    same_place,
    still_notice,
    tilts_near,
)
from maple_solver.entry_notice.matching import Sighting as Starburst
from maple_solver.entry_notice.matching import turned_back as _turned_back
from maple_solver.entry_notice.strokes import EDGE_MIN, STROKE_CAP, edge_map, stroke_map
from maple_solver.entry_notice.track import (
    TRACK_EXTENT_PX,
    TRACK_FRAMES,
    TRACK_GAP_S,
    TRACK_PATH_PX,
    TRACK_RISE_PX,
    TRACK_S,
    TRACK_STEP_PX,
    TRACK_WINDOW,
)
from maple_solver.entry_notice.tracker import (
    HOLD_MIN,
    HOLD_PX,
    HOLD_REACH_PX,
    LINE_MIN,
    SWEEP_PER_FRAME,
    TRACK_AVOID_PX,
    TRACK_MIN,
)

from src.common.templates import load_template

__all__ = ['CONFIDENT', 'CONFIRM_CHECKS', 'CONFIRM_LINES', 'DIM_LINES', 'DIM_MIN', 'DIM_RISE_PX', 'DIM_S',
           'EDGE_MIN', 'GONE_CHECKS', 'HOLD_MIN', 'HOLD_PX', 'HOLD_REACH_PX', 'LINE_GAP_ROWS', 'LINE_MIN',
           'MATCHER', 'MIN_SCORE', 'NOTICE_PAD', 'PIN_CHECKS', 'PIN_HITS', 'SAME_PLACE_PX', 'STROKE_CAP',
           'SWEEP_PER_FRAME', 'TEMPLATE_FILE', 'TEMPLATE_PATH', 'TILTED_HOLD', 'TILTED_MIN', 'TILTED_PIN',
           'TILTED_SURE', 'TILTS', 'TILT_FINE', 'TILT_MAX', 'TILT_STEP', 'TRACK_AVOID_PX', 'TRACK_EXTENT_PX',
           'TRACK_FRAMES', 'TRACK_GAP_S', 'TRACK_MIN', 'TRACK_PATH_PX', 'TRACK_RISE_PX', 'TRACK_S',
           'TRACK_STEP_PX', 'TRACK_WINDOW', 'WORK_SCALE', 'NoticeTracker', 'Starburst', 'StarburstDetector',
           'best_match', 'best_of', 'edge_map', 'find_starburst', 'has_every_line', 'is_notice',
           'lines_present', 'min_score', 'notice_crop', 'same_place', 'score_frame', 'still_notice',
           'stroke_map', 'tilts_near']

TEMPLATE_FILE = 'detection/lie_detector/starburst_text_edges.png'   # under assets/, as the manifest pins it
TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                             'lie_detector', 'starburst_text_edges.png')
# Grey, as legacy read it (cv2.IMREAD_GRAYSCALE); None when it cannot be read, and then nothing
# is ever matched. Legacy read it at the first check; it is read here at import, where every
# template is (src/common/templates.py).
MATCHER = NoticeMatcher(load_template(TEMPLATE_FILE, grayscale=True, quiet=True))


def _template():
    """(the template at WORK_SCALE, at full size); None for both when the asset is missing."""
    return MATCHER.small, MATCHER.full


def score_frame(frame):
    """(best score, top-left of the text block in frame px) for the whole frame."""
    return MATCHER.score_frame(frame)


def lines_present(frame, found):
    """The smallest share, over the notice's text lines, of a line's template edges present at FOUND."""
    return MATCHER.lines_present(frame, found)


def best_match(frame, tilt=0.0):
    """Where FRAME looks most like the notice at TILT, whatever the score (None if nothing can be matched)."""
    return match_at_tilt(_LOOK, frame, tilt)


def has_every_line(frame, found):
    """True when the match FOUND in FRAME shows enough of each of the notice's text lines to confirm it."""
    return matching.has_every_line(_LOOK, frame, found)


def best_of(frame, tilts):
    """The match over TILTS that clears its bar by the most (or falls short by the least); None if none."""
    return matching.best_of(_LOOK, frame, tilts)


def find_starburst(frame, min_score=MIN_SCORE):
    """The notice in FRAME, or None. Its centre is the click target (inside the clickable box)."""
    return matching.find_notice(_LOOK, frame, min_score)


class _ModuleLook:
    """The matcher as this module's functions, looked up at each call (see the module text)."""

    def score_frame(self, frame):
        return score_frame(frame)

    def sighting(self, score, top_left, tilt=0.0, back=None):
        return MATCHER.sighting(score, top_left, tilt, back)

    def best_match(self, frame, tilt=0.0):
        return best_match(frame, tilt)

    def lines_present(self, frame, found):
        return lines_present(frame, found)


_LOOK = _ModuleLook()


class _ReadClock:
    """A maple_core Clock over a function giving seconds."""

    def __init__(self, read):
        self._read = read

    def now(self):
        return self._read()


class StarburstDetector(NoticeDetector):
    """Debounced: present after one CONFIDENT check or CONFIRM_CHECKS in a row; gone after GONE_CHECKS.

    The rules are maple_solver.entry_notice.detector's. CLOCK: a function giving seconds
    (``time.perf_counter``), read when the dim sighting is timed; ``_clock`` may be replaced.
    """

    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        super().__init__(_LOOK, _ReadClock(lambda: self._clock()))


class NoticeTracker(tracker.NoticeTracker):
    """Follows one notice through its jumps for the clicker (maple_solver.entry_notice.tracker)."""

    def __init__(self, tilt=0.0, seen=None):
        super().__init__(_LOOK, tilt, seen)
