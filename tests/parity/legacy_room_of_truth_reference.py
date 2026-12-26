# ruff: noqa
"""Frozen copy of the legacy Room of Truth's detection, for parity tests only.

Copied from ``src/detection/room_of_truth.py`` at ``develop`` @ 6406f592. The legacy bot goes on using its own copy, which this
file does not replace: ``test_watchers_parity.py`` checks that the two still say the same, so a fix
in the legacy code is not forgotten here. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``.
"""

# --- verbatim from here ---
"""Detect the Room of Truth: the jail a failed or missed Lie Detector sends the character to.

The map is dark (>= 0.9 of the frame below grey 40) with a "Time Remaining"
board fixed at the top centre: the pink label sits at (612, 140) of the
1366x768 client on both Maple and Maple2 (2026-11-30), matching across them
at 0.99; ordinary frames score <= 0.52. "Time Remaining" timers exist
elsewhere (party quests, bosses), so the dark scene is required too.

Pure CV: the Notifier stops the bot and alerts.
"""

import os

import cv2

LABEL_PATH = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/room_of_truth_label.png')
LABEL_AT = (612, 140)        # top-left of the label in the 1366x768 client
SEARCH_PAD = 40              # px searched around it
LABEL_THRESHOLD = 0.85
DARK_GREY = 40
DARK_SHARE = 0.7             # jail ~0.92, farming maps <= 0.31
CONFIRM_CHECKS = 3
GONE_CHECKS = 120            # misses in a row before a new appearance can fire (~60 s at 2 checks/s)

_LABEL = cv2.imread(LABEL_PATH)


def label_score(frame):
    """Best match of the "Time Remaining" label around its fixed place (0 if unavailable)."""
    if _LABEL is None:
        return 0.0
    x, y = LABEL_AT
    h, w = _LABEL.shape[:2]
    region = frame[max(0, y - SEARCH_PAD):y + h + SEARCH_PAD, max(0, x - SEARCH_PAD):x + w + SEARCH_PAD]
    if region.shape[0] < h or region.shape[1] < w:
        return 0.0
    return float(cv2.matchTemplate(region, _LABEL, cv2.TM_CCOEFF_NORMED).max())


def dark_share(frame):
    """Share of the frame darker than DARK_GREY (sampled every 4th pixel)."""
    grey = cv2.cvtColor(frame[::4, ::4], cv2.COLOR_BGR2GRAY)
    return float((grey < DARK_GREY).mean())


def in_room_of_truth(frame):
    return label_score(frame) >= LABEL_THRESHOLD and dark_share(frame) >= DARK_SHARE


class RoomOfTruthDetector:
    """True once per stay: after CONFIRM_CHECKS hits in a row, again only after GONE_CHECKS misses."""

    def __init__(self, confirm=CONFIRM_CHECKS, gone=GONE_CHECKS):
        self._confirm = confirm
        self._gone = gone
        self._hits = 0
        self._misses = 0
        self._fired = False

    def update(self, frame):
        if not in_room_of_truth(frame):
            self._hits = 0
            self._misses += 1
            if self._misses >= self._gone:
                self._fired = False
            return False
        self._misses = 0
        self._hits += 1
        if self._hits < self._confirm or self._fired:
            return False
        self._fired = True
        return True
