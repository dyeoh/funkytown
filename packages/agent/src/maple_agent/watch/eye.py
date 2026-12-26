"""One watcher at work: when it is due, what its look costs, and what of it is news."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from maple_core.errors import AbortedError
from maple_core.logging import get_logger
from maple_core.timing import Clock
from maple_solver.manifest import ModelError
from maple_vision.assets.registry import AssetError
from maple_vision.minimap.tracker import NO_FRAME

from ..api.throttle import Throttle
from ..runtime.turns import TurnFigures, TurnTimes
from .kit import Kit
from .looks import Look
from .plans import Plan
from .sights import Ended, Presence, Sighting, Sightings
from .views import View

log = get_logger(__name__)

NOT_THE_PINNED = (AssetError, ModelError, OSError)  # an installation that is not complete
FAILED_LOOKS = 3  # in a row: then the watcher counts as off
RETRY_S = 5.0  # and looks no more often than this, until a look succeeds
FRAME_GAP_S = 5.0  # without a new frame for so much longer than its pace, a watcher judges the next one afresh
KEPT_SIGHTINGS = 16  # that the bot thread has not answered yet


@dataclass(frozen=True, slots=True)
class EyeFacts:
    """What other threads may know of a watcher. Replaced whole."""

    name: str
    on: bool = False  # it looks when it is due
    failed: bool = False  # it should, and cannot: a wrong picture or model, looks that fail, or a dead thread
    looked_at: float | None = None  # when its last look began, on the watchers' clock
    figures: TurnFigures = field(default_factory=TurnFigures)  # of its looks
    gaps: TurnFigures = field(default_factory=TurnFigures)  # from the beginning of one look to that of the next


class Eye:
    """A watcher. It belongs to the watcher thread; others read ``facts``."""

    def __init__(self, plan: Plan, clock: Clock) -> None:
        self.plan = plan
        self.due_at = clock.now()
        self.facts = EyeFacts(plan.name)
        self._clock = clock
        self._look: Look | None = None
        self._presence = Presence(plan.name, plan.gone_s)
        self._waiting: deque[Sighting] = deque()  # those without an answer
        self._kept = 0  # the number of the last one that was put there
        self._times = TurnTimes(clock)
        self._gaps = TurnTimes(clock)
        self._began: float | None = None  # when its last look did
        self._throttle = Throttle(clock)
        self._frame_seq = NO_FRAME  # of the frame it looked at last
        self._frame_at = clock.now()  # when that was
        self._session = 0  # and the capture session it came from
        self._failures = 0  # in a row

    @property
    def current(self) -> Sighting | None:
        """What it sees, or has seen a moment ago."""
        return self._presence.current

    def open(self, kit: Kit) -> None:
        """Load what it needs. When that cannot be done it is off, and says so once."""
        self._look, reason = None, ""
        try:
            self._look = self.plan.load(kit)
        except AbortedError:
            raise
        except NOT_THE_PINNED as exc:
            reason = f"{type(exc).__name__}: {exc}"
        except Exception:
            log.exception("watch.watcher_failed_to_load", watcher=self.plan.name)
        if reason:
            log.error("watch.watcher_off", watcher=self.plan.name, reason=reason)
        self.facts = EyeFacts(self.plan.name, on=self._look is not None, failed=self._look is None)

    def is_due(self, view: View) -> bool:
        """True when it is its turn, and there is something it has not looked at."""
        if self._look is None or view.now < self.due_at:
            return False
        return not self.plan.needs_frame or self._is_new(view)

    def look(self, view: View, tell: Callable[[Ended], None]) -> None:
        """Look once. ``current`` is then what it sees; ``tell`` hears of a sighting that is over."""
        look, began = self._look, self._clock.now()
        if look is None:
            return
        self._note_gap(began)
        self._next_turn(view)
        if self._is_new(view):
            self._take_frame(look, view)
        try:
            sight = look.look(view)
        except AbortedError:
            raise
        except Exception:
            self._look_failed(view, began)
            count = self._throttle.count("look_failed")
            if count:
                log.exception("watch.look_failed", watcher=self.plan.name, failed_count=count)
            return
        self._times.add(self._clock.now() - began)
        self._look_succeeded(began)
        if sight is None:
            ended = self._presence.missed(view.now)
        else:
            ended = self._presence.seen(sight, view)
            self._keep()
        if ended is not None:
            tell(ended)

    def rest(self, view: View, tell: Callable[[Ended], None]) -> None:
        """A pass in which it does not look. With nothing new to look at, what it saw is not seen either."""
        if self._look is None or not self.plan.needs_frame or self._is_new(view):
            return
        ended = self._presence.missed(view.now)
        if ended is not None:
            tell(ended)

    def unanswered(self, answered: int) -> Sightings | None:
        """Its sightings after number ``answered``, the ended ones too, oldest first; None when there are none."""
        while self._waiting and self._waiting[0].number <= answered:
            self._waiting.popleft()
        return Sightings(self.plan.name, tuple(self._waiting)) if self._waiting else None

    # --- its own ----------------------------------------------------------------------------

    def _is_new(self, view: View) -> bool:
        return view.frame_seq not in (NO_FRAME, self._frame_seq)

    def _next_turn(self, view: View) -> None:
        """The pace is kept over many looks: one that came late is made good by half a pace at most."""
        every_s = self.plan.every_s
        self.due_at = max(self.due_at + every_s, view.now + every_s / 2)

    def _note_gap(self, began: float) -> None:
        """How long nobody has looked for what this watcher sees: its pace, and what the machine adds to it."""
        if self._began is not None:
            self._gaps.add(began - self._began)
        self._began = began

    def _take_frame(self, look: Look, view: View) -> None:
        """A new frame. Of another game, or after a long time without one, what the detector remembers is worthless.

        Only a new game counts for a watcher that needs no frame: it may look at a screen that stands still.
        """
        gap = self.plan.needs_frame and view.now - self._frame_at > self.plan.every_s + FRAME_GAP_S
        if gap or view.session != self._session:
            look.reset()
        self._frame_seq, self._frame_at, self._session = view.frame_seq, view.now, view.session

    def _keep(self) -> None:
        """Remember a sighting that is new, until the bot thread has answered it."""
        current = self._presence.current
        if current is None or current.number <= self._kept:
            return
        self._kept = current.number
        self._waiting.append(current)
        if len(self._waiting) > KEPT_SIGHTINGS:
            lost = self._waiting.popleft()
            count = self._throttle.count("dropped")
            if count:
                log.warning(
                    "watch.sightings_dropped", watcher=self.plan.name, dropped_count=count, last_number=lost.number
                )

    def _look_failed(self, view: View, began: float) -> None:
        """A look that failed has seen nothing and missed nothing."""
        self._times.add(self._clock.now() - began)
        self._presence.unsure(view.now)
        self._failures += 1
        off = self._failures >= FAILED_LOOKS
        if off:
            self.due_at = max(self.due_at, view.now + RETRY_S)
        if self._failures == FAILED_LOOKS:
            log.error("watch.watcher_off", watcher=self.plan.name, reason=f"{FAILED_LOOKS} looks in a row failed")
        self._report(began, off=off)

    def _look_succeeded(self, began: float) -> None:
        if self._failures >= FAILED_LOOKS:
            log.info("watch.watcher_back", watcher=self.plan.name, failed_count=self._failures)
        self._failures = 0
        self._report(began, off=False)

    def _report(self, began: float, *, off: bool) -> None:
        self.facts = EyeFacts(self.plan.name, not off, off, began, self._times.figures, self._gaps.figures)
