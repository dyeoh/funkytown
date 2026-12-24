"""The bot thread: the loop that owns the agent's state and is alone in using its input (ADR-0003).

One turn: let go of every key if something critical has come in, answer it if so; else look at the
world, move the state machine, run one waiting command or, when there is none, one intent; then
publish a snapshot if anything has changed or none was published for a while. Between two turns
the loop waits, and a CRITICAL intent ends that wait at once.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from maple_contracts.api.v1 import BotState, PlayerMoved, StateChanged
from maple_core.bus import EventBus
from maple_core.errors import AbortedError, WaitTimeoutError
from maple_core.fsm import StateChange, StateMachine
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep

from ..api.throttle import Throttle
from ..control import ControlSurface
from ..control.surface import utc_now
from .inputs import AgentInput
from .lanes import Intent, IntentLanes, Lane
from .states import Trigger
from .status import StatusReport
from .turns import TurnTimes
from .world import WorldModel

log = get_logger(__name__)

THREAD_NAME = "bot"
Act = Callable[[Intent, AbortToken], None]
"""Answers one intent, on the bot thread. It passes the token to every wait, and lets an ``AbortedError`` through."""

DOWN_TO = MappingProxyType(
    {BotState.PAUSED: Lane.CRITICAL, BotState.ERROR: Lane.CRITICAL, BotState.ENABLED: Lane.GAMEPLAY}
)
"""The last lane that is served in a state; RECOVERY where nothing is said."""


@dataclass(frozen=True, slots=True)
class LoopSettings:
    """Timings of the loop. Constants, not settings."""

    poll_s: float = 0.01  # between two turns: how long a command waits at most
    heartbeat_s: float = 1.0  # a snapshot at least this often, so that a reader sees the loop is alive
    failed_pause_s: float = 0.25  # after a turn that failed, which may fail again at once


@dataclass(frozen=True, slots=True)
class BotParts:
    """What the bot thread works with."""

    fsm: StateMachine[BotState]
    world: WorldModel
    status: StatusReport
    lanes: IntentLanes
    surface: ControlSurface
    input: AgentInput
    bus: EventBus
    clock: Clock = SYSTEM_CLOCK
    utc_now: Callable[[], datetime] = utc_now
    acts: Mapping[str, Act] = field(default_factory=dict[str, Act])  # by the intent's name


class BotLoop:
    """The thread. ``start`` and ``stop`` belong to whoever owns the agent; tests call ``turn`` themselves."""

    def __init__(self, parts: BotParts, settings: LoopSettings | None = None) -> None:
        self._parts = parts
        self._settings = settings or LoopSettings()
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._throttle = Throttle(parts.clock)
        self._published: tuple[object, ...] | None = None
        self._publish_by = 0.0
        self._player = parts.world.player
        self.times = TurnTimes(parts.clock)
        parts.fsm.on_change(self._on_state)

    # --- its owner --------------------------------------------------------------------------

    def start(self) -> None:
        """Run the loop on its thread. Once only."""
        self._thread.start()

    def stop(self, deadline: Deadline) -> bool:
        """End the loop and wait for it; False when a step does not end by ``deadline``. Safe before ``start``."""
        self._parts.lanes.close()
        if self._thread.ident is None:
            return True
        self._thread.join(deadline.remaining())
        if self._thread.is_alive():
            log.error("bot.thread_stuck")
            return False
        return True

    # --- the thread -------------------------------------------------------------------------

    def _run(self) -> None:
        self._parts.input.backend.claim()
        log.info("bot.loop_started")
        try:
            while not self._parts.lanes.closed:
                self._guarded_turn()
        finally:
            self._parts.input.guard.release_all()
            log.info("bot.loop_ended")

    def _guarded_turn(self) -> None:
        """A turn and the wait after it. An error nobody expected ends the turn, not the loop, and is the state."""
        lanes = self._parts.lanes
        try:
            self.turn()
        except Exception:
            self._fail()
            count = self._throttle.count("turn_failed")
            if count:
                log.exception("bot.turn_failed", failed_count=count)
            self._wait(self._settings.failed_pause_s, lanes.closing)
            return
        self._wait(self._settings.poll_s, lanes.abort)

    def _wait(self, seconds: float, abort: AbortToken) -> None:
        try:
            sleep(seconds, abort, self._parts.clock)
        except AbortedError:
            return  # the next turn, or the end of the loop, sees to why

    def _fail(self) -> None:
        self._parts.input.guard.release_all()
        if self._parts.fsm.state is not BotState.ERROR:
            self._parts.fsm.fire(Trigger.FAIL)

    def turn(self) -> None:
        """One turn of the loop, without the wait."""
        parts = self._parts
        started = parts.clock.now()
        if parts.lanes.abort.fired:
            parts.input.guard.release_all()
        critical = parts.lanes.take(Lane.CRITICAL)
        if critical is not None:
            self._answer(critical)
        else:
            self._ordinary()
        self._publish()
        self.times.add(parts.clock.now() - started)

    def _ordinary(self) -> None:
        parts = self._parts
        parts.world.look()
        self._follow_world()
        if parts.surface.run_next(parts.lanes.abort):
            return
        intent = parts.lanes.take(DOWN_TO.get(parts.fsm.state, Lane.RECOVERY))
        if intent is not None:
            self._answer(intent)

    def _follow_world(self) -> None:
        """Move the state machine to what the last look has shown, one step after the other."""
        fsm, world = self._parts.fsm, self._parts.world
        seen = (
            (Trigger.WINDOW_LOST, not world.has_window),
            (Trigger.WINDOW_FOUND, world.has_window),
            (Trigger.GAME_SEEN, world.has_window and world.player is not None),
        )
        for trigger, so in seen:
            if so and fsm.can_fire(trigger):
                fsm.fire(trigger)

    def _answer(self, intent: Intent) -> None:
        """Run what answers ``intent``. However it ends, a step that did not end well holds no key."""
        act = self._parts.acts.get(intent.name)
        if act is None:
            log.info("bot.intent_ignored", intent=intent.name, lane=intent.lane.name.lower())
            return
        try:
            act(intent, self._parts.lanes.abort)
        except AbortedError as exc:
            self._parts.input.guard.release_all()
            log.info("bot.step_aborted", intent=intent.name, reason=exc.reason)
        except WaitTimeoutError as exc:
            self._parts.input.guard.release_all()
            log.warning("bot.step_timed_out", intent=intent.name, detail=str(exc))

    # --- what others see --------------------------------------------------------------------

    def _on_state(self, change: StateChange[BotState]) -> None:
        now = self._parts.utc_now()
        self._parts.status.state_changed(now)
        previous, current = change.previous, change.current
        log.info("bot.state_changed", previous=previous.value, current=current.value, trigger=str(change.trigger))
        self._parts.bus.publish(StateChanged(ts=now, previous=previous, current=current, trigger=str(change.trigger)))

    def _publish(self) -> None:
        parts = self._parts
        player = parts.world.player
        if player is not self._player:
            self._player = player
            if player is not None:
                parts.bus.publish(PlayerMoved(ts=parts.utc_now(), position=player))
        facts, now = parts.status.facts(), parts.clock.now()
        if facts == self._published and now < self._publish_by:
            return
        parts.surface.publish_snapshot(parts.status.build)
        self._published, self._publish_by = facts, now + self._settings.heartbeat_s
