"""What the bot thread tells the others: events when something happens, a snapshot when it has changed."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from maple_contracts.api.v1 import BotState, PlayerMoved, StateChanged
from maple_core.bus import EventBus
from maple_core.fsm import StateChange
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock

from ..control import ControlSurface
from ..control.surface import utc_now
from .status import StatusReport
from .world import WorldModel

log = get_logger(__name__)

HEARTBEAT_S = 1.0  # a snapshot at least this often, so that a reader sees the bot thread is alive


class Telling:
    """Publishes for the bot thread, and on it."""

    def __init__(
        self,
        status: StatusReport,
        world: WorldModel,
        surface: ControlSurface,
        bus: EventBus,
        clock: Clock = SYSTEM_CLOCK,
        utc_now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._status = status
        self._world = world
        self._surface = surface
        self._bus = bus
        self._clock = clock
        self._utc_now = utc_now
        self._player = world.seen.player
        self._published: tuple[object, ...] | None = None
        self._publish_by = 0.0

    def state_changed(self, change: StateChange[BotState]) -> None:
        """For the state machine's ``on_change``."""
        now, previous, current, trigger = self._utc_now(), change.previous, change.current, str(change.trigger)
        self._status.state_changed(now)
        log.info("bot.state_changed", previous=previous.value, current=current.value, trigger=trigger)
        self._bus.publish(StateChanged(ts=now, previous=previous, current=current, trigger=trigger))

    def publish(self) -> None:
        """The player's move, if it moved, and a snapshot, if anything has changed or none came for a while."""
        player = self._world.seen.player
        if player != self._player:
            self._player = player
            if player is not None:
                self._bus.publish(PlayerMoved(ts=self._utc_now(), position=player))
        facts, now = self._status.facts(), self._clock.now()
        if facts == self._published and now < self._publish_by:
            return
        self._surface.publish_snapshot(self._status.build)
        self._published, self._publish_by = facts, now + HEARTBEAT_S
