# ruff: noqa: E402, E501 (verbatim legacy lines, two modules in one file)
"""Frozen copy of the legacy entry notice ("starburst") detector and its text check, for parity tests and the live check only.

Copied verbatim from ``main`` @ f21718aa (= ``develop`` @ 13a1bd61, the base of this port; the two
files are the same on both): ``src/detection/starburst.py`` (the detector, the tracker, the
stroke picture), then ``src/detection/starburst_text.py`` (the learned check of a sighting's
text). The legacy copies were reduced to adapters over ``maple_solver.entry_notice`` (ADR-0009);
this file keeps what they did, so ``test_entry_notice_parity.py`` can go on comparing the new code
with it. Do not edit it and do not import it outside ``tests/parity`` and ``tests/live``.

Verbatim, except the lines marked ``# reference:``: the text check's future import comes first
(it must), and it imported ``stroke_map`` from the detector, which is the first part of this file.
Both parts read their files (the template, the weights) by the same paths as legacy: this file
sits as deep in the repository as ``src/detection``. The text check still reads the bot's own
settings (``lie_detector.text_check``); the parity tests give both sides the same.
"""

from __future__ import annotations  # reference: the text check's first line, moved up (it must come first)

# --- src/detection/starburst.py ------------------------------------------------------------------

"""The Lie Detector "starburst" entry notice: find it, and where to click it.

MapleSEA, 2026-12-01: before the Lie Detector itself, a translucent blob
(green or pink, sometimes two-toned) moves around the screen for 60 s with
"<countdown> / Lie Detector Test / Activated / To enter, first / Click N times",
each letter in a random colour. It has to be clicked N times (one click at a
time; the whole box is clickable), or the character goes to the Room of Truth.

Neither its text nor a sprite for it is in the client data, so it is found
from pixels, by its letters' edges: the blob is blurred and has almost no
gradient, while every letter differs from it in at least one colour channel.
The per-pixel maximum of the B, G and R morphological gradients, thresholded,
is matched against the four text lines cut from a real frame
(tools/make_starburst_template.py), whatever the colours.

Measured on 2026-12-01 (half scale, ~4 ms a frame): 12 notice frames scored
0.69-0.86, including under the game menu and heavy skill effects; 60+ other
frames (farming effects, the jail, the other minigames) at most 0.43.

Maple2, 2026-12-09: a notice drawn turned ~12 degrees clockwise, dim grey
text on a blob of wavy stripes; upright it scored 0.39 and was missed. So
the frame is also checked turned back by a few degrees (TILTS). Turning the
full-size frame and then matching as usual scored that notice 0.50-0.71
(13 frames) against at most 0.48 for 153 frames without one; turned
templates (0.38-0.55) and lower edge thresholds were worse.

Maple2, 2026-12-13 (jailed): on a busy map many letters had the blob's own
colour and the monsters and damage numbers behind the blob filled the box
with edges. The notice scored 0.52-0.58 over scenery and about 0.40 over
monsters, and was lost after its first jump. The best match's place stayed
right all the same: for 6 s it sat on the notice, a few px from frame to
frame, at 0.30-0.50, while a static piece of UI text scored 0.43 on one
pixel for 380 frames. So a notice that is known to be there is followed
at lower scores (NoticeTracker): near where it was just seen, and after a
click by a match that keeps its place and drifts the way the notice does.

That notice had been up for 36 s before it was confirmed at all: the near
misses kept every 2 s show it from its countdown's 57 on, at 0.48-0.56,
under the bar every time. What it had, and nothing else that scores so
does: it stayed at one place, wandering a few px in both directions, with
something of each of its four text lines. So such a dim match confirms
the notice too (StarburstDetector, DIM_*). Of the 100 near misses kept on
both VMs over three days (lossless crops, 0.46-0.61), 58 were on a fixed
row of the screen (scrolling banners: they move along x only), 11 were the
game menu (it does not move), 21 were notices (0.45-1.0 of every line) and
the other 10 had 0.19 or less of some line. JPEG frames score about 0.1
lower than the capture's own: recordings and screenshots understate it.

Maple 2026-12-18 and Maple2 2026-12-20 (Sunken Ruins 3): an elite boss's
banner ("Leader of the Abyss: The darkness of the abyss will consume you...")
under a green rune message scored 0.58-0.60 upright, two checks in a row,
and was taken for a notice; nothing was clicked, the bot stood still for a
second. Turned by a degree it scored 0.54-0.57, so the turned check would
have let it in as well. Of the notice's four text lines it had 0.21 at
most (0.00 in most frames): two lines of text match two of the four. So a
sighting confirms the notice only with something of every line
(CONFIRM_LINES). The 414 sightings of the eleven recorded notices that
score enough to confirm (lossless crops, upright and turned) have 0.37 and
more; the 124 near misses kept of that banner and of the buff bar's row
0.11 at most. The game menu has all four lines (0.64-0.77) and still needs
its own check (the notifier's).

Another machine, 2026-12-21 (jailed; the notice was never detected): the
blob was a zigzag of rainbow stripes, the text turned 7 degrees, and it
stayed at one place for the whole minute (19 px across in 13 frames, so the
dim sighting's drift rule could not have seen it either). Every letter was
there (96% of the template's edge pixels were edges), but so were the
stripes: 44% of the rest of the box counted as edges (3-7% on the notices
that are found), and it scored 0.36-0.43 at its tilt.

An edge is a change of colour, and a stripe is one too. What a letter has
and a stripe has not is its width: at WORK_SCALE a letter's stroke is one
pixel wide. So the text is matched on a stroke picture (stroke_map): per
pixel, the closing minus the opening of each colour channel, which is zero
on a ramp of any slope and large where something a pixel or two wide stands
out, lighter or darker. Capped (STROKE_CAP), so a damage number does not
outweigh dim letters. The template stays the one cut from edges: its lines
are where the strokes are.

Measured on everything recorded on 2026-12-21, the doors and bars as they
were: that notice scores 0.63-0.73 at its tilt and is confirmed on each of
its 13 frames; the eleven recorded notices are all confirmed, none later;
both banners are still refused; frames without a notice score lower (99 in
100 under 0.44, was 0.50). Two notices lost live are found on their kept
pictures: Maple2 2026-12-09 on a frame that scored 0.50 and now 0.55, and
Maple2 2026-12-13 on ten near-miss crops, with the nine crops on which the
clicker lost it. The game menu scores as before and is confirmed on more
of its kept crops (the notifier's menu check takes it). The picture costs
less than the edge picture did.

Tried first and dropped (2026-12-21): matching on the gradient itself as
well as on the edge picture and taking the better score. It found that
notice on 12 of 13 frames, at twice the cost, and confirmed one more banner.
A Gaussian high-pass with a floor (a design review's first choice) lost the
dim notices.
"""

import os
import time
from dataclasses import dataclass

import cv2
import numpy as np

TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                             'lie_detector', 'starburst_text_edges.png')
WORK_SCALE = 0.5        # matched on half-size frames
EDGE_MIN = 60           # gradient (0-255) that counts as a letter edge
MIN_SCORE = 0.58        # TM_CCOEFF_NORMED; notice >= 0.69, everything else <= 0.43
CONFIDENT = 0.70        # one check this high is enough
CONFIRM_CHECKS = 2      # otherwise this many in a row
GONE_CHECKS = 3         # misses in a row before it counts as gone
# A notice may be drawn turned. Tilts are degrees clockwise on screen; the
# score falls ~0.05 per 2 degrees off, so 3 degree steps lose at most ~0.04.
TILT_STEP, TILT_MAX = 3, 18
TILTS = tuple(tilt for tilt in range(-TILT_MAX, TILT_MAX + 1, TILT_STEP) if tilt)
TILT_FINE = 2           # degrees either side of a tilt that is being followed
TILTED_PIN = 0.50       # one tilted check this good: look at that tilt again at once
TILTED_MIN = 0.52       # a tilted sighting (its text is dimmer than the upright looks')
TILTED_SURE = 0.55      # ...and at least one of the confirming sightings this good
TILTED_HOLD = 0.49      # a turned notice already confirmed, at its tilt: effects over it must not lose it
PIN_CHECKS = 3          # checks a pinned tilt gets to confirm
PIN_HITS = 2            # ...sightings among them, within SAME_PLACE_PX of each other
SAME_PLACE_PX = 30
SWEEP_PER_FRAME = 3     # other tilts the clicker's tracker tries per frame (all of them in ~5 frames)
# A notice that is known to be on screen (NoticeTracker), below the usual bars:
HOLD_MIN = 0.45         # still the notice this close to where it was last seen ...
HOLD_PX = 40            # ... (px between the two sightings' centres)
HOLD_REACH_PX = 120     # ... and to where it was last seen for sure: frame-to-frame holds must not wander off
TRACK_MIN = 0.35        # after a click that counted: a match this good may be the notice where it jumped to
TRACK_AVOID_PX = 60     # ... not this close to the clicked spot (what stayed there is not it)
TRACK_STEP_PX = 25      # ... each sighting this close to the one before (the notice: 96% under 20 px)
TRACK_S = 0.5           # ... kept up this long
TRACK_FRAMES = 4        # ... over at least this many frames
TRACK_PATH_PX = 12      # ... having moved this far in all (UI text does not move)
TRACK_RISE_PX = 4       # ... and this far up or down (scrolling text moves along x only)
TRACK_GAP_S = 0.25      # ... with no hole longer than this (one frame hidden by an effect does not end it)
TRACK_WINDOW = 1.5      # only the last TRACK_WINDOW x the wanted time counts: old jitter must not add up
TRACK_EXTENT_PX = 80    # ... all of it within this many px across and down (a panning screen moves text more)
# ... and with every one of the notice's text lines there: of each line's template edges this share
# must be found. Notices down to a score of 0.32: 0.25 and more in every line; the COMBO counter and
# the jail's board (one line of text each, 0.37-0.43) have lines with 0.02 or less.
LINE_MIN = 0.15
# The detector's own dim sighting (nothing is known to be there yet, so the bars are higher):
DIM_MIN = 0.45          # an upright match this good ...
DIM_S = 1.0             # ... that keeps its place and drifts like the notice (TRACK_*) for this long
DIM_RISE_PX = 8         # ... moving this far up or down (a banner's row jitters by 2 px; the notice: ~30 px)
DIM_LINES = 0.3         # ... with this share of every text line
# A sighting that confirms the notice, upright or turned, has this share of every text line:
# notices 0.37 and more, a boss banner with a rune message over it 0.21 at most.
CONFIRM_LINES = 0.3
LINE_GAP_ROWS = 2       # template rows without an edge inside one text line
NOTICE_PAD = (90, 90, 90, 60)   # px left, top, right, bottom of the text block: the countdown and the blob
_KERNEL = np.ones((3, 3), np.uint8)
STROKE_CAP = 80                 # a stroke this strong or stronger counts in full (letters 60-180, stripes under 40)
_STROKE_TABLE = np.clip(np.arange(256, dtype=np.float32) * (255.0 / STROKE_CAP), 0, 255).astype(np.uint8)


@dataclass
class Starburst:
    """One sighting: the text block's box (x, y, w, h) in frame px, its centre, the score."""

    score: float
    box: tuple
    centre: tuple
    angle: float = 0.0   # degrees the notice is turned clockwise; the box is then upright around the centre


def edge_map(image):
    """Per-pixel maximum over the B, G, R morphological gradients (letters of any colour)."""
    if image.ndim == 2:
        return cv2.morphologyEx(image, cv2.MORPH_GRADIENT, _KERNEL)
    gradients = [cv2.morphologyEx(image[..., c], cv2.MORPH_GRADIENT, _KERNEL) for c in range(3)]
    return np.maximum(np.maximum(gradients[0], gradients[1]), gradients[2])


_template_cache = {}


def _template():
    """The text-edge template at WORK_SCALE (None if the asset is missing)."""
    if 'small' not in _template_cache:
        full = cv2.imread(TEMPLATE_PATH, cv2.IMREAD_GRAYSCALE)
        small = None
        if full is not None:
            small = cv2.resize(full, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
        _template_cache['full'], _template_cache['small'] = full, small
    return _template_cache['small'], _template_cache['full']


def score_frame(frame):
    """(best score, top-left of the text block in frame px) for the whole frame."""
    small_tpl, _ = _template()
    if small_tpl is None or frame is None or frame.ndim != 3:
        return 0.0, None
    small = cv2.resize(frame, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
    if small.shape[0] < small_tpl.shape[0] or small.shape[1] < small_tpl.shape[1]:
        return 0.0, None
    result = cv2.matchTemplate(stroke_map(small), small_tpl, cv2.TM_CCOEFF_NORMED)
    result[~np.isfinite(result)] = 0
    _, best, _, loc = cv2.minMaxLoc(result)
    return float(best), (round(loc[0] / WORK_SCALE), round(loc[1] / WORK_SCALE))


def stroke_map(image, kernel=_KERNEL):
    """Per pixel, how far any colour channel stands out at stroke width, lighter or darker (0..255, STROKE_CAP = 255).

    Closing minus opening: zero on a colour ramp, whatever its slope, and
    large on something up to two pixels wide (with the 3 x 3 KERNEL; a
    larger one takes wider strokes). The text template is matched on this.
    """
    span = cv2.subtract(cv2.morphologyEx(image, cv2.MORPH_CLOSE, kernel), cv2.morphologyEx(image, cv2.MORPH_OPEN, kernel))
    if span.ndim == 3:
        blue, green, red = cv2.split(span)
        span = cv2.max(cv2.max(blue, green), red)
    return cv2.LUT(span, _STROKE_TABLE)


def _line_bands():
    """Row ranges (half-scale template rows) of the template's text lines."""
    if 'bands' not in _template_cache:
        small, _ = _template()
        bands = []
        if small is not None:
            for row in np.nonzero((small > 0).any(axis=1))[0]:
                if bands and row - bands[-1][1] <= LINE_GAP_ROWS:
                    bands[-1][1] = int(row) + 1
                else:
                    bands.append([int(row), int(row) + 1])
        _template_cache['bands'] = [tuple(band) for band in bands]
    return _template_cache['bands']


def lines_present(frame, found):
    """The smallest share, over the notice's text lines, of a line's template edges present at FOUND.

    A match of part of the text (one line of some other text) has lines
    with nothing; the notice has something of every line, also when its
    score is low. 0.0 when it cannot be measured.
    """
    small_tpl, _ = _template()
    if small_tpl is None or frame is None or found is None:
        return 0.0
    centre = np.array([found.centre[0], found.centre[1], 1.0])
    if found.angle:
        frame, back = _turned_back(frame, found.angle)
        centre = np.append(cv2.invertAffineTransform(back) @ centre, 1.0)
    small = cv2.resize(frame, None, fx=WORK_SCALE, fy=WORK_SCALE, interpolation=cv2.INTER_AREA)
    edges = cv2.dilate((edge_map(small) > EDGE_MIN).astype(np.uint8), _KERNEL)
    height, width = small_tpl.shape
    x = round(float(centre[0]) * WORK_SCALE - width / 2)
    y = round(float(centre[1]) * WORK_SCALE - height / 2)
    box = edges[max(0, y):y + height, max(0, x):x + width]
    if x < 0 or y < 0 or box.shape != small_tpl.shape:
        return 0.0
    shares = [float(box[top:bottom][small_tpl[top:bottom] > 0].mean()) for top, bottom in _line_bands()]
    return min(shares) if shares else 0.0


def best_match(frame, tilt=0.0):
    """Where FRAME looks most like the notice, whatever the score (None if nothing can be matched).

    TILT: degrees clockwise the notice is taken to be turned. The frame is
    turned back by as much first; the sighting's centre is in FRAME's px.
    """
    if not tilt:
        score, top_left = score_frame(frame)
        return None if top_left is None else _sighting(score, top_left)
    if frame is None or frame.ndim != 3:
        return None
    turned, back = _turned_back(frame, tilt)
    score, top_left = score_frame(turned)
    return None if top_left is None else _sighting(score, top_left, tilt, back)


def _turned_back(frame, tilt):
    """(FRAME turned so a notice tilted TILT degrees clockwise stands upright, the matrix back to FRAME's px).

    The full-size colour frame is turned, before any edge is taken: turning
    the half-size frame or the template scored the same notice 0.1 lower.
    The border repeats the frame's edge pixels, so it adds no edges of its own.
    """
    height, width = frame.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), tilt, 1.0)   # counter-clockwise by TILT
    turned = cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    return turned, cv2.invertAffineTransform(matrix)


def min_score(tilt):
    """The score a sighting at TILT needs to count as the notice."""
    return TILTED_MIN if tilt else MIN_SCORE


def is_notice(found):
    """True when the match FOUND (or None) scores as the notice at its tilt."""
    return found is not None and found.score >= min_score(found.angle)


def still_notice(found):
    """is_notice for a notice already confirmed at this tilt: a turned one holds from TILTED_HOLD."""
    if found is None:
        return False
    return found.score >= (TILTED_HOLD if found.angle else MIN_SCORE)


def has_every_line(frame, found):
    """True when the match FOUND in FRAME shows enough of each of the notice's text lines to confirm it."""
    return lines_present(frame, found) >= CONFIRM_LINES


def same_place(a, b):
    """True when two sightings' centres are within SAME_PLACE_PX of each other."""
    return abs(a.centre[0] - b.centre[0]) <= SAME_PLACE_PX and abs(a.centre[1] - b.centre[1]) <= SAME_PLACE_PX


def best_of(frame, tilts):
    """The match over TILTS that clears its bar by the most (or falls short by the least); None if none."""
    best = None
    for tilt in tilts:
        found = best_match(frame, tilt)
        if found is None:
            continue
        if best is None or found.score - min_score(found.angle) > best.score - min_score(best.angle):
            best = found
    return best


def tilts_near(tilt):
    """The tilts to check for a notice last seen at TILT: itself, and TILT_FINE either side when turned."""
    if not tilt:
        return (0.0,)
    return (tilt, tilt - TILT_FINE, tilt + TILT_FINE)


def find_starburst(frame, min_score=MIN_SCORE):
    """The notice in FRAME, or None. Its centre is the click target (inside the clickable box)."""
    best = best_match(frame)
    if best is None or best.score < min_score:
        return None
    return best


def notice_crop(frame, box):
    """(copy of FRAME around the text block BOX with NOTICE_PAD, its top-left in frame px)."""
    x, y, w, h = box
    left, top, right, bottom = NOTICE_PAD
    x0, y0 = max(0, x - left), max(0, y - top)
    return frame[y0:y + h + bottom, x0:x + w + right].copy(), (x0, y0)


def _distance(a, b):
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def _better(a, b):
    """The higher scoring of two matches (either may be None)."""
    if a is None or (b is not None and b.score > a.score):
        return b
    return a


def _extended(track, found, now, score_min, span):
    """TRACK [(time, sighting)] with FOUND at NOW added, if FOUND goes on from it; the track to keep.

    A match under SCORE_MIN, or one too far from the track's last place, is
    left out: the track goes on if the next one fits again within
    TRACK_GAP_S, and starts anew (from FOUND, if it is good enough) after
    that. Sightings older than TRACK_WINDOW x SPAN are dropped.
    """
    good = found is not None and found.score >= score_min
    if track and now - track[-1][0] > TRACK_GAP_S:
        track = []
    if good and (not track or _distance(found.centre, track[-1][1].centre) <= TRACK_STEP_PX):
        track = track + [(now, found)]
    return [(at, sighting) for at, sighting in track if now - at <= TRACK_WINDOW * span]


def _drifts_like_the_notice(track, span=TRACK_S, rise_min=TRACK_RISE_PX):
    """True for a run of sightings [(time, sighting)] of SPAN seconds that wandered as the notice does.

    It moved, and not only sideways (UI text does not move, a banner
    scrolls along x), but stayed within TRACK_EXTENT_PX (text on a panning
    screen, or damage numbers floating up, travel further).
    """
    if len(track) < TRACK_FRAMES or track[-1][0] - track[0][0] < span:
        return False
    centres = [sighting.centre for _time, sighting in track]
    path = sum(_distance(a, b) for a, b in zip(centres, centres[1:], strict=False))
    width = max(x for x, _y in centres) - min(x for x, _y in centres)
    rise = max(y for _x, y in centres) - min(y for _x, y in centres)
    return path >= TRACK_PATH_PX and rise_min <= rise <= TRACK_EXTENT_PX and width <= TRACK_EXTENT_PX


def _sighting(score, top_left, tilt=0.0, back=None):
    """The Starburst for a match at TOP_LEFT; BACK maps a turned frame's px to the real frame's."""
    _, full_tpl = _template()
    assert full_tpl is not None   # score_frame only returns a location when the template loaded
    h, w = full_tpl.shape[:2]
    x, y = top_left
    if back is None:
        return Starburst(score=score, box=(x, y, w, h), centre=(x + w // 2, y + h // 2))
    centre_x, centre_y = back @ np.array([x + w / 2, y + h / 2, 1.0])
    centre = (round(float(centre_x)), round(float(centre_y)))
    return Starburst(score=score, box=(centre[0] - w // 2, centre[1] - h // 2, w, h), centre=centre,
                     angle=float(tilt))


class _Pin:
    """A tilt that scored like a notice once, while it is looked at again."""

    def __init__(self, first):
        self.tilt = first.angle
        self.first = first      # the sighting that pinned it: where the next one must be
        self.hits = []          # sightings since, each near the one before
        self.checks = 0
        self.confirmed = False
        self.misses = 0         # in a row, once confirmed


class StarburstDetector:
    """Debounced: present after one CONFIDENT check or CONFIRM_CHECKS in a row; gone after GONE_CHECKS.

    Every update checks the upright notice, and one tilt of TILTS in turn
    (a full round takes len(TILTS) updates). A tilt that scores TILTED_PIN
    is pinned: the next PIN_CHECKS updates look at it (and TILT_FINE either
    side) instead, and PIN_HITS sightings at one place, one of them
    TILTED_SURE, confirm a turned notice. A confirmed one is then followed
    at its tilt until it has been missed GONE_CHECKS times.
    """

    def __init__(self, clock=time.perf_counter):
        self.last = None        # the latest Starburst seen
        self.best = None        # the latest check's best upright match, whatever its score
        self.best_tilted = None   # ...and its best turned match
        self.last_score = 0.0
        self._streak = 0
        self._next_tilt = 0     # index into TILTS
        self._pin = None
        self._clock = clock
        self._dim = []          # [(time, sighting)] of an upright match under the bar that keeps its place

    def reset(self):
        """Forget what was seen so far (what looked like a notice turned out to be something else)."""
        self._streak = 0
        self._pin = None
        self._dim = []

    def update(self, frame):
        """True once the notice is confirmed on screen (``last`` is then the sighting)."""
        if self._upright(frame):
            self._dim = []
            return True
        if self._dimly(frame):
            return True
        return self._tilted(frame)

    def _dimly(self, frame):
        """True while an upright match under the bar has behaved like the notice for the last DIM_S.

        Judged anew on every frame from the last TRACK_WINDOW x DIM_S only:
        what stops wandering, or loses a text line, stops being the notice.
        """
        found = self.best
        self._dim = _extended(self._dim, found, self._clock(), DIM_MIN, DIM_S)
        if not self._dim or self._dim[-1][1] is not found:
            return False
        if not _drifts_like_the_notice(self._dim, DIM_S, DIM_RISE_PX):
            return False
        if lines_present(frame, found) < DIM_LINES:
            return False
        self.last = found
        return True

    def _upright(self, frame):
        score, top_left = score_frame(frame)
        self.last_score = score
        self.best = None if top_left is None else _sighting(score, top_left)
        if top_left is None or score < MIN_SCORE or not has_every_line(frame, self.best):
            self._streak = 0
            return False
        self.last = self.best
        self._streak += 1
        return score >= CONFIDENT or self._streak >= CONFIRM_CHECKS

    def _tilted(self, frame):
        if self._pin is None:
            self._scan(frame)
            return False
        pin = self._pin
        found = best_of(frame, tilts_near(pin.tilt))
        self.best_tilted = found
        if pin.confirmed:
            return self._follow(pin, found)
        return self._confirm(pin, found, frame)

    def _scan(self, frame):
        """One tilt of the round; pins it when it scores like a notice."""
        tilt = TILTS[self._next_tilt]
        self._next_tilt = (self._next_tilt + 1) % len(TILTS)
        found = best_match(frame, tilt)
        self.best_tilted = found
        if found is not None and found.score >= TILTED_PIN:
            self._pin = _Pin(found)

    def _confirm(self, pin, found, frame):
        pin.checks += 1
        near = is_notice(found) and same_place(found, pin.hits[-1] if pin.hits else pin.first)
        if near and has_every_line(frame, found):
            pin.hits.append(found)
        if len(pin.hits) >= PIN_HITS and max(hit.score for hit in pin.hits) >= TILTED_SURE:
            pin.confirmed = True
            pin.tilt = pin.hits[-1].angle
            self.last = pin.hits[-1]
            return True
        if pin.checks >= PIN_CHECKS:
            self._pin = None
        return False

    def _follow(self, pin, found):
        if still_notice(found):
            pin.misses = 0
            pin.tilt = found.angle
            self.last = found
            return True
        pin.misses += 1
        if pin.misses >= GONE_CHECKS:
            self._pin = None
        return False


class NoticeTracker:
    """Follows one notice through its jumps for the clicker: its own tilt first, any other after.

    A notice at the known tilt counts at once (a turned one from
    TILTED_HOLD: it was confirmed). At another tilt (it may be redrawn
    turned after a click) it counts on its second frame in a row at the
    same place: one frame of something else never draws a click. The
    other tilts are tried SWEEP_PER_FRAME a frame, in turn: turning the
    frame for all of them on every frame took 0.1 s and more, and that
    on every frame of the second the clicker waits to call a notice gone.

    The notice is known to be on screen, so it is also followed under the
    usual bars (see the module text): from HOLD_MIN near where it was last
    seen, and, after a click (``clicked``: it jumps when the click
    registers), by a match from TRACK_MIN away from the clicked spot that
    keeps its place for TRACK_S and drifts as the notice does. A notice
    found that way is held from TRACK_MIN.
    """

    def __init__(self, tilt=0.0, seen=None):
        self.tilt = tilt
        self._other = None      # a sighting at another tilt, waiting for its second frame
        self._next = 0          # where the sweep of the other tilts goes on
        self._last = seen       # the notice as last seen (SEEN: by the detector): a lower score counts there
        self._anchor = None if seen is None else seen.centre   # where it was last seen for sure
        self._hold_min = HOLD_MIN
        self._avoid = None      # the spot of the last click: a low match is followed away from it only
        self._track = []        # [(time, sighting)] of a low match that may be the notice after its jump

    def clicked(self, spot):
        """A click was made at SPOT (frame px): the notice may jump away from there now."""
        self._avoid, self._track = tuple(spot), []

    def jumped(self):
        """The notice has left the clicked spot: it is not held there any more."""
        self._last, self._hold_min = None, HOLD_MIN

    def find(self, frame, now=None):
        """(best match or None, whether it is the notice) for FRAME; NOW (s) times a low-score track."""
        near = tilts_near(self.tilt)
        found = best_of(frame, near)
        if still_notice(found):
            return self._sure(found, HOLD_MIN), True
        if self._held(found):
            return self._seen(found), True
        best, candidate = found, found
        if self._other is not None:
            again = self._second_look(frame)
            if again is not None:
                return self._sure(again, HOLD_MIN), True
        else:
            other = best_of(frame, self._sweep(near))
            candidate = _better(found, other)
            if is_notice(other):
                self._other, best = other, other
        # the low track goes on through a look at another tilt: two frames without it and the
        # drifting notice would be a step too far from where the track left it
        if self._avoid is not None and now is not None:
            tracked = self._follow(candidate, now, frame)
            if tracked is not None:
                return self._sure(tracked, TRACK_MIN), True
        return best, False

    def _sure(self, found, hold_min):
        """FOUND is the notice beyond doubt (its score, a second look or a track): holds start here."""
        self._anchor, self._hold_min = found.centre, hold_min
        return self._seen(found)

    def _seen(self, found):
        """FOUND is the notice: remember its tilt and where it is."""
        self.tilt, self._other = found.angle, None
        self._last, self._track = found, []
        return found

    def _held(self, found):
        """True when FOUND, under its bar, is where the notice was last seen (and not far from the anchor)."""
        if found is None or self._last is None or found.score < self._hold_min:
            return False
        if _distance(found.centre, self._anchor) > HOLD_REACH_PX:
            return False
        return _distance(found.centre, self._last.centre) <= HOLD_PX

    def _follow(self, found, now, frame):
        """FOUND once it has kept its place and drifted like the notice since the jump, else None."""
        if found is not None and _distance(found.centre, self._avoid) < TRACK_AVOID_PX:
            found = None                     # what stayed at the clicked spot is not it
        self._track = _extended(self._track, found, now, TRACK_MIN, TRACK_S)
        if not self._track or self._track[-1][1] is not found:
            return None
        if not _drifts_like_the_notice(self._track):
            return None
        if lines_present(frame, found) < LINE_MIN:
            self._track = []                 # part of some other text (the COMBO counter wobbles too)
            return None
        return found

    def _second_look(self, frame):
        """The frame after a sighting at another tilt: that sighting again if it is still there, else None."""
        first, self._other = self._other, None
        again = best_of(frame, tilts_near(first.angle))
        if is_notice(again) and same_place(again, first):
            return again
        return None

    def _sweep(self, near):
        """The next SWEEP_PER_FRAME tilts other than NEAR."""
        others = [tilt for tilt in (0.0, *TILTS) if tilt not in near]
        start = self._next % len(others)
        self._next = start + SWEEP_PER_FRAME
        return (others + others)[start:start + SWEEP_PER_FRAME]


# --- src/detection/starburst_text.py -------------------------------------------------------------

"""Is the text at a starburst sighting the Lie Detector notice's own?

The detector (starburst.py) finds four lines of text at the notice's line
pitch. The game menu is four lines of text at that pitch too and scores
0.61-0.64 where the weakest recorded notice scores 0.62, so a score cannot
tell them apart; the menu has its own check (the notifier's), a banner had
none until it was seen.

Hand-made checks of the wording were measured on 2026-12-21 and do not
separate the two: every word matched at its place, the whole block against
a clean cut of the text, the letter spacing of each line, the quiet beside
the short second line. In each, the menu scores in the middle of the
notices' range (a dim or turned notice is a worse copy of the text than
crisp menu labels are a bad one).

What does separate them is weighing every pixel by what it says about the
question: a weight picture, learned. The sighting's text block is cut out
upright at full size, turned into a stroke picture (strokes of 2-3 px), halved,
brought to zero mean and length one, and multiplied with the weights.

The weights are a ridge regression on 465 cut-outs of the eleven recorded
notices (+1) and 446 of other text that the detector scored 0.45 or more
(the menu, banners, chat, the buff bar: -1). Scored on what the weights
were not fitted on, one notice left out at a time with a fifth of the days
of other text:
- notices 0.12 to 1.3 (median 0.97); the one lost on rainbow stripes, left
  out whole, 0.86 and more;
- other text that reaches the detector's bars (80 cut-outs): -0.78 at the
  median, one over 0 (a menu crop at 0.03);
- a notice that is in no set at all (Maple2 2026-12-09, thirteen kept
  frames): 0.86 to 1.11.
It says nothing about a place the detector itself rates low: frames without
a notice reach 0.6 at matches of 0.3. It is a second look at a sighting,
never a search.

Fitted by bubut/datasets/starburst_text/train.py, which uses this module's
own cut-out and features, so the two cannot drift apart.
"""

# reference: the future import is at the top of this file

import os

import cv2
import numpy as np

from src.common.local_settings import local_settings
# reference: stroke_map is the one defined above (from src.detection.starburst import stroke_map)

WEIGHTS_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                            'lie_detector', 'starburst_text_weights.npy')
BLOCK_W, BLOCK_H = 168, 144          # the text block: the size of the detector's template
PAD = 14                             # px kept round the block in the cut-out
RIM = 6                              # px of the cut-out's rim left out (the stroke picture's own border)
SCALE = 0.5                          # the stroke picture is halved before it is weighed
TURNS = (-1.5, 0.0, 1.5)             # degrees tried round the sighting's tilt, which is known to 2-3 degrees
STROKE_KERNEL = np.ones((5, 5), np.uint8)    # at full size a letter's stroke is 2-3 px wide
# A sighting under this is not the notice's text. Held-out notices: 0.12 and more; other text: -0.78
# at the median. Low on purpose: a notice refused is a jail, other text let through costs a second.
TEXT_MIN = -0.3
SETTING = 'lie_detector.text_check'  # true: a confirmed sighting under TEXT_MIN is ignored
CHECK_DEFAULT = False                # until it has been watched live, the score is only recorded

_cache = {}


def cutout(frame, found, turn=0.0):
    """The sighting's text block upright, PAD px round it (BGR); TURN degrees are added to its tilt."""
    centre_x, centre_y = float(found.centre[0]), float(found.centre[1])
    width, height = BLOCK_W + 2 * PAD, BLOCK_H + 2 * PAD
    matrix = cv2.getRotationMatrix2D((centre_x, centre_y), found.angle + turn, 1.0)
    matrix[0, 2] += width / 2 - centre_x
    matrix[1, 2] += height / 2 - centre_y
    return cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def features(cut):
    """A cut-out as the weights take it: its stroke picture, halved, zero mean, length one (float32 vector)."""
    picture = stroke_map(cut, STROKE_KERNEL)[RIM:-RIM, RIM:-RIM]
    small = cv2.resize(picture, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    small -= small.mean()
    return small / (float(np.linalg.norm(small)) + 1e-6)


def text_score(frame, found):
    """How much the text at FOUND is the notice's own: about +1 for the notice, -1 for other text.

    None when it cannot be told (no weights, no frame, no sighting).
    """
    weights = _weights()
    if weights is None or frame is None or found is None or frame.ndim != 3:
        return None
    return max(float(features(cutout(frame, found, turn)) @ weights) for turn in TURNS)


def is_other_text(score):
    """True when SCORE says the sighting is not the notice's text (None, not told, never does)."""
    return score is not None and score < TEXT_MIN


def check_refuses():
    """True when a sighting whose text is not the notice's is to be ignored (the setting)."""
    return bool(local_settings.get(SETTING, CHECK_DEFAULT))


def _weights():
    """The weight vector (None if the asset is missing or not of this module's size)."""
    if 'weights' not in _cache:
        _cache['weights'] = _read_weights()
    return _cache['weights']


def _read_weights():
    if not os.path.isfile(WEIGHTS_PATH):
        return None
    weights = np.load(WEIGHTS_PATH).astype(np.float32).ravel()
    rows = round((BLOCK_H + 2 * PAD - 2 * RIM) * SCALE)
    columns = round((BLOCK_W + 2 * PAD - 2 * RIM) * SCALE)
    if weights.size != rows * columns:
        print(f"[Starburst] text weights have {weights.size} values, {rows * columns} wanted: not used")
        return None
    return weights
