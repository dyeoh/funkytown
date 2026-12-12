"""
Buff Bar
========

Finds a buff's icon in the buff bar and cancels the buff with a right-click.

Buff icons sit in rows at the top of the client, right-aligned. An icon moves
one slot whenever another buff ends or starts, and the game draws a timer or a
stack count over it. So an icon is searched for in the whole band, on a
template that leaves out the corner where the count is drawn.
"""

import time

import cv2
import numpy as np

from src.common import config, debug_shots, utils
from src.common.templates import load_template
from src.common.timing import wait_with_timeout
from src.common.ui_interfaces import CursorSafety
from src.common.vkeys import mouse_move_to, mouse_right_click

# Dark Sight (Shadower). Advanced Dark Sight turns it on by itself while
# attacking and it outlasts the trip to town; pets cannot be unequipped while
# hidden (Maple2 2026-12-08). The template is the figure only: the stack count
# (bottom-left) and the pulsing star (top-left) are left out. It scored
# 0.997-1.0 with the buff on (both Shadowers) and at most 0.48 without it.
DARK_SIGHT = load_template('detection/buffs/dark_sight.png')

REFERENCE_HEIGHT = 768
BAND_HEIGHT_REF = 160          # top of the client that holds the icon rows
ICON_THRESHOLD = 0.85
SAME_PLACE_PX = 4              # an icon this close to where it was has not moved
# Cursor target relative to the template centre: the icon's bottom-left corner,
# so the cursor's hand hangs below the icon and the figure stays visible.
AIM_OFFSET_REF = (-13, 9)
AIM_SETTLE_S = 0.25            # cursor on the icon, wait for a frame that shows it
CANCEL_ATTEMPTS = 4
GONE_TIMEOUT_S = 3.0           # after the right-click, wait this long for the icon to go
GONE_POLL_S = 0.1
CURSOR_PARK = 'bottom_left'    # clear of the buff bar
ON_ICON, MOVED, UNSEEN = 'on_icon', 'moved', 'unseen'   # what a look shows with the cursor on the spot
SHOT_CATEGORY = 'buff_bar'     # debug pictures of the band, one per check (see report)


def find(template, frame=None):
    """Centre of a buff icon in client pixels, or None when it is not in the buff bar.

    :param template: Icon template at the reference client size (None: never found).
    :param frame:    Client frame to search; the capture's latest frame by default.
    """
    if template is None:
        return None
    if frame is None:
        frame = getattr(config.capture, 'frame', None)
    if frame is None:
        return None
    band = _band(frame)
    # Own grayscale: utils' cache is keyed by id(frame), and the id of a
    # short-lived slice like this one is reused by the next slice.
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    matches = utils.multi_match(band, template, threshold=ICON_THRESHOLD, gray=gray)
    if not matches:
        return None
    return matches[0]


def best_score(template, frame):
    """Highest match score of TEMPLATE anywhere in FRAME's buff bar band (the matcher find uses)."""
    band = _band(frame)
    icon = utils.scale_template(template)
    if icon.shape[0] > band.shape[0] or icon.shape[1] > band.shape[1]:
        return 0.0
    scores = utils._match_gray(cv2.cvtColor(band, cv2.COLOR_BGR2GRAY), icon)
    scores = scores[np.isfinite(scores)]
    if scores.size == 0:
        return 0.0
    return float(scores.max())


def report(template, label):
    """Log what a look for the buff shows, and keep a picture of the buff bar.

    A check that passes because the icon is not seen leaves no other trace:
    the score and the picture tell a buff that is off from an icon that was
    missed (Maple2 2026-12-12).
    """
    if template is None:
        print(f"[BuffBar] {label} icon template is not loaded, it cannot be looked for")
        return
    frame = getattr(config.capture, 'frame', None)
    if frame is None:
        print(f"[BuffBar] No frame to look for {label} in")
        return
    if find(template, frame) is None:
        state, tag = 'is not in the buff bar', 'absent'
    else:
        state, tag = 'is in the buff bar', 'active'
    print(f"[BuffBar] {label} {state} (best score {best_score(template, frame):.2f}, needs {ICON_THRESHOLD})")
    debug_shots.save(SHOT_CATEGORY, f'{label}_{tag}', frame=_band(frame), quiet=True)


def _band(frame):
    """The top of the client, where the buff icon rows are."""
    return frame[:frame.shape[0] * BAND_HEIGHT_REF // REFERENCE_HEIGHT]


def cancel(template, label):
    """Right-click a buff's icon until it leaves the buff bar.

    :param template: Icon template (see find).
    :param label:    Buff name for the log.
    :return: True when the buff is not (or no longer) active, False when it stayed.
    """
    report(template, label)
    for attempt in range(1, CANCEL_ATTEMPTS + 1):
        spot = find(template)
        if spot is None:
            return True
        print(f"[BuffBar] {label} is active, right-clicking its icon (attempt {attempt}/{CANCEL_ATTEMPTS})")
        if not _aim(template, spot):
            print(f"[BuffBar] {label} icon is no longer there, looking again")
            _park_cursor()
            continue                 # no click was made: nothing to wait for
        mouse_right_click()
        _park_cursor()
        if wait_with_timeout(lambda: find(template) is None, GONE_TIMEOUT_S, GONE_POLL_S):
            print(f"[BuffBar] {label} cancelled")
            return True
    print(f"[BuffBar] {label} is still active after {CANCEL_ATTEMPTS} attempts")
    return False


def _aim(template, spot):
    """Put the cursor on the icon at SPOT; True only when the icon is there to be clicked.

    The bar re-packs when any other buff ends (or this one does): a
    right-click on a slot the icon has left would cancel a different buff.
    So the icon is looked up again with the cursor in place. Not seeing it
    then can also mean the cursor or its tooltip covers it: the cursor is
    taken away for one more look, and put back if the icon is still there.
    """
    look = _hover(template, spot)
    if look != UNSEEN:
        return look == ON_ICON
    _park_cursor()
    time.sleep(AIM_SETTLE_S)
    seen = find(template)
    if seen is None or not _same_place(seen, spot):
        return False                 # it ended by itself, or moved
    return _hover(template, spot) != MOVED


def _hover(template, spot):
    """Move the cursor onto SPOT and look: ON_ICON, MOVED (seen elsewhere) or UNSEEN."""
    window = getattr(config.capture, 'window', None)
    if not window:
        return MOVED                 # nothing to aim by: no click
    offset_x, offset_y = utils.scale_offset(*AIM_OFFSET_REF)
    mouse_move_to(round(window['left'] + spot[0] + offset_x),
                  round(window['top'] + spot[1] + offset_y))
    time.sleep(AIM_SETTLE_S)
    seen = find(template)
    if seen is None:
        return UNSEEN
    return ON_ICON if _same_place(seen, spot) else MOVED


def _same_place(a, b):
    return abs(a[0] - b[0]) <= SAME_PLACE_PX and abs(a[1] - b[1]) <= SAME_PLACE_PX


def _park_cursor():
    """Move the cursor off the buff bar so the icons can be read again."""
    x, y = CursorSafety.get_safe_position(CURSOR_PARK)
    mouse_move_to(x, y)
