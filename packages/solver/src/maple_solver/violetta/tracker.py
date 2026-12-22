"""The target's slot, turn by turn, from the crops of the Violetta window.

MapleSEA's shuffle is a ~4.4 s choreography: the figures turn their backs, go to their own
depth (small at the back, big in front), walk in a straight line to their new slot, cross, and
settle back in the slots. The game draws the select buttons cyan only while it takes the
answer, so a turn's shuffle is everything between two answer windows. Each frame's figures are
buffered; when the buttons turn cyan the buffered shuffle is decided (``shuffle.pin_shuffle``)
and her slot follows the mapping. Her start slot is read before the first shuffle (``reveal``).

Results (2026-12-10): the three recorded real rounds replayed, 12 of 12 turns as the game had
them, lowest margin 54. Among them the turn that failed live on Maple (2026-12-09 18:25), which
the network never saw in training.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from maple_core.logging import get_logger

from .reveal import RevealReader
from .shuffle import Pinned, pin_shuffle
from .stage import SLOT_CENTRES, Figure, Frame, Mapping, off_slot
from .window import Picture, buttons_active, window_present

log = get_logger(__name__)

CYAN_FRAMES = 2  # cyan buttons this many frames in a row: the answer window
MOTION_RUN = 3  # moving frames in a row: the first shuffle has started (reveal over)
FIT_WINDOW_S = 6.5  # frames before the answer window that belong to its shuffle (~4.4 s + rest)
SETTLE_S = 0.3  # after an answer window closes the figures still rest this long
MIN_SHUFFLE_S = 2.5  # a shorter buffer is no shuffle (a one-frame cyan flicker): ignored
MAX_TURN_GAP_S = 8.0  # answer windows further apart than this: one was missed, her slot is lost


class Finder(Protocol):
    """What the tracker needs to see figures: a ``figures.FigureFinder``, or a stand-in."""

    def figures(self, window: Picture, t: float | None = None, /) -> Sequence[Figure]:
        """The figures in this crop, taken at ``t``."""
        ...


@dataclass
class TurnResult:
    """One turn's answer."""

    turn: int
    slot: int | None  # where she is; None when her slot is not known: do not click
    moves: list[Mapping]  # [mapping]: the figure in start slot s ends in slot mapping[s]
    margin: float  # 2nd best pairing cost - best (px): low = unsure
    missed_gap_s: float | None = None  # an answer window was missed: this long since the last one


class ViolettaTracker:
    """The target's slot, turn by turn. Feed window crops in time order."""

    def __init__(
        self,
        finder: Finder,
        start_slot: int | None = None,
        reveal: RevealReader | None = None,
        frame_sprite: Picture | None = None,
        *,
        pin: Callable[[Sequence[Frame]], Pinned] = pin_shuffle,
    ) -> None:
        self.finder = finder
        self.frame_sprite = frame_sprite  # the window's frame (back1, BGRA): crops without it are skipped
        self.slot = start_slot
        self.reveal = reveal  # reads the start slot when start_slot is None
        self.turn = 0
        self.results: list[TurnResult] = []
        self._pin = pin
        self._frames: list[Frame] = []  # since the last answer window
        self._active = False
        self._closed_t: float | None = None  # when the last answer window closed
        self._cyan_streak = 0
        self._moving_streak = 0
        self._reveal_open = True  # read the reveal until the figures start moving

    def update(self, window: Picture, t: float) -> TurnResult | None:
        """One crop, taken at ``t`` (s); a ``TurnResult`` when an answer window opens, else None."""
        if self.frame_sprite is not None and not window_present(window, self.frame_sprite):
            return None  # the window has gone (e.g. the "passed" dialog's cyan OK)
        figures = self.finder.figures(window, t)  # every frame: the network needs consecutive ones
        self._cyan_streak = self._cyan_streak + 1 if buttons_active(window) else 0
        if self._cyan_streak >= CYAN_FRAMES:  # one cyan frame (a particle) is not the answer
            return self._answer_window(t)
        if self._active:  # the answer window just closed
            self._active = False
            self._closed_t = t
        self._watch_reveal(window, figures)
        if self._closed_t is None or t >= self._closed_t + SETTLE_S:
            self._frames.append((t, figures))
        return None

    def _answer_window(self, t: float) -> TurnResult | None:
        """The buttons are cyan: decide the shuffle on the first such frame."""
        if self._active:
            return None
        self._active = True
        return self._close_shuffle(t)

    def _watch_reveal(self, window: Picture, figures: Sequence[Figure]) -> None:
        """Before the first shuffle: read the reveal, until the figures have moved for ``MOTION_RUN`` frames."""
        self._moving_streak = self._moving_streak + 1 if off_slot(figures) else 0
        if self._moving_streak >= MOTION_RUN:
            self._reveal_open = False  # the first shuffle has started
        if self.turn == 0 and self.slot is None and self.reveal is not None and self._reveal_open:
            self.reveal.update(window, SLOT_CENTRES)

    def _close_shuffle(self, cyan_t: float) -> TurnResult | None:
        frames, self._frames = self._frames, []
        frames = [frame for frame in frames if frame[0] >= cyan_t - FIT_WINDOW_S]
        if not frames or frames[-1][0] - frames[0][0] < MIN_SHUFFLE_S:
            return None  # no shuffle before this cyan (a flicker): not a turn
        pinned = self._pin(frames)
        if self.slot is None and self.reveal is not None and self.turn == 0:
            self.slot = self.reveal.slot()
        missed_gap_s = self._missed_gap(cyan_t)
        if missed_gap_s is not None:
            self.slot = None  # her slot is lost: never click a stale guess
        if self.slot is not None:
            self.slot = pinned.mapping[self.slot]
        result = TurnResult(self.turn, self.slot, [pinned.mapping], pinned.margin, missed_gap_s)
        self.turn += 1
        self.results.append(result)
        log.info(
            "solver.violetta_turn",
            turn=result.turn,
            slot=result.slot,
            mapping=pinned.mapping,
            margin=round(pinned.margin, 1),
            missed_gap_s=None if missed_gap_s is None else round(missed_gap_s, 1),
        )
        return result

    def _missed_gap(self, cyan_t: float) -> float | None:
        """Seconds since the last answer window when that is too long for one shuffle, else None."""
        if self.turn == 0 or self._closed_t is None:
            return None
        gap_s = cyan_t - self._closed_t
        return gap_s if gap_s > MAX_TURN_GAP_S else None
