"""The bot thread: the loop that owns the agent's state and is alone in using its input (ADR-0003).

One turn: answer what is CRITICAL, if something is; else look at the world, move the state on, run
one waiting command or, when there is none, answer one intent. Then tell what has changed. Between
two turns the loop waits, and a CRITICAL intent ends that wait at once. A step that takes longer
does the loop's work itself, through ``StepContext.tick``.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from maple_contracts.api.v1 import BotCommand, BotState
from maple_core.errors import AbortedError, WaitTimeoutError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, sleep

from ..api.throttle import Throttle
from ..control import ControlSurface
from .inputs import AgentInput
from .lanes import Intent, IntentLanes, Lane
from .states import StateKeeper
from .steps import Act, StepContext
from .stop import StopRequest
from .telling import Telling
from .turns import TurnTimes
from .world import WorldModel

log = get_logger(__name__)

THREAD_NAME = "bot"
CRITICAL_RUN = 4  # after this many CRITICAL intents in a row one command has its turn
DOWN_TO = MappingProxyType(
    {BotState.PAUSED: Lane.CRITICAL, BotState.ERROR: Lane.CRITICAL, BotState.ENABLED: Lane.GAMEPLAY}
)
"""The last lane that is served in a state; RECOVERY where nothing is said."""
ENDS_ANY_STEP = frozenset({BotCommand.STOP})
SERVED_IN_A_STEP = frozenset({BotCommand.STOP, BotCommand.PAUSE, BotCommand.RESUME})
"""For a step that is not CRITICAL. ``resume`` changes nothing there, but keeps its place before a ``pause``."""


@dataclass(frozen=True, slots=True)
class LoopSettings:
    """Timings of the loop. Constants, not settings."""

    poll_s: float = 0.01  # between two turns: how long a command waits when no step is running
    failed_pause_s: float = 0.25  # after a turn that failed, which may fail again at once


@dataclass(frozen=True, slots=True)
class BotParts:
    """What the bot thread works with."""

    state: StateKeeper
    world: WorldModel
    telling: Telling
    lanes: IntentLanes
    surface: ControlSurface
    input: AgentInput
    stop: StopRequest
    clock: Clock = SYSTEM_CLOCK
    acts: Mapping[str, Act] = field(default_factory=dict[str, Act])  # who answers, by the intent's name

    def __post_init__(self) -> None:
        object.__setattr__(self, "acts", MappingProxyType(dict(self.acts)))


class BotLoop:
    """The thread. ``start`` and ``stop`` belong to whoever owns the agent; tests call ``turn`` themselves."""

    def __init__(self, parts: BotParts, settings: LoopSettings | None = None) -> None:
        self._parts = parts
        self._settings = settings or LoopSettings()
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._throttle = Throttle(parts.clock)
        self._criticals = 0  # answered in a row
        self.times = TurnTimes(parts.clock)

    # --- its owner --------------------------------------------------------------------------

    def start(self) -> None:
        """Run the loop on its thread. Once only."""
        self._thread.start()

    def stop(self, timeout_s: float) -> bool:
        """End the loop and wait for it; False when a step does not end within ``timeout_s``. Safe before ``start``."""
        self._parts.lanes.close()
        if self._thread.ident is None:
            return True
        self._thread.join(timeout_s)
        if self._thread.is_alive():
            log.error("bot.thread_stuck")
            return False
        return True

    # --- the thread -------------------------------------------------------------------------

    def _run(self) -> None:
        """The loop. When it ends without being stopped, the agent is asked to stop: it is nothing without it."""
        parts = self._parts
        try:
            parts.input.backend.claim()
            log.info("bot.loop_started")
            while not parts.lanes.closed:
                self.guarded_turn()
        except Exception:
            parts.stop.ask("bot_thread_failed", failed=True)
            log.exception("bot.thread_failed")
        finally:
            if not parts.lanes.closed:
                parts.stop.ask("bot_thread_ended", failed=True)
            parts.input.let_go()
        log.info("bot.loop_ended")

    def guarded_turn(self) -> None:
        """A turn and the wait after it. An error nobody expected ends the turn, not the loop, and is the state."""
        try:
            self.turn()
        except Exception:
            self._parts.input.let_go()
            self._parts.state.fail()  # when even this fails, the thread ends
            count = self._throttle.count("turn_failed")
            if count:
                log.exception("bot.turn_failed", failed_count=count)
            self._wait(self._settings.failed_pause_s)
            return
        self._wait(self._settings.poll_s)

    def _wait(self, seconds: float) -> None:
        lanes = self._parts.lanes
        ends_it = lanes.closing if self._parts.stop.asked else lanes.alarm  # after a stop nothing answers an alarm
        try:
            sleep(seconds, ends_it, self._parts.clock)
        except AbortedError:
            return  # the next turn, or the end of the loop, sees to why

    def turn(self) -> None:
        """One turn of the loop, without the wait. Nothing once the lanes are closed."""
        parts = self._parts
        if parts.lanes.closed:
            return
        started = parts.clock.now()
        try:
            if parts.stop.asked:  # nothing new is begun; the owner is about to end the loop
                parts.input.let_go()
            else:
                self._work()
            parts.telling.publish()
        finally:
            self.times.add(parts.clock.now() - started)

    def _work(self) -> None:
        lanes = self._parts.lanes
        if self._criticals >= CRITICAL_RUN:
            self._look_and_run(lanes.respite())
            return
        critical = lanes.take(Lane.CRITICAL)
        if critical is not None:
            self._answer(critical)
        elif not self._look_and_run(lanes.alarm):
            intent = lanes.take(DOWN_TO.get(self._parts.state.now, Lane.RECOVERY))
            if intent is not None:
                self._answer(intent)

    def _look_and_run(self, abort: AbortToken) -> bool:
        """Take in the world and run one command; True when one ran."""
        parts = self._parts
        self._criticals = 0
        if parts.lanes.alarm.fired:
            parts.input.let_go()
        parts.state.follow(parts.world.look())
        return parts.surface.run_next(abort)

    def _answer(self, intent: Intent) -> None:
        """Run what answers ``intent``. A CRITICAL one finds no key down; one that does not end well leaves none."""
        parts = self._parts
        if intent.lane is Lane.CRITICAL:
            self._criticals += 1
            parts.input.let_go()
        act = parts.acts.get(intent.name)
        if act is None:
            count = self._throttle.count(f"ignored {intent.name}")
            if count:
                log.info("bot.intent_ignored", intent=intent.name, lane=intent.lane.name.lower(), ignored_count=count)
            return
        step = StepContext(intent.lane, parts.lanes.step_token(intent.lane), self._serve, parts.clock)
        ended_well = False
        try:
            act(intent, step)
            ended_well = not step.abort.fired
        except AbortedError as exc:
            log.info("bot.step_aborted", intent=intent.name, reason=exc.reason)
        except WaitTimeoutError as exc:
            log.warning("bot.step_timed_out", intent=intent.name, detail=str(exc))
        finally:
            if not ended_well:
                parts.input.let_go()

    def _serve(self, step: StepContext) -> None:
        """What a turn does beside its step, for a step that is running: see ``StepContext.tick``."""
        parts = self._parts
        parts.state.follow(parts.world.look())
        critical = step.lane is Lane.CRITICAL
        served = ENDS_ANY_STEP if critical else SERVED_IN_A_STEP
        while parts.surface.run_next(step.abort, served):
            if parts.stop.asked:
                step.abort.fire("stop")
            elif not critical and parts.state.now is BotState.PAUSED:
                step.abort.fire("pause")
        parts.telling.publish()
