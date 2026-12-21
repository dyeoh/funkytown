"""Follows one entry notice through its jumps, for the clicker: its own tilt first, any other after.

A notice at the known tilt counts at once (a turned one from ``TILTED_HOLD``: it was
confirmed). At another tilt (it may be redrawn turned after a click) it counts on its second
frame in a row at the same place: one frame of something else never draws a click. The other
tilts are tried ``SWEEP_PER_FRAME`` a frame, in turn: turning the frame for all of them on every
frame took 0.1 s and more, and that on every frame of the second the clicker waits to call a
notice gone.

The notice is known to be on screen, so it is also followed under the usual bars (see
``track``): from ``HOLD_MIN`` near where it was last seen, and, after a click (``clicked``: it
jumps when the click registers), by a match from ``TRACK_MIN`` away from the clicked spot that
keeps its place for ``TRACK_S`` and drifts as the notice does, with every one of its text lines
there (``LINE_MIN``). A notice found that way is held from ``TRACK_MIN``.
"""

from __future__ import annotations

from collections.abc import Sequence

from .matching import (
    TILTS,
    UPRIGHT,
    NoticeLook,
    Point,
    Sighting,
    best_of,
    is_notice,
    same_place,
    still_notice,
    tilts_near,
)
from .strokes import Picture
from .track import TRACK_S, Track, better, distance, drifts_like_the_notice, extended

SWEEP_PER_FRAME = 3  # other tilts the tracker tries per frame (all of them in ~5 frames)
HOLD_MIN = 0.45  # still the notice this close to where it was last seen ...
HOLD_PX = 40  # ... (px between the two sightings' centres)
HOLD_REACH_PX = 120  # ... and to where it was last seen for sure: frame-to-frame holds must not wander off
TRACK_MIN = 0.35  # after a click that counted: a match this good may be the notice where it jumped to
TRACK_AVOID_PX = 60  # ... not this close to the clicked spot (what stayed there is not it)
# ... and with every one of the notice's text lines there: of each line's template edges this share
# must be found. Notices down to a score of 0.32: 0.25 and more in every line; the COMBO counter and
# the jail's board (one line of text each, 0.37-0.43) have lines with 0.02 or less.
LINE_MIN = 0.15


class NoticeTracker:
    """One notice, followed frame by frame (see the module text).

    ``look`` scores frames (a ``matching.NoticeMatcher``); ``tilt``: degrees clockwise the
    notice was confirmed at; ``seen``: that sighting (a lower score counts near it).
    """

    def __init__(self, look: NoticeLook, tilt: float = UPRIGHT, seen: Sighting | None = None) -> None:
        self.tilt = tilt
        self._look = look
        self._other: Sighting | None = None  # a sighting at another tilt, waiting for its second frame
        self._next = 0  # where the sweep of the other tilts goes on
        self._last = seen  # the notice as last seen (seen: by the detector): a lower score counts there
        self._anchor: Point | None = None if seen is None else seen.centre  # where it was last seen for sure
        self._hold_min = HOLD_MIN
        # the spot of the last click (as given, a tuple): a low match is followed away from it only
        self._avoid: tuple[int, ...] | None = None
        self._track: Track = []  # a low match that may be the notice after its jump

    def clicked(self, spot: Sequence[int]) -> None:
        """A click was made at ``spot`` (frame px): the notice may jump away from there now."""
        self._avoid, self._track = tuple(spot), []

    def jumped(self) -> None:
        """The notice has left the clicked spot: it is not held there any more."""
        self._last, self._hold_min = None, HOLD_MIN

    def find(self, frame: Picture | None, now: float | None = None) -> tuple[Sighting | None, bool]:
        """(best match or None, whether it is the notice) for ``frame``; ``now`` (s) times a low-score track."""
        near = tilts_near(self.tilt)
        found = best_of(self._look, frame, near)
        if still_notice(found) and found is not None:
            return self._sure(found, HOLD_MIN), True
        if self._held(found) and found is not None:
            return self._seen(found), True
        best, candidate = found, found
        if self._other is not None:
            again = self._second_look(frame)
            if again is not None:
                return self._sure(again, HOLD_MIN), True
        else:
            other = best_of(self._look, frame, self._sweep(near))
            candidate = better(found, other)
            if is_notice(other):
                self._other, best = other, other
        # the low track goes on through a look at another tilt: two frames without it and the
        # drifting notice would be a step too far from where the track left it
        if self._avoid is not None and now is not None:
            tracked = self._follow(candidate, now, frame)
            if tracked is not None:
                return self._sure(tracked, TRACK_MIN), True
        return best, False

    def _sure(self, found: Sighting, hold_min: float) -> Sighting:
        """``found`` is the notice beyond doubt (its score, a second look or a track): holds start here."""
        self._anchor, self._hold_min = found.centre, hold_min
        return self._seen(found)

    def _seen(self, found: Sighting) -> Sighting:
        """``found`` is the notice: remember its tilt and where it is."""
        self.tilt, self._other = found.angle, None
        self._last, self._track = found, []
        return found

    def _held(self, found: Sighting | None) -> bool:
        """True when ``found``, under its bar, is where the notice was last seen (and not far from the anchor)."""
        if found is None or self._last is None or found.score < self._hold_min:
            return False
        if self._anchor is None or distance(found.centre, self._anchor) > HOLD_REACH_PX:
            return False
        return distance(found.centre, self._last.centre) <= HOLD_PX

    def _follow(self, found: Sighting | None, now: float, frame: Picture | None) -> Sighting | None:
        """``found`` once it has kept its place and drifted like the notice since the jump, else None."""
        if found is not None and self._avoid is not None and distance(found.centre, self._avoid) < TRACK_AVOID_PX:
            found = None  # what stayed at the clicked spot is not it
        self._track = extended(self._track, found, now, TRACK_MIN, TRACK_S)
        if not self._track or self._track[-1][1] is not found:
            return None
        if not drifts_like_the_notice(self._track):
            return None
        if self._look.lines_present(frame, found) < LINE_MIN:
            self._track = []  # part of some other text (the COMBO counter wobbles too)
            return None
        return found

    def _second_look(self, frame: Picture | None) -> Sighting | None:
        """The frame after a sighting at another tilt: that sighting again if it is still there, else None."""
        first, self._other = self._other, None
        if first is None:
            return None
        again = best_of(self._look, frame, tilts_near(first.angle))
        if again is not None and is_notice(again) and same_place(again, first):
            return again
        return None

    def _sweep(self, near: Sequence[float]) -> list[float]:
        """The next ``SWEEP_PER_FRAME`` tilts other than ``near``."""
        others = [tilt for tilt in (UPRIGHT, *TILTS) if tilt not in near]
        start = self._next % len(others)
        self._next = start + SWEEP_PER_FRAME
        return (others + others)[start : start + SWEEP_PER_FRAME]
