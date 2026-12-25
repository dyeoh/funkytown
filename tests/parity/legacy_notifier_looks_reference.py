# ruff: noqa
"""Frozen copy of the legacy notifier's looks at the screen, for parity tests only.

Copied from ``src/modules/notifier.py``, ``src/common/utils.py``, ``src/game/login_popups.py``,
``src/login/login_screen.py`` and ``src/modules/burst_recorder.py`` at ``develop`` @ 6406f592. The legacy bot goes on using its own copy, which this
file does not replace: ``test_watchers_parity.py`` checks that the two still say the same, so a fix
in the legacy code is not forgotten here. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``. Each function here holds the
lines that look, out of a method that also acts: the ``def`` lines, the returns and the client's scale
(``legacy_matching_reference.config``) are the reference's own. The matcher is the frozen one of R3.
"""

import os

import cv2
import numpy as np

from . import legacy_matching_reference as utils  # reference: legacy imported src.common.utils

ASSETS = os.path.join(os.path.dirname(__file__), '..', '..')  # reference: legacy read from the working folder
REVIVE_THRESHOLD, RUNE_THRESHOLD = 0.75, 0.90  # reference: src.common.templates.thresholds
MENU_THRESHOLD = 0.85  # reference: login_popups._TH_POPUP
LOGIN_THRESHOLD = 0.80  # reference: login_screen._TH_POPUP and _TH_BUTTON


def _read(name, flag):  # reference: load_template's read
    return cv2.imread(os.path.join(ASSETS, name), flag)


def filter_color(img, ranges):
    """
    Returns a filtered copy of IMG that only contains pixels within the given RANGES.
    on the HSV scale.
    :param img:     The image to filter.
    :param ranges:  A list of tuples, each of which is a pair upper and lower HSV bounds.
    :return:        A filtered copy of IMG.
    """

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, ranges[0][0], ranges[0][1])
    for i in range(1, len(ranges)):
        mask = cv2.bitwise_or(mask, cv2.inRange(hsv, ranges[i][0], ranges[i][1]))

    # Mask the image
    color_mask = mask > 0
    result = np.zeros_like(img, np.uint8)
    result[color_mask] = img[color_mask]
    return result


RUNE_RANGES = (
    ((141, 148, 245), (146, 158, 255)),
)
rune_filtered = filter_color(_read('assets/detection/minimap/rune.png', cv2.IMREAD_COLOR), RUNE_RANGES)  # reference: filter_color above
RUNE_TEMPLATE = cv2.cvtColor(rune_filtered, cv2.COLOR_BGR2GRAY)
REVIVE_TEMPLATE = _read('assets/ui/dialog/revive.png', 0)
MENU_HEADER = _read('assets/ui/menu/character_header.png', 0)
DISCONNECTED_DIALOG = _read('src/login/assets/disconnected_dialog.png', 0)
LOGIN_BUTTON = _read('src/login/assets/login_button.png', 0)


def rune_matches(minimap):  # reference: Notifier._handle_rune
    if minimap.size == 0 or len(minimap.shape) < 3:
        return []  # reference: legacy left the method
    filtered = filter_color(minimap, RUNE_RANGES)  # reference: utils.filter_color
    return utils._multi_match_scored(filtered, RUNE_TEMPLATE, threshold=RUNE_THRESHOLD)  # reference: multi_match, with the scores


def revive_matches(frame, gray, height, width):  # reference: Notifier._handle_revive
    center_region = (height // 4, 3 * height // 4, width // 4, 3 * width // 4)
    return utils.multi_match_roi(frame, REVIVE_TEMPLATE, center_region,
                                 threshold=REVIVE_THRESHOLD, gray=gray)  # reference: revive = ..., thresholds.REVIVE


def menu_matches(frame):  # reference: LoginPopups.close_menu
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return utils.multi_match(frame, MENU_HEADER, threshold=MENU_THRESHOLD, gray=gray)


def login_matches(frame, template):  # reference: ScreenInterface.detect_template
    template = utils.scale_template(template)
    if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
        return []  # reference: DetectionResult(found=False)
    return utils._multi_match_scored(frame, template, threshold=LOGIN_THRESHOLD, scale=False)


# Per minigame: the "LIE DETECTOR" title's top-left inside the window, and the window size
GEOMETRY = {
    'figure': ((8, 9), (768, 599)),       # UIWindow8.img/figureTrackingLieDetector/game/backgrnd
    'violetta': ((182, 5), (441, 318)),   # UIWindow7.img/lieDetector (back1)
}


def window_rect(frame, family, found):  # reference: burst_recorder.window_rect, from the title's place on
    (off_x, off_y), (win_w, win_h) = GEOMETRY.get(family, GEOMETRY['figure'])
    left, top = found[0] - off_x, found[1] - off_y
    left, top = max(0, left), max(0, top)
    width = min(win_w, frame.shape[1] - left)
    height = min(win_h, frame.shape[0] - top)
    return left, top, width, height
