"""Layered temporal + positional confirmation for the max-meso banner.

match_banner() scores the red v255 message ("You cannot earn more Meso
today.") on a redness map, only where the right-aligned pickup-message stack
can put it. A single frame can still spike on red skill effects, so
MesoCapDetector requires several consecutive, position-stable, high-score
frames; the real line stays put for seconds.
"""

import cv2
import numpy as np

# v255 message: red "You cannot earn more Meso today." in the right-aligned
# pickup-message stack above the quickslots. Its right edge sits at this x on
# the 1366-wide reference client; any other location is not the message.
BANNER_RIGHT_X = 1359
REFERENCE_WIDTH = 1366
ALIGN_TOLERANCE_PX = 4
# Search band (fractions of the client): the stack grows upward from the quickslots.
ROI_TOP = 0.45
ROI_BOTTOM = 0.92
ROI_WIDTH_PX = 300  # at the reference width; the 202 px line plus slack


def red_text(bgr):
    """How much redder than green/blue each pixel is (float32, 0 on grey/blue/yellow).

    The message floats over the game world, so matching on this instead of
    brightness ignores the scene behind it and the yellow EXP lines around it.
    """
    b, g, r = (bgr[:, :, i].astype(np.float32) for i in range(3))
    return np.clip(r - np.maximum(g, b), 0, 255)


def match_banner(frame, template_red, scale_x=1.0):
    """Best TM_CCOEFF_NORMED score of the red message in its right-aligned band.

    :param frame:        Full client frame (BGR).
    :param template_red: red_text() of the reference template, already scaled to the client.
    :param scale_x:      Client width / reference width (for the alignment check).
    :return:             (score, (x, y)) in frame coordinates, or (0.0, None) when the
                         best match is not right-aligned like the real message.
    """
    height, width = frame.shape[:2]
    top, bottom = int(height * ROI_TOP), int(height * ROI_BOTTOM)
    left = max(0, width - int(ROI_WIDTH_PX * scale_x))
    roi = frame[top:bottom, left:]
    th, tw = template_red.shape[:2]
    if roi.shape[0] < th or roi.shape[1] < tw:
        return 0.0, None
    result = cv2.matchTemplate(red_text(roi), template_red, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    right_edge = left + x + tw
    if abs(right_edge - BANNER_RIGHT_X * scale_x) > ALIGN_TOLERANCE_PX * max(scale_x, 1.0):
        return 0.0, None
    return float(score), (left + x, top + y)


# Consecutive stable-location sentry hits required before a candidate can be
# confirmed. ~250 ms at the notifier's ~20 Hz loop (50 ms/iteration).
MESO_CONFIRM_FRAMES = 5

# Max pixel drift between consecutive frames' match locations to still count
# as "the same" banner. A real banner doesn't move; scrolling chat or a
# drifting damage number will jump past this and restart the streak.
MESO_MAX_JITTER_PX = 2


class MesoCapDetector:
    """Stateful gate that confirms the max-meso banner across several frames.

    Feed it the per-frame masked-match (score, location) from
    utils.match_masked_loc(). It reports True exactly once — on the frame
    that completes a stable, high-confidence streak — so callers can fire the
    swap chain on confirmation only, instead of on any single matching frame.
    """

    def __init__(self, sentry, judge, required_frames=MESO_CONFIRM_FRAMES,
                 max_jitter_px=MESO_MAX_JITTER_PX):
        """
        :param sentry:         Per-frame score gate a candidate must clear (cheap, loose).
        :param judge:          Stricter peak score the streak must reach to confirm (strict).
        :param required_frames: Consecutive stable sentry hits needed before confirming.
        :param max_jitter_px:  Max allowed drift between consecutive match locations.
        """
        self._sentry = sentry
        self._judge = judge
        self._required_frames = required_frames
        self._max_jitter_px = max_jitter_px
        self._count = 0
        self._last_loc = None
        self._peak_score = 0.0

    def update(self, score, loc):
        """Feed one frame's masked-match result into the streak.

        :param score: Masked TM_CCORR_NORMED score for this frame.
        :param loc:   (x, y) top-left of the best match, or None if unmatchable.
        :return:      True exactly on the frame that newly confirms the banner.
        """
        if loc is None or score < self._sentry:
            self.reset()
            return False

        if self._is_jump(loc):
            # Not the same overlay as the last frame — restart the streak at
            # the new location instead of discarding this frame outright.
            self._count = 0
            self._peak_score = 0.0

        self._count += 1
        self._last_loc = loc
        self._peak_score = max(self._peak_score, score)

        return self._count >= self._required_frames and self._peak_score >= self._judge

    @property
    def streak_count(self):
        """Consecutive stable sentry hits seen so far (0 when idle/reset)."""
        return self._count

    @property
    def peak_score(self):
        """Best score seen in the current streak (0.0 when idle/reset)."""
        return self._peak_score

    def _is_jump(self, loc):
        """True if LOC has drifted more than max_jitter_px from the last frame."""
        if self._last_loc is None:
            return False
        dx = abs(loc[0] - self._last_loc[0])
        dy = abs(loc[1] - self._last_loc[1])
        return max(dx, dy) > self._max_jitter_px

    def reset(self):
        """Clear the streak — call on a miss or once a confirmation has fired."""
        self._count = 0
        self._peak_score = 0.0
        self._last_loc = None
