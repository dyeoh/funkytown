"""What a watcher says it sees, and when the same thing on the next frame is the same sighting.

Everything here is frozen: it crosses from the watcher thread to the bot thread.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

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
    """One appearance of something, as it was first seen: the detail of a watcher's intent."""

    watcher: str
    number: int  # of this watcher's sightings since the agent started, from 1
    sight: Sight
    frame_seq: int | None  # ``Frame.seq`` of the frame then newest, on which it was seen; None when there was none
    seen_at: datetime


@dataclass(frozen=True, slots=True)
class Ended:
    """A sighting that is over."""

    sighting: Sighting
    lasted_s: float  # from the first look that saw it to the last
    look_count: int  # that saw it


def client_box(left: float, top: float, width: float, height: float) -> ClientBox | None:
    """A box in client-area pixels, cut off at the client's left and top; None when nothing of it is left."""
    x1, y1 = max(0, round(left)), max(0, round(top))
    x2, y2 = round(left + width), round(top + height)
    return ClientBox(x1=x1, y1=y1, x2=x2, y2=y2) if x2 > x1 and y2 > y1 else None


class Presence:
    """Makes one sighting of one appearance, however many looks see it.

    A thing that is missed for less than ``gone_s`` is still there: an effect covers it for a
    moment, the mouse lies over it, a score dips under its bar.
    """

    def __init__(self, watcher: str, gone_s: float) -> None:
        self._watcher = watcher
        self._gone_s = gone_s
        self._count = 0
        self._first = self._last = 0.0  # when it was seen, on the watchers' clock
        self._looks = 0
        self.current: Sighting | None = None

    def seen(self, sight: Sight, frame_seq: int | None, now: float, at: datetime) -> Ended | None:
        """A look has seen ``sight``. What it ends, if something else was there; ``current`` is then the new one."""
        current = self.current
        if current is not None and current.sight.what is sight.what:
            self._last = now
            self._looks += 1
            return None
        ended = self._end()
        self._count += 1
        self.current = Sighting(self._watcher, self._count, sight, frame_seq, at)
        self._first = self._last = now
        self._looks = 1
        return ended

    def missed(self, now: float) -> Ended | None:
        """A look has seen nothing. The sighting it ends, when that has been missing for long enough."""
        if self.current is None or now - self._last < self._gone_s:
            return None
        return self._end()

    def _end(self) -> Ended | None:
        current, self.current = self.current, None
        return None if current is None else Ended(current, self._last - self._first, self._looks)
