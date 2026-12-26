# ruff: noqa
"""Frozen copy of the legacy max meso message's detection, for parity tests only.

Copied from ``src/detection/meso_cap.py`` at ``develop`` @ 6406f592. The legacy bot goes on using its own copy, which this
file does not replace: ``test_watchers_parity.py`` checks that the two still say the same, so a fix
in the legacy code is not forgotten here. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``.
"""

# --- verbatim from here ---
"""Layered temporal + positional confirmation for the max-meso banner.

match_banner() scores the red v255 message ("You cannot earn more Meso
today.") on a redness map, only where the right-aligned pickup-message stack
can put it. A single frame can still spike on red skill effects, so
MesoCapDetector requires strong hits to recur within a time window (the
real line is re-posted on every blocked pickup and scrolls with the stack).
"""

import time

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
MATCH_JPEG_QUALITY = 95
JPEG_BLOCK_PX = 16          # 4:2:0 JPEG macroblock


def red_text(bgr):
    """How much redder than green/blue each pixel is (float32, 0 on grey/blue/yellow).

    The message floats over the game world, so matching on this instead of
    brightness ignores the scene behind it and the yellow EXP lines around it.
    """
    b, g, r = (bgr[:, :, i].astype(np.float32) for i in range(3))
    return np.clip(r - np.maximum(g, b), 0, 255)


def _as_recorded(roi):
    """The region as a JPEG round-trip: the template and every measurement come
    from compressed footage (half-resolution colour), while live capture frames
    are raw. Raw text scored ~0.64 where the same screen as JPEG scored 0.97+
    (Maple VM, 2026-11-29), so live frames are compressed the same way first."""
    ok, buf = cv2.imencode('.jpg', roi, [cv2.IMWRITE_JPEG_QUALITY, MATCH_JPEG_QUALITY])
    if not ok:
        return roi
    decoded = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return roi if decoded is None else decoded


def match_banner(frame, template_red, scale_x=1.0):
    """Best TM_CCOEFF_NORMED score of the red message in its right-aligned band.

    :param frame:        Full client frame (BGR).
    :param template_red: red_text() of the reference template, already scaled to the client.
    :param scale_x:      Client width / reference width (for the alignment check).
    :return:             (score, (x, y)) in frame coordinates, or (0.0, None) when the
                         best match is not right-aligned like the real message.
    """
    height, width = frame.shape[:2]
    # on the JPEG 16 px block grid of the full frame, so the round-trip below
    # compresses the text exactly as a full-frame screenshot would
    top = int(height * ROI_TOP) // JPEG_BLOCK_PX * JPEG_BLOCK_PX
    bottom = int(height * ROI_BOTTOM)
    left = max(0, width - int(ROI_WIDTH_PX * scale_x)) // JPEG_BLOCK_PX * JPEG_BLOCK_PX
    roi = _as_recorded(frame[top:bottom, left:])
    th, tw = template_red.shape[:2]
    if roi.shape[0] < th or roi.shape[1] < tw:
        return 0.0, None
    result = cv2.matchTemplate(red_text(roi), template_red, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    right_edge = left + x + tw
    if abs(right_edge - BANNER_RIGHT_X * scale_x) > ALIGN_TOLERANCE_PX * max(scale_x, 1.0):
        return 0.0, None
    return float(score), (left + x, top + y)


# The red line is not a fixed banner: it is re-posted to the pickup-message
# stack every time the character walks over a meso bag it cannot pick up, then
# scrolls up with the stack and fades (Maple VM, 2026-11-29). A fresh copy
# scores 0.84-1.00 but is usually moving; one that sits still has faded to
# ~0.7. So the cap is confirmed by strong, right-aligned hits recurring within
# a time window, wherever the stack has carried them. Over 1.5 h of farming
# before the cap no frame reached 0.80 (max 0.72; 0.70 after _as_recorded).
MESO_HIT_SCORE = 0.80        # a strong, fresh copy of the red line
MESO_CONFIRM_HITS = 3        # strong hits needed ...
MESO_WINDOW_S = 10.0         # ... within this many seconds


class MesoCapDetector:
    """Confirms the max-meso message by strong hits recurring within a time window.

    Feed it each checked frame's match_banner() result. It reports True exactly
    once, on the hit that completes MESO_CONFIRM_HITS within MESO_WINDOW_S,
    then starts counting afresh.
    """

    def __init__(self, hit_score=MESO_HIT_SCORE, required_hits=MESO_CONFIRM_HITS, window_s=MESO_WINDOW_S):
        self._hit_score = hit_score
        self._required_hits = required_hits
        self._window_s = window_s
        self._hits = []
        self.peak_score = 0.0
        self.recent_best = 0.0   # best right-aligned score since the caller last read it (diagnostics)

    def update(self, score, loc, now=None):
        """Feed one frame's (score, loc); True exactly on the confirming hit."""
        now = time.perf_counter() if now is None else now
        if loc is not None:
            self.recent_best = max(self.recent_best, score)
        self._hits = [t for t in self._hits if now - t <= self._window_s]
        if loc is None or score < self._hit_score:
            return False
        self._hits.append(now)
        self.peak_score = max(self.peak_score, score)
        if len(self._hits) < self._required_hits:
            return False
        self.reset()
        return True

    @property
    def hit_count(self):
        """Strong hits inside the current window."""
        return len(self._hits)

    def reset(self):
        self._hits = []
        self.peak_score = 0.0
