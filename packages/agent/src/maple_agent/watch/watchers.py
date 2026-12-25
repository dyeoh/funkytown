"""The watcher thread: it takes the newest frame and gives every watcher that is due its turn (ADR-0003).

It is neither the capture worker, which must be done with a frame before the next one comes, nor the
bot thread, which must be free. Nothing is queued: a pass that takes long is followed by one over the
frame that is newest then, and what came between was not looked at.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection

from maple_core.errors import AbortedError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, sleep

from ..api.throttle import Throttle
from ..runtime.lanes import Intent, IntentLanes
from ..runtime.turns import TurnFigures, TurnTimes
from .eye import Eye, EyeFacts
from .kit import Kit
from .plans import Plan
from .sights import Ended
from .views import View, Views

log = get_logger(__name__)

THREAD_NAME = "watchers"
FAILED_PAUSE_S = 0.25  # after a pass that failed, which may fail again at once


class Watchers:
    """The thread and its watchers. ``start`` and ``stop`` belong to the agent's owner; tests call ``run_pass``.

    ``answered`` gives the number of the last sighting of a watcher that the bot thread has answered.
    Until it has, the same intent is handed in again on every look: the lanes keep one for each name,
    and one that was flushed meanwhile, or found its lane full, is not lost.
    """

    def __init__(
        self,
        plans: Collection[Plan],
        kit: Kit,
        views: Views,
        lanes: IntentLanes,
        answered: Callable[[str], int],
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._kit = kit
        self._views = views
        self._lanes = lanes
        self._answered = answered
        self._clock = clock
        self._eyes = tuple(Eye(plan, clock) for plan in plans)
        self._abort = AbortToken()
        self._throttle = Throttle(clock)
        self._times = TurnTimes(clock)
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)

    # --- its owner --------------------------------------------------------------------------

    def start(self) -> None:
        """Run on a thread of its own, which first loads the pictures and models. Once only."""
        self._thread.start()

    def stop(self, timeout_s: float) -> bool:
        """End the thread and wait for it; False when a look outlasts ``timeout_s``. Safe before ``start``."""
        self._abort.fire("the agent is stopping")
        if self._thread.ident is None:
            return True
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    # --- any thread -------------------------------------------------------------------------

    @property
    def facts(self) -> tuple[EyeFacts, ...]:
        """Every watcher as it stands."""
        return tuple(eye.facts for eye in self._eyes)

    @property
    def pass_figures(self) -> TurnFigures:
        """How long the passes take in which at least one watcher looked."""
        return self._times.figures

    @property
    def off(self) -> tuple[str, ...]:
        """The watchers that should look and cannot."""
        return tuple(eye.facts.name for eye in self._eyes if eye.facts.failed)

    def idle_s(self) -> float | None:
        """Seconds since any watcher last looked; None before the first look."""
        looked = [facts.looked_at for facts in self.facts if facts.looked_at is not None]
        return self.since(max(looked)) if looked else None

    def since(self, looked_at: float) -> float:
        """Seconds since a moment on the watchers' clock."""
        return max(0.0, self._clock.now() - looked_at)

    # --- the thread -------------------------------------------------------------------------

    def load(self) -> None:
        """Load what the watchers need. On the watcher thread, before the first pass."""
        for eye in self._eyes:
            self._abort.check()
            eye.open(self._kit)
        log.info(
            "watch.started",
            watchers=[eye.plan.name for eye in self._eyes if eye.facts.on],
            off=list(self.off),
        )

    def run_pass(self, view: View) -> None:
        """Give each watcher that is due its turn on ``view``, and hand in what the bot thread does not know."""
        due = [eye for eye in self._eyes if eye.is_due(view)]
        if not due:
            return
        began = self._clock.now()
        for eye in due:
            self._abort.check()
            eye.look(view, _log_ended)
            self._hand_in(eye)
        self._times.add(self._clock.now() - began)

    def _hand_in(self, eye: Eye) -> None:
        sighting = eye.current
        if sighting is not None and sighting.number > self._answered(eye.plan.name):
            self._lanes.submit(Intent(eye.plan.name, eye.plan.lane, sighting))

    def _run(self) -> None:
        try:
            self.load()
            while True:
                self._guarded_pass()
        except AbortedError:
            log.info("watch.ended")
        except Exception:
            log.exception("watch.thread_failed")

    def _guarded_pass(self) -> None:
        """A pass that cannot end the thread: an unexpected error costs the pass."""
        try:
            self.run_pass(self._views.next(self._abort))
        except AbortedError:
            raise
        except Exception:
            count = self._throttle.count("pass_failed")
            if count:
                log.exception("watch.pass_failed", failed_count=count)
            sleep(FAILED_PAUSE_S, self._abort, self._clock)


def _log_ended(ended: Ended) -> None:
    """One line for a sighting that is over: how long it was there."""
    log.info(
        "watch.sighting_ended",
        watcher=ended.sighting.watcher,
        what=ended.sighting.sight.what.value,
        number=ended.sighting.number,
        frame_seq=ended.sighting.frame_seq,
        lasted_s=round(ended.lasted_s, 1),
        look_count=ended.look_count,
    )
