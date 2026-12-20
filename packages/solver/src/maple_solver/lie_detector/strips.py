"""One reading of the captcha strip: which frames go into it, and when the panel counts as gone.

The strip is animated and one frame never shows the whole answer: a reading is ``READ_FRAMES``
strip frames in a row (about 2.5 s), collected first and read once at the end. That is what the
networks were tested with, and running them while collecting would drop frames. Offline
(2026-12-11, 18 real captchas each read by networks that had not seen it): 16 right; fewer,
spread frames read worse (16 frames: 13 right).

While a panel is read it is followed by its strip's border alone (``panel.strip_score``): the
outer box grew a countdown row and the old whole-panel check then called a live panel gone nine
times in 5 s (Maple 2026-12-09, no answer typed). Mobs and effects passing over the panel dip the
score for a moment; on Maple2 (2026-11-30, the panel bottom-left under the mobs) every dip
restarted the reading and cost an attempt, so all four went in 5 s without an answer. So a frame
whose check is low stays out of the reading, and the panel counts as gone only after
``PANEL_GONE_CHECKS`` low checks in a row.

Ported from the legacy ``src/game/lie_detector.py`` (``LieDetectorSolver._read``); the caller
gives the frames, records them and reads the strips.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, NamedTuple

from numpy.typing import NDArray

from ..captcha.reader import READ_FRAMES, crop_strip
from .panel import STRIP_THRESHOLD, PanelAt, strip_box, strip_score

Picture = NDArray[Any]

# Fewer frames than this by the deadline: no answer (a guess would use up a try and bring a new strip).
MIN_READ_FRAMES = 16
PANEL_CHECK_EVERY = 5  # frames between the checks that the strip is still there
PANEL_GONE_CHECKS = 3  # consecutive low checks (about 0.5 s) before the panel counts as gone


class ReadEnd(StrEnum):
    """Why a reading ended: it had all its frames, or its time ran out first."""

    FRAMES = "frames"
    TIME = "time"


class StripStep(NamedTuple):
    """What one frame did to a reading.

    ``frame``: the frame's number in the reading, from 1. ``score``: the strip's score, on the
    frames it was checked (every ``PANEL_CHECK_EVERY``-th), else None. ``low_checks``: low checks
    in a row so far. ``crop``: the strip, when this frame went into the reading. ``gone``: the
    panel moved or went; the reading is over without an answer. ``full``: the reading has its
    ``READ_FRAMES`` strips.
    """

    frame: int
    score: float | None
    low_checks: int
    crop: Picture | None
    gone: bool
    full: bool

    @property
    def dipped(self) -> bool:
        """True when this frame was checked and the strip did not show (covered, moved or gone)."""
        return self.score is not None and self.low_checks > 0


class StripReading:
    """Collects the strip frames of one reading of a panel at ``at``; frames go in one at a time with ``add``."""

    def __init__(self, at: PanelAt) -> None:
        self.at = at
        self._box = strip_box(at)
        self._frames = 0
        self._low_checks = 0
        self.crops: list[Picture] = []

    def add(self, frame: Picture) -> StripStep:
        """Take one frame (BGR, client pixels): checked every ``PANEL_CHECK_EVERY``-th, kept unless the strip is low."""
        self._frames += 1
        score = None
        if self._frames % PANEL_CHECK_EVERY == 0:
            score = strip_score(frame, self.at)
            self._low_checks = next_low_checks(self._low_checks, score)
        if self._low_checks >= PANEL_GONE_CHECKS:
            return StripStep(self._frames, score, self._low_checks, None, gone=True, full=False)
        if self._low_checks:
            return StripStep(self._frames, score, self._low_checks, None, gone=False, full=False)  # covered for now
        crop = crop_strip(frame, self._box)
        self.crops.append(crop)
        return StripStep(self._frames, score, 0, crop, gone=False, full=len(self.crops) >= READ_FRAMES)

    @property
    def enough(self) -> bool:
        """True when the reading has at least ``MIN_READ_FRAMES`` strips: worth reading."""
        return len(self.crops) >= MIN_READ_FRAMES

    @property
    def end(self) -> ReadEnd:
        """``FRAMES`` when the reading has all its strips, ``TIME`` when its frames stopped coming first."""
        if len(self.crops) >= READ_FRAMES:
            return ReadEnd.FRAMES
        return ReadEnd.TIME


def next_low_checks(low_checks: int, score: float) -> int:
    """Consecutive strip checks below ``STRIP_THRESHOLD``, counting this one (0 once it scores again)."""
    if score >= STRIP_THRESHOLD:
        return 0
    return low_checks + 1
