"""What a watcher says it sees, and when the same thing on the next frame is the same sighting.

Everything here is frozen: it crosses from the watcher thread to the bot thread.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from maple_contracts.common import ClientBox, ClientPoint


class What(StrEnum):
    """The things that can be seen. The four of the Lie Detector are named as in ``LieDetectorVariant``."""

    RUNE = "rune"
    CLICKER = "clicker"  # the entry notice: "Click N times"
    CAPTCHA = "captcha"  # the text panel
    FIGURE = "figure"
    VIOLETTA = "violetta"
    ROOM_OF_TRUTH = "room_of_truth"
    DEATH = "death"
    MAX_MESO = "max_meso"
    CLIENT_ERROR = "client_error"  # the client's own error box, outside the game's picture
    DISCONNECTED = "disconnected"
    LOGIN_SCREEN = "login_screen"


@dataclass(frozen=True, slots=True)
class Sight:
    """What one look has found."""

    what: What
    score: float | None = None  # as the detector gives it; None for what is not a match of a picture
    box: ClientBox | None = None  # where it is, in client-area pixels
    tilt_deg: float = 0.0  # of a turned entry notice, clockwise
    text_score: float | None = None  # of an entry notice: how much the text is the notice's own
    text: str = ""  # of the client's error box

    @property
    def centre(self) -> ClientPoint | None:
        """The middle of ``box``."""
        return None if self.box is None else self.box.centre


@dataclass(frozen=True, slots=True)
class Sighting:
    """One appearance of something, as it was first seen."""

    watcher: str
    number: int  # of this watcher's sightings since the agent started, from 1
    sight: Sight
    frame_seq: int | None  # ``Frame.seq`` of the frame then newest, on which it was seen; None when there was none
    seen_at: datetime
    at_s: float = 0.0  # the same moment on the watchers' clock, to take differences from


@dataclass(frozen=True, slots=True)
class Sightings:
    """The detail of a watcher's intent: every sighting of it that has no answer yet, oldest first.

    The last may still be on screen; the ones before it have ended.
    """

    watcher: str
    items: tuple[Sighting, ...]


@dataclass(frozen=True, slots=True)
class Ended:
    """A sighting that is over."""

    sighting: Sighting
    lasted_s: float  # from the first look that saw it to the last
    look_count: int  # that saw it


def client_box(left: float, top: float, width: float, height: float) -> ClientBox | None:
    """A box in client-area pixels, cut off at the client's left and top; None when nothing of it is left.

    The place and the size are rounded apart, so that a box is as large wherever it lies.
    """
    x, y = _whole(left), _whole(top)
    x2, y2 = x + _whole(width), y + _whole(height)
    x1, y1 = max(0, x), max(0, y)
    return ClientBox(x1=x1, y1=y1, x2=x2, y2=y2) if x2 > x1 and y2 > y1 else None


def _whole(value: float) -> int:
    """The nearest whole number; a half goes up, always."""
    return math.floor(value + 0.5)


class Moment(Protocol):
    """What ``Presence`` needs of a view."""

    @property
    def frame_seq(self) -> int:
        """The frame's number, 0 for none."""
        ...

    @property
    def now(self) -> float:
        """The time on the watchers' clock."""
        ...

    @property
    def at(self) -> datetime:
        """The same moment."""
        ...


class Presence:
    """Makes one sighting of one appearance, however many looks see it.

    A thing that is missed for less than ``gone_s`` is still there: an effect covers it for a
    moment, the mouse lies over it, a score dips under its bar. Time over which nothing is known,
    because a look failed, does not count.
    """

    def __init__(self, watcher: str, gone_s: float) -> None:
        self._watcher = watcher
        self._gone_s = gone_s
        self._count = 0
        self._first = self._last = 0.0  # when it was seen, on the watchers' clock
        self._looks = 0
        self._absent_s = 0.0  # how long it has been missing since it was last seen, as far as is known
        self._known_at = 0.0  # up to when that is known
        self.current: Sighting | None = None

    def seen(self, sight: Sight, view: Moment) -> Ended | None:
        """A look has seen ``sight``. It ends another one, or one of too long ago, and ``current`` is then new."""
        current, now = self.current, view.now
        self._absent_s += now - self._known_at
        same = current is not None and current.sight.what is sight.what and self._absent_s < self._gone_s
        self._absent_s, self._known_at = 0.0, now
        if same:
            self._last = now
            self._looks += 1
            return None
        ended = self._end()
        self._count += 1
        self.current = Sighting(self._watcher, self._count, sight, view.frame_seq or None, view.at, now)
        self._first = self._last = now
        self._looks = 1
        return ended

    def missed(self, now: float) -> Ended | None:
        """Nothing was seen, or there was nothing to look at. The sighting that ends, once it was missing for long."""
        self._absent_s += now - self._known_at
        self._known_at = now
        return self._end() if self._absent_s >= self._gone_s else None

    def unsure(self, now: float) -> None:
        """A look has failed: nobody knows whether it is still there."""
        self._known_at = now

    def _end(self) -> Ended | None:
        current, self.current = self.current, None
        return None if current is None else Ended(current, self._last - self._first, self._looks)
