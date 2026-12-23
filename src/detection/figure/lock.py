"""The countdown lock-on and the standby window: an adapter over maple_solver.figure.lock (ADR-0009).

It keeps the names legacy callers use (``_blue_glow`` and ``_in_countdown_band`` for the research
repository's scripts), and reads the standby window's sprite, as legacy did: at import, by a path
relative to the bot's folder, unchecked (it is not pinned in the asset manifest,
docs/port-backlog.md). The constants are the package's: changing one here changes nothing.
"""

import cv2
from maple_solver.figure.field import COUNTDOWN_BAND
from maple_solver.figure.lock import (
    BAND_GLOW_MAX, BRIDGE_WAIT_S, GLOW_RING_PX, GLOW_SHARE_MAX, GLOW_TINT_MIN, GLOW_V_MIN, JOIN_MAX_AREA,
    JOIN_PX, LOCK_AREA, LOCK_AREA_RATIO, LOCK_FORGET_S, LOCK_STILL_FRAMES, LOCK_STILL_PX, LOCK_STILL_S,
    LOCK_S_MAX, LOCK_V_MIN, PLAY_RECT, SAME_BLOB_SHARE, STANDBY_MIN, STANDBY_PAD, THIN_DEPTH, WHOLE_CONTAINS,
    WHOLE_GAIN, WHOLE_WINDOW_S, LockFinder, find_lock, most_complete, repair_lock, sized_blobs, white_blobs,
)
from maple_solver.figure.lock import blue_glow as _blue_glow
from maple_solver.figure.lock import in_countdown_band as _in_countdown_band
from maple_solver.figure.lock import is_standby as _is_standby
from maple_solver.figure.cursor import cursor_disc

__all__ = ['BAND_GLOW_MAX', 'BRIDGE_WAIT_S', 'COUNTDOWN_BAND', 'GLOW_RING_PX', 'GLOW_SHARE_MAX', 'GLOW_TINT_MIN',
           'GLOW_V_MIN', 'JOIN_MAX_AREA', 'JOIN_PX', 'LOCK_AREA', 'LOCK_AREA_RATIO', 'LOCK_FORGET_S',
           'LOCK_STILL_FRAMES', 'LOCK_STILL_PX', 'LOCK_STILL_S', 'LOCK_S_MAX', 'LOCK_V_MIN', 'PLAY_RECT',
           'SAME_BLOB_SHARE', 'STANDBY_MIN', 'STANDBY_PAD', 'STANDBY_SPRITE', 'THIN_DEPTH', 'WHOLE_CONTAINS',
           'WHOLE_GAIN', 'WHOLE_WINDOW_S', 'LockFinder', '_blue_glow', '_in_countdown_band', 'cursor_disc',
           'find_lock', 'is_standby', 'most_complete', 'repair_lock', 'sized_blobs', 'white_blobs']

STANDBY_SPRITE = 'assets/game/ui.figure.standby.png'
_STANDBY = cv2.imread(STANDBY_SPRITE, cv2.IMREAD_UNCHANGED)


def is_standby(frame, rect):
    """True if the window at ``rect`` (x, y, w, h) is the standby window, not the game."""
    return _is_standby(frame, rect, _STANDBY)
