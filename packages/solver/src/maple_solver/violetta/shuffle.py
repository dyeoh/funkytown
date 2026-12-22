"""One whole shuffle decided: the global fit's answer, or the two passes' when it has none.

The fit (``moves.fit_moves``) joins tracklets into four straight walks from the start slots to
the end slots. The two greedy passes it replaced (``two_pass``) answer only if it finds no
mapping or fails: the answer window is open, and any answer beats none.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from maple_core.logging import get_logger

from .moves import Moves, fit_moves
from .stage import REST_Y, SLOT_CENTRES, Frame, Mapping, motion_only
from .two_pass import pin_two_pass

log = get_logger(__name__)

MARGIN_CAP = 999.0  # a mapping with no rival at all still gets a finite margin (it goes into JSON)

FitShuffle = Callable[[Sequence[Frame], Sequence[float], float], Moves | None]


@dataclass(frozen=True)
class Pinned:
    """The answer for one shuffle."""

    mapping: Mapping  # the figure in start slot s ends in slot mapping[s]
    margin: float  # cost of the 2nd best mapping - best (px): low = unsure
    moves: Moves | None = None  # the global fit's whole answer; None when the two passes answered


def pin_shuffle(
    frames: Sequence[Frame],
    *,
    fit: FitShuffle = fit_moves,
    on_failure: Callable[[Exception], None] | None = None,
) -> Pinned:
    """Decide one shuffle's ``frames``.

    ``fit`` is the global fit (the legacy adapter gives its own name for it). ``on_failure`` hears
    what stopped it, before the two passes answer.
    """
    try:
        moves = fit(motion_only(frames), SLOT_CENTRES, REST_Y)
    except Exception as error:  # the answer window is open: any answer beats none
        log.exception("solver.violetta_fit_failed", frame_count=len(frames))
        if on_failure is not None:
            on_failure(error)
        moves = None
    if moves is None:
        mapping, margin = pin_two_pass(frames)
        return Pinned(mapping, margin)
    return Pinned(moves.mapping, float(min(moves.margin, MARGIN_CAP)), moves)
