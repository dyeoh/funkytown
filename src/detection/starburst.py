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
"""

import os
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
NOTICE_PAD = (90, 90, 90, 60)   # px left, top, right, bottom of the text block: the countdown and the blob
_KERNEL = np.ones((3, 3), np.uint8)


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
    edges = (edge_map(small) > EDGE_MIN).astype(np.uint8) * 255
    result = cv2.matchTemplate(edges, small_tpl, cv2.TM_CCOEFF_NORMED)
    result[~np.isfinite(result)] = 0
    _, best, _, loc = cv2.minMaxLoc(result)
    return float(best), (round(loc[0] / WORK_SCALE), round(loc[1] / WORK_SCALE))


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

    def __init__(self):
        self.last = None        # the latest Starburst seen
        self.best = None        # the latest check's best upright match, whatever its score
        self.best_tilted = None   # ...and its best turned match
        self.last_score = 0.0
        self._streak = 0
        self._next_tilt = 0     # index into TILTS
        self._pin = None

    def reset(self):
        """Forget what was seen so far (what looked like a notice turned out to be something else)."""
        self._streak = 0
        self._pin = None

    def update(self, frame):
        """True once the notice is confirmed on screen (``last`` is then the sighting)."""
        if self._upright(frame):
            return True
        return self._tilted(frame)

    def _upright(self, frame):
        score, top_left = score_frame(frame)
        self.last_score = score
        self.best = None if top_left is None else _sighting(score, top_left)
        if top_left is None or score < MIN_SCORE:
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
        return self._confirm(pin, found)

    def _scan(self, frame):
        """One tilt of the round; pins it when it scores like a notice."""
        tilt = TILTS[self._next_tilt]
        self._next_tilt = (self._next_tilt + 1) % len(TILTS)
        found = best_match(frame, tilt)
        self.best_tilted = found
        if found is not None and found.score >= TILTED_PIN:
            self._pin = _Pin(found)

    def _confirm(self, pin, found):
        pin.checks += 1
        if is_notice(found) and same_place(found, pin.hits[-1] if pin.hits else pin.first):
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
    """

    def __init__(self, tilt=0.0):
        self.tilt = tilt
        self._other = None      # a sighting at another tilt, waiting for its second frame
        self._next = 0          # where the sweep of the other tilts goes on

    def find(self, frame):
        """(best match or None, whether it is the notice) for FRAME."""
        near = tilts_near(self.tilt)
        found = best_of(frame, near)
        if still_notice(found):
            self.tilt, self._other = found.angle, None
            return found, True
        if self._other is not None:
            return self._second_look(frame, found)
        other = best_of(frame, self._sweep(near))
        if is_notice(other):
            self._other = other
            return other, False
        return found, False

    def _second_look(self, frame, found):
        """The frame after a sighting at another tilt: it is the notice if it is there again."""
        first, self._other = self._other, None
        again = best_of(frame, tilts_near(first.angle))
        if is_notice(again) and same_place(again, first):
            self.tilt = again.angle
            return again, True
        return found, False

    def _sweep(self, near):
        """The next SWEEP_PER_FRAME tilts other than NEAR."""
        others = [tilt for tilt in (0.0, *TILTS) if tilt not in near]
        start = self._next % len(others)
        self._next = start + SWEEP_PER_FRAME
        return (others + others)[start:start + SWEEP_PER_FRAME]
