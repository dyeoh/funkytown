"""Detect the v255 Lie Detector captcha panel.

The panel ("Type in what you see on the screen and press the Enter key.",
a distorted-text strip, "Please click and enter.", 60 s countdown) is drawn
over the map while the bot keeps farming. Unanswered, it moves the character
to the Room of Truth for 3 hours and flags the account (Maple2, 2026-11-29).

The instruction text is yellow on an almost opaque blue panel, so it is
matched on a yellowness map ((R+G)/2 - B): the scene behind and the white /
blue skill effects drop out. Measured on the recorded event: 0.95-1.00 on
every panel frame, at most 0.37 on 100 ordinary frames (farming, menus, cash
shop, Ardentmill, town).
"""

import cv2
import numpy as np

# Search band (fractions of the client); the panel sat at x 403-642, y 310-528
ROI_X = (0.15, 0.85)
ROI_Y = (0.20, 0.85)
MATCH_THRESHOLD = 0.70
CONFIRM_CHECKS = 2  # consecutive positive checks before acting


def yellow_text(bgr):
    """Yellowness map: (R+G)/2 - B, clipped to 0..255 (float32)."""
    b, g, r = (bgr[:, :, i].astype(np.float32) for i in range(3))
    return np.clip((r + g) / 2 - b, 0, 255)


def panel_score(frame, template_yellow):
    """Best match of the panel text in the search band: (score, (x, y) in frame) or (0.0, None)."""
    height, width = frame.shape[:2]
    x0, x1 = int(width * ROI_X[0]), int(width * ROI_X[1])
    y0, y1 = int(height * ROI_Y[0]), int(height * ROI_Y[1])
    roi = frame[y0:y1, x0:x1]
    th, tw = template_yellow.shape[:2]
    if roi.shape[0] < th or roi.shape[1] < tw:
        return 0.0, None
    result = cv2.matchTemplate(yellow_text(roi), template_yellow, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    return float(score), (x0 + x, y0 + y)


class CaptchaDetector:
    """Confirms the panel over CONFIRM_CHECKS consecutive checks; fires once per appearance."""

    def __init__(self, template_yellow, threshold=MATCH_THRESHOLD, confirm=CONFIRM_CHECKS):
        self._template = template_yellow
        self._threshold = threshold
        self._confirm = confirm
        self._hits = 0
        self._fired = False
        self.last_score = 0.0

    def update(self, frame):
        """Feed one frame; True exactly once when the panel is confirmed."""
        if self._template is None:
            return False
        self.last_score, _loc = panel_score(frame, self._template)
        if self.last_score < self._threshold:
            self._hits = 0
            self._fired = False  # panel gone: the next one fires again
            return False
        self._hits += 1
        if self._hits < self._confirm or self._fired:
            return False
        self._fired = True
        return True
