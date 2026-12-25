"""One watcher at work: when it is due, what its look costs, and what of it is news."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from maple_core.logging import get_logger
from maple_core.timing import Clock
from maple_solver.manifest import ModelError
from maple_vision.assets.registry import AssetError

from ..api.throttle import Throttle
from ..runtime.turns import TurnFigures, TurnTimes
from .kit import Kit
from .looks import Look
from .plans import Plan
from .sights import Ended, Presence, Sighting
from .views import View

log = get_logger(__name__)

NOT_THE_PINNED = (AssetError, ModelError, OSError, ValueError)  # an installation that is not complete


@dataclass(frozen=True, slots=True)
class EyeFacts:
    """What other threads may know of a watcher. Replaced whole."""

    name: str
    on: bool = False  # it looks when it is due
    failed: bool = False  # it should, and cannot: a picture or a model is missing or is not the pinned one
    looked_at: float | None = None  # when its last look began, on the watchers' clock
    figures: TurnFigures = field(default_factory=TurnFigures)  # of its looks


class Eye:
    """A watcher. It belongs to the watcher thread; others read ``facts``."""

    def __init__(self, plan: Plan, clock: Clock) -> None:
        self.plan = plan
        self._clock = clock
        self._look: Look | None = None
        self._presence = Presence(plan.name, plan.gone_s)
        self._times = TurnTimes(clock)
        self._throttle = Throttle(clock)
        self._due_at = clock.now()
        self._frame_seq = 0  # of the frame it looked at last
        self.facts = EyeFacts(plan.name)

    @property
    def current(self) -> Sighting | None:
        """What it sees, or has seen a moment ago."""
        return self._presence.current

    def open(self, kit: Kit) -> None:
        """Load what it needs. When that cannot be done it is off, and says so once."""
        self._look, reason = None, ""
        try:
            self._look = self.plan.load(kit)
        except NOT_THE_PINNED as exc:
            reason = f"{type(exc).__name__}: {exc}"
        except Exception:
            log.exception("watch.watcher_failed_to_load", watcher=self.plan.name)
        if reason:
            log.error("watch.watcher_off", watcher=self.plan.name, reason=reason)
        self.facts = EyeFacts(self.plan.name, on=self._look is not None, failed=self._look is None)

    def is_due(self, view: View) -> bool:
        """True when it is its turn, and there is something it has not looked at."""
        if self._look is None or view.now < self._due_at:
            return False
        return not self.plan.needs_frame or view.frame_seq not in (0, self._frame_seq)

    def look(self, view: View, tell: Callable[[Ended], None]) -> None:
        """Look once. ``current`` is then what it sees; ``tell`` hears of a sighting that is over."""
        look, began = self._look, self._clock.now()
        if look is None:
            return
        self._due_at, self._frame_seq = view.now + self.plan.every_s, view.frame_seq
        try:
            sight = look.look(view)
        except Exception:
            count = self._throttle.count("look_failed")
            if count:
                log.exception("watch.look_failed", watcher=self.plan.name, failed_count=count)
            sight = None
        self._times.add(self._clock.now() - began)
        ended = (
            self._presence.missed(view.now)
            if sight is None
            else self._presence.seen(sight, view.frame_seq or None, view.now, view.at)
        )
        if ended is not None:
            tell(ended)
        self.facts = EyeFacts(self.plan.name, on=True, looked_at=began, figures=self._times.figures)
