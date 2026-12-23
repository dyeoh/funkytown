"""Which figure tracker plays, and what happens when it fails: ``paths`` (``paths.py``) or ``filter`` (``tracker.py``).

The path tracker plays unless the caller's setting says otherwise (the owner's word, 2026-12-18).
Three live rounds of that day, all played by the filter: one failed, and replayed with live timing the
filter lost the figure in every run of it and of a second round that had passed, while the path
tracker stayed on; the owner watched both replays. Should the path tracker raise in the middle of a
round, the filter goes on from its last point: a round has one try.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maple_core.logging import get_logger

from .field import SCALE, AimState, Earlier, Mask, Picture, Point
from .paths import PathTracker
from .tracker import FigureTracker

log = get_logger(__name__)

PATHS_DEFAULT = True
FILTER, PATHS = "filter", "paths"
KINDS = (FILTER, PATHS)


def kind_for(*, paths_tracker: object = PATHS_DEFAULT) -> str:
    """The name of the tracker that plays the rounds, given the setting (any true value: the path tracker)."""
    return PATHS if paths_tracker else FILTER


class SafeTracker:
    """The path tracker, and the filter from the moment the path tracker fails.

    What it does not have itself (``launched``, ``aim_state``, ``snapshot``, ...) is the active
    tracker's. ``on_failure`` hears why the path tracker gave up, before the filter goes on; without it
    the failure is logged. Not both: the legacy bot does not configure the package's logging, whose
    traceback would then go to its standard output, in characters that stream may refuse.
    """

    def __init__(
        self,
        lock_xy: Point,
        lock_mask: Mask,
        t0: float,
        *,
        first: type[PathTracker] = PathTracker,
        fallback: type[FigureTracker] = FigureTracker,
        on_failure: Callable[[str], None] | None = None,
    ) -> None:
        self._mask, self._fallback, self._on_failure = lock_mask, fallback, on_failure
        self._state: AimState | None = None  # the path tracker's last, once it had launched ...
        self._state_at, self._fields = t0, 0  # ... when, and the fields it used
        self.error: str | None = None
        self.active: PathTracker | FigureTracker
        try:
            self.active = first(lock_xy, lock_mask, t0)
        except Exception as error:  # noqa: BLE001 (any failure: the round goes on; _note says or logs it)
            self.active = fallback(lock_xy, lock_mask, t0)
            self._note(error)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.__dict__["active"], name)

    @property
    def fields(self) -> int:
        """Distinct fields consumed, by both trackers together."""
        return self._fields + self.active.fields

    def update(self, play_bgr: Picture, t: float, earlier: Earlier = ()) -> Point:
        """One frame -> the cursor point (play px)."""
        if self.error is not None:
            return self.active.update(play_bgr, t, earlier)
        try:
            point = self.active.update(play_bgr, t, earlier)
            if isinstance(self.active, PathTracker) and self.active.launched:
                self._state, self._state_at = self.active.aim_state(), self.active.t
        except Exception as error:  # noqa: BLE001 (any failure: the round goes on; _note says or logs it)
            self._note(error)
            return self._hand_over(t).update(play_bgr, t, earlier)
        return point

    def counters(self) -> dict[str, Any]:
        """The active tracker's, and why the path tracker gave up."""
        return {**self.active.counters(), "fallback": self.error}

    def _hand_over(self, t: float) -> FigureTracker:
        failed = self.active
        self._fields = failed.fields
        if self._state is not None:
            tracker = self._fallback.taking_over(self._mask, self._state, t, t - self._state_at)
        else:  # the target has not moved yet: the filter's own start
            lock = failed.start.lock_xy if isinstance(failed, PathTracker) else failed.pf.lock_xy
            tracker = self._fallback((lock[0] / SCALE, lock[1] / SCALE), self._mask, t)
        self.active = tracker
        return tracker

    def _note(self, error: Exception) -> None:
        """Called while ``error`` is handled: keeps the reason and tells the caller, or the log without one."""
        self.error = f"{type(error).__name__}: {error}"
        if self._on_failure is None:
            log.exception("solver.figure_paths_failed", launched=self._state is not None)
        else:
            self._on_failure(self.error)


def make_tracker(
    lock_xy: Point,
    lock_mask: Mask,
    t0: float,
    kind: str = PATHS,
    *,
    safe: Callable[[Point, Mask, float], SafeTracker] = SafeTracker,
    alone: Callable[[Point, Mask, float], FigureTracker] = FigureTracker,
) -> SafeTracker | FigureTracker:
    """The tracker of ``kind`` for a fresh lock-on: ``safe`` makes the path tracker's, ``alone`` the filter's."""
    make = safe if kind == PATHS else alone
    return make(lock_xy, lock_mask, t0)
