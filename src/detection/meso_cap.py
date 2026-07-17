"""Layered temporal + positional confirmation for the max-meso banner.

TM_CCORR_NORMED (see src.common.utils.match_masked) isn't mean-subtracted, so
it can spike above threshold for a single frame on bright orange text that
isn't the banner at all — chat scrolling by, a floating damage number. A real
"You cannot Earn more Meso today" banner is a stationary overlay that persists
for seconds, so requiring several consecutive, position-stable, high-score
frames rejects that transient text while still catching the real banner well
inside its on-screen window.
"""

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
