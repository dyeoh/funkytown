"""Where the character is, as far as one picture can tell.

The menu icon and the world map icon only prove that the game's screen shows: both are there in town too, and
"Map loaded" in Henesys made Maple farm in town (2026-12-16). The town sign (the "Quick Move" button under the
minimap) scores 0.99 in Henesys and 0.40 at most on a farming map.

``look`` judges one picture, ``where`` several new ones that agree.
"""

import time
from enum import Enum

from src.common import config, utils
from src.common.templates import MENU_ICON, TOWN_QUICK_MOVE, thresholds
from src.common.ui_interfaces import CursorSafety

READINGS = 3              # new pictures in a row that must agree
WHERE_TIMEOUT_S = 3.0
LOADED_TIMEOUT_S = 30.0   # a loading screen that stays longer than this is not just slow
POLL_S = 0.05
TOWN_EVERY_S = 1.0        # town_showing looks this often
BLACK_SHARE = 0.5         # dark pixels of a loading screen, which is also flat: a dark map is not


class Location(Enum):
    TOWN = 'town'
    LOADING = 'loading'
    AWAY = 'away from town'
    UNKNOWN = 'unknown'   # no picture, or a window covers the game's screen


def look(frame) -> Location:
    """The location FRAME shows."""
    from src.modules.notifier import is_black_screen

    if frame is None:
        return Location.UNKNOWN
    if is_black_screen(frame, threshold=BLACK_SHARE, require_flat=True):
        return Location.LOADING
    if town_sign(frame):
        return Location.TOWN
    if MENU_ICON is not None and utils.multi_match(frame, MENU_ICON, threshold=thresholds.MENU_ICON):
        return Location.AWAY
    return Location.UNKNOWN


def town_sign(frame) -> bool:
    """True if FRAME shows the town's Quick Move button (it sits under the minimap, top left)."""
    if TOWN_QUICK_MOVE is None:
        return False
    return bool(utils.multi_match_roi(frame, TOWN_QUICK_MOVE, 'top_left', threshold=thresholds.DEFAULT))


def where(timeout_s: float = WHERE_TIMEOUT_S) -> Location:
    """The location READINGS new pictures in a row agree on; UNKNOWN when they do not within TIMEOUT_S."""
    CursorSafety.move_cursor_safe()
    deadline = time.perf_counter() + timeout_s
    seen, last, count = None, None, 0
    while time.perf_counter() < deadline:
        frame = config.capture.frame
        if frame is not seen:
            seen, now = frame, look(frame)
            count = count + 1 if now is last else 1
            last = now
            if count >= READINGS:
                return now
        time.sleep(POLL_S)
    return Location.UNKNOWN


def wait_loaded(timeout_s: float = LOADED_TIMEOUT_S) -> Location:
    """The location once no loading screen shows any more; LOADING if one still does after TIMEOUT_S."""
    deadline = time.perf_counter() + timeout_s
    now = where()
    while now is Location.LOADING and time.perf_counter() < deadline:
        now = where()
    return now


class _TownWatch:
    """The town sign on the live picture, looked at once every TOWN_EVERY_S: cheap enough for the capture loop."""

    def __init__(self):
        self._at, self._showing = None, False

    def showing(self) -> bool:
        now = time.perf_counter()
        if self._at is None or now - self._at >= TOWN_EVERY_S:
            frame = config.capture.frame if config.capture is not None else None
            self._at, self._showing = now, frame is not None and town_sign(frame)
        return self._showing


town_showing = _TownWatch().showing
