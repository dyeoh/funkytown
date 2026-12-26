"""The watcher thread: it takes the newest frame and gives every watcher that is due its turn (ADR-0003).

It is neither the capture worker, which must be done with a frame before the next one comes, nor the
bot thread, which must be free. Nothing is queued: a pass that takes long is followed by one over the
frame that is newest then, and what came between was not looked at.

A pass gives every quick watcher that is due its turn, and at most one of the dear ones: the one that
has waited longest. The others stay due, and the next pass follows at once. So a quick watcher waits
for one dear look at most.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection
from dataclasses import replace

from maple_core.errors import AbortedError, MapleError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, sleep

from ..api.throttle import Throttle
from ..runtime.lanes import Intent, IntentLanes, Lane
from ..runtime.turns import TurnFigures, TurnTimes
from .eye import Eye, EyeFacts
from .kit import Kit
from .plans import Plan
from .sights import Ended
from .views import View, Views

log = get_logger(__name__)

THREAD_NAME = "watchers"
WATCHERS_FAILED = "watchers_failed"  # the intent that says the thread has died
FAILED_PAUSE_S = 0.25  # after a pass that failed, which may fail again at once


class WatchersError(MapleError):
    """The watchers were started before, or stopped before they were started."""


class Watchers:
    """The thread and its watchers. ``start`` and ``stop`` belong to the agent's owner; tests call ``run_pass``.

    ``answered`` gives the number of the last sighting of a watcher that the bot thread has answered.
    Until it has, the watcher's intent is handed in again in every pass, with all that is not answered:
    a sighting that was flushed, found its lane full, or ended meanwhile is not lost.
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
        self._turn = threading.Lock()  # starting and stopping take turns
        self._started = False
        self._dead = False  # the thread has ended and nobody stopped it
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)

    # --- its owner --------------------------------------------------------------------------

    def start(self) -> None:
        """Run on a thread of its own, which first loads the pictures and models.

        Once only, and not after ``stop``: else ``WatchersError``. With every watcher switched off
        there is no thread.
        """
        with self._turn:
            if self._started or self._abort.fired:
                raise WatchersError(
                    "the watchers were started already" if self._started else "the watchers were stopped"
                )
            self._started = True
            if self._eyes:
                self._thread.start()
            else:
                log.info("watch.all_switched_off")

    def stop(self, timeout_s: float) -> bool:
        """End the thread and wait for it; False when a look outlasts ``timeout_s``. At any time, from any thread."""
        self._abort.fire("the agent is stopping")
        with self._turn:  # a start that is under way has its thread, or none, once this is ours
            if self._thread.ident is None:
                return True
        self._thread.join(max(0.0, timeout_s))
        return not self._thread.is_alive()

    # --- any thread -------------------------------------------------------------------------

    @property
    def facts(self) -> tuple[EyeFacts, ...]:
        """Every watcher as it stands. When the thread has died none of them looks."""
        facts = tuple(eye.facts for eye in self._eyes)
        return tuple(replace(one, on=False, failed=True) for one in facts) if self._dead else facts

    @property
    def pass_figures(self) -> TurnFigures:
        """How long the passes take in which at least one watcher looked."""
        return self._times.figures

    @property
    def off(self) -> tuple[str, ...]:
        """The watchers that should look and cannot."""
        return tuple(facts.name for facts in self.facts if facts.failed)

    @property
    def models_missing(self) -> tuple[str, ...]:
        """The models that could not be loaded, and without which their watchers look all the same."""
        return self._kit.models_missing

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

    def run_pass(self, view: View) -> bool:
        """Give the watchers their turns on ``view``, and hand in what the bot thread does not know.

        True when a dear watcher is still due: another pass should follow at once.
        """
        due = [eye for eye in self._eyes if eye.is_due(view)]
        dear = sorted((eye for eye in due if eye.plan.dear), key=lambda eye: eye.due_at)
        looking = [eye for eye in due if not eye.plan.dear] + dear[:1]
        began = self._clock.now()
        for eye in looking:
            self._isolated(eye, lambda eye=eye: eye.look(view, _log_ended))
        for eye in self._eyes:
            if eye not in looking:
                self._isolated(eye, lambda eye=eye: eye.rest(view, _log_ended))
        if looking:
            self._times.add(self._clock.now() - began)
        return len(dear) > 1

    def _isolated(self, eye: Eye, turn: Callable[[], None]) -> None:
        """One watcher's part of a pass, and its sightings handed in. What fails in it costs no other watcher."""
        self._abort.check()
        try:
            turn()
        except AbortedError:
            raise
        except Exception:
            count = self._throttle.count(f"turn {eye.plan.name}")
            if count:
                log.exception("watch.turn_failed", watcher=eye.plan.name, failed_count=count)
        try:
            self._hand_in(eye)
        except Exception:
            count = self._throttle.count(f"hand in {eye.plan.name}")
            if count:
                log.exception("watch.hand_in_failed", watcher=eye.plan.name, failed_count=count)

    def _hand_in(self, eye: Eye) -> None:
        sightings = eye.unanswered(self._answered(eye.plan.name))
        if sightings is not None:
            self._lanes.submit(Intent(eye.plan.name, eye.plan.lane, sightings))

    def _run(self) -> None:
        try:
            self.load()
            more = False
            while True:
                more = self._guarded_pass(at_once=more)
        except AbortedError:
            log.info("watch.ended")
        except Exception:
            log.exception("watch.thread_failed")
        finally:
            if not self._abort.fired:
                self._dead = True
                self._lanes.submit(Intent(WATCHERS_FAILED, Lane.CRITICAL))

    def _guarded_pass(self, *, at_once: bool) -> bool:
        """A pass that cannot end the thread: an unexpected error costs the pass. True when another should follow."""
        try:
            return self.run_pass(self._views.newest() if at_once else self._views.next(self._abort))
        except AbortedError:
            raise
        except Exception:
            count = self._throttle.count("pass_failed")
            if count:
                log.exception("watch.pass_failed", failed_count=count)
            sleep(FAILED_PAUSE_S, self._abort, self._clock)
            return False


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
