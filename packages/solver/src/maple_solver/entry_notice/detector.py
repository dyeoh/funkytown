"""Says when the entry notice is on screen: a sighting confirmed over checks, upright, dim or turned.

Every update checks the upright notice, and one tilt of ``TILTS`` in turn (a full round takes
``len(TILTS)`` updates).

* **Upright:** present after one ``CONFIDENT`` check or ``CONFIRM_CHECKS`` in a row, each with
  something of every text line (``CONFIRM_LINES``: a boss banner, Maple 2026-12-18, had two of
  four).
* **Dim** (Maple2, 2026-12-13, jailed): that notice had been up for 36 s before it was
  confirmed at all: the near misses kept every 2 s show it from its countdown's 57 on, at
  0.48-0.56, under the bar every time. What it had, and nothing else that scores so does: it
  stayed at one place, wandering a few px in both directions, with something of each of its
  four text lines. So such a dim match confirms the notice too (``DIM_*``). Of the 100 near
  misses kept on both VMs over three days (lossless crops, 0.46-0.61), 58 were on a fixed row of
  the screen (scrolling banners: they move along x only), 11 were the game menu (it does not
  move), 21 were notices (0.45-1.0 of every line) and the other 10 had 0.19 or less of some line.
* **Turned:** a tilt that scores ``TILTED_PIN`` is pinned: the next ``PIN_CHECKS`` updates look
  at it (and ``TILT_FINE`` either side) instead, and ``PIN_HITS`` sightings at one place, one of
  them ``TILTED_SURE``, confirm a turned notice. A confirmed one is then followed at its tilt
  until it has been missed ``GONE_CHECKS`` times.
"""

from __future__ import annotations

from maple_core.timing import Clock

from .matching import (
    MIN_SCORE,
    TILTS,
    NoticeLook,
    Sighting,
    best_of,
    has_every_line,
    is_notice,
    same_place,
    still_notice,
    tilts_near,
)
from .strokes import Picture
from .track import Track, drifts_like_the_notice, extended

CONFIDENT = 0.70  # one check this high is enough
CONFIRM_CHECKS = 2  # otherwise this many in a row
GONE_CHECKS = 3  # misses in a row before it counts as gone
TILTED_PIN = 0.50  # one tilted check this good: look at that tilt again at once
TILTED_SURE = 0.55  # a tilted sighting (TILTED_MIN) and at least one of the confirming sightings this good
PIN_CHECKS = 3  # checks a pinned tilt gets to confirm
PIN_HITS = 2  # sightings among them, within SAME_PLACE_PX of each other
# The detector's own dim sighting (nothing is known to be there yet, so the bars are higher):
DIM_MIN = 0.45  # an upright match this good ...
DIM_S = 1.0  # ... that keeps its place and drifts like the notice (track.TRACK_*) for this long
DIM_RISE_PX = 8  # ... moving this far up or down (a banner's row jitters by 2 px; the notice: ~30 px)
DIM_LINES = 0.3  # ... with this share of every text line


class _Pin:
    """A tilt that scored like a notice once, while it is looked at again."""

    def __init__(self, first: Sighting) -> None:
        self.tilt = first.angle
        self.first = first  # the sighting that pinned it: where the next one must be
        self.hits: list[Sighting] = []  # sightings since, each near the one before
        self.checks = 0
        self.confirmed = False
        self.misses = 0  # in a row, once confirmed


class NoticeDetector:
    """Debounced: present after one ``CONFIDENT`` check or ``CONFIRM_CHECKS`` in a row; gone after ``GONE_CHECKS``.

    ``look`` scores frames (a ``matching.NoticeMatcher``); ``clock`` times the dim sighting's
    second. ``last`` is the latest sighting taken for the notice; ``best`` and ``best_tilted``
    the latest check's best upright and turned matches, whatever their score.
    """

    def __init__(self, look: NoticeLook, clock: Clock) -> None:
        self.last: Sighting | None = None  # the latest sighting seen
        self.best: Sighting | None = None  # the latest check's best upright match, whatever its score
        self.best_tilted: Sighting | None = None  # ... and its best turned match
        self.last_score = 0.0
        self._streak = 0
        self._next_tilt = 0  # index into TILTS
        self._pin: _Pin | None = None
        self._look = look
        self._timer = clock
        self._dim: Track = []  # an upright match under the bar that keeps its place

    def reset(self) -> None:
        """Forget what was seen so far (what looked like a notice turned out to be something else)."""
        self._streak = 0
        self._pin = None
        self._dim = []

    def update(self, frame: Picture | None) -> bool:
        """True once the notice is confirmed on screen (``last`` is then the sighting)."""
        if self._upright(frame):
            self._dim = []
            return True
        if self._dimly(frame):
            return True
        return self._tilted(frame)

    def _dimly(self, frame: Picture | None) -> bool:
        """True while an upright match under the bar has behaved like the notice for the last ``DIM_S``.

        Judged anew on every frame from the last ``TRACK_WINDOW`` x ``DIM_S`` only: what stops
        wandering, or loses a text line, stops being the notice.
        """
        found = self.best
        self._dim = extended(self._dim, found, self._timer.now(), DIM_MIN, DIM_S)
        if not self._dim or self._dim[-1][1] is not found:
            return False
        if not drifts_like_the_notice(self._dim, DIM_S, DIM_RISE_PX):
            return False
        if self._look.lines_present(frame, found) < DIM_LINES:
            return False
        self.last = found
        return True

    def _upright(self, frame: Picture | None) -> bool:
        score, top_left = self._look.score_frame(frame)
        self.last_score = score
        self.best = None if top_left is None else self._look.sighting(score, top_left)
        if top_left is None or score < MIN_SCORE or not has_every_line(self._look, frame, self.best):
            self._streak = 0
            return False
        self.last = self.best
        self._streak += 1
        return score >= CONFIDENT or self._streak >= CONFIRM_CHECKS

    def _tilted(self, frame: Picture | None) -> bool:
        if self._pin is None:
            self._scan(frame)
            return False
        pin = self._pin
        found = best_of(self._look, frame, tilts_near(pin.tilt))
        self.best_tilted = found
        if pin.confirmed:
            return self._follow(pin, found)
        return self._confirm(pin, found, frame)

    def _scan(self, frame: Picture | None) -> None:
        """One tilt of the round; pins it when it scores like a notice."""
        tilt = TILTS[self._next_tilt]
        self._next_tilt = (self._next_tilt + 1) % len(TILTS)
        found = self._look.best_match(frame, tilt)
        self.best_tilted = found
        if found is not None and found.score >= TILTED_PIN:
            self._pin = _Pin(found)

    def _confirm(self, pin: _Pin, found: Sighting | None, frame: Picture | None) -> bool:
        pin.checks += 1
        near = is_notice(found) and found is not None and same_place(found, pin.hits[-1] if pin.hits else pin.first)
        if found is not None and near and has_every_line(self._look, frame, found):
            pin.hits.append(found)
        if len(pin.hits) >= PIN_HITS and max(hit.score for hit in pin.hits) >= TILTED_SURE:
            pin.confirmed = True
            pin.tilt = pin.hits[-1].angle
            self.last = pin.hits[-1]
            return True
        if pin.checks >= PIN_CHECKS:
            self._pin = None
        return False

    def _follow(self, pin: _Pin, found: Sighting | None) -> bool:
        if still_notice(found) and found is not None:
            pin.misses = 0
            pin.tilt = found.angle
            self.last = found
            return True
        pin.misses += 1
        if pin.misses >= GONE_CHECKS:
            self._pin = None
        return False
