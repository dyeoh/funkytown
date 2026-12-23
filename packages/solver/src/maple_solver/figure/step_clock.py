"""How much time one new field stands for, when only its capture time is known.

The game moves a fixed amount per rendered frame, and the gap between two distinct captured
fields only says roughly how many frames passed (hard-mode captures, 2026-12-07: the field's
displacement is the same for gaps of 31-110 ms around a 62 ms median and doubles above). So: the
running median gap, times the number of game frames in this gap, read from how far the field
moved against its own running median when the gap is longer than usual.
"""

from __future__ import annotations

import numpy as np

STEP_FRAMES = 15  # distinct fields the game's frame period is taken from (median gap)
STEP_SLACK = 1.25  # a gap up to this x the period is one game frame
STEP_ROUND = 0.25  # timing alone: n periods from (n - 1) + 0.5 + this on
STEP_DISP_MIN = 1.0  # below this usual field displacement the timing decides
STEP_MAX = 3


class StepClock:
    """Time step of one new field. The first ``STEP_FRAMES`` gaps pass unchanged."""

    def __init__(self) -> None:
        self.gaps: list[float] = []
        self.disps: list[float] = []

    def dt(self, gap: float, disp: float | None = None) -> float:
        """``gap``: seconds since the last distinct field; ``disp``: how far the field moved since then, or None."""
        if len(self.gaps) < STEP_FRAMES:
            self.gaps.append(gap)
            if disp is not None:
                self.disps.append(disp)
            return gap
        median = float(np.median(self.gaps))
        steps = self._steps(gap, median, disp)
        self.gaps = [*self.gaps, gap / steps][-STEP_FRAMES:]
        if disp is not None:
            self.disps = [*self.disps, disp / steps][-STEP_FRAMES:]
        return median * steps

    def _steps(self, gap: float, median: float, disp: float | None) -> int:
        if gap <= STEP_SLACK * median:
            return 1
        usual = float(np.median(self.disps)) if len(self.disps) >= STEP_FRAMES // 2 else 0.0
        if disp is not None and usual >= STEP_DISP_MIN:
            return _bounded(disp / usual)
        return _bounded(gap / median - STEP_ROUND)


def _bounded(steps: float) -> int:
    """A whole number of game frames, at least one and at most ``STEP_MAX``."""
    return min(STEP_MAX, max(1, round(steps)))
