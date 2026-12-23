"""What the control surface costs the bot thread, and a sender (docs/standards/performance.md)."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count

import pytest
from maple_agent.control import Action, CommandContext, CommandRegistry, ControlSurface, LedgerLimits
from maple_agent.control.surface import ControlOptions
from maple_contracts.api.v1 import (
    ActionRequest,
    BotState,
    CaptureInfo,
    CommandEnvelope,
    InputInfo,
    RuneDetected,
    StatusResponse,
)
from maple_contracts.common import ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import NEVER
from maple_devtools.bench import budget_limit, micros_per_call

pytestmark = pytest.mark.bench

NOW = datetime(2026, 12, 23, tzinfo=UTC)
SUBMITS, ROUNDS = 32, 5  # 32 waiting commands are the limit; the last round has 160 in the queue


class Channel(Contract):
    channel: int


def change(_arguments: Channel, _context: CommandContext) -> None:
    return None


def surface(bus: EventBus | None = None) -> ControlSurface:
    room = SUBMITS * ROUNDS
    registry = CommandRegistry(actions=[Action("change_channel", Channel, change)])
    return ControlSurface(registry, bus or EventBus(), ControlOptions(limits=LedgerLimits(queued=room, ended=room)))


def test_a_loop_turn_with_no_command_waiting():
    control = surface()
    assert micros_per_call(lambda: control.run_next(NEVER)) <= budget_limit("agent.control_idle")


def test_building_and_publishing_a_snapshot_that_changed():
    control = surface()
    control.listen()
    capture, keys = CaptureInfo(backend="wgc"), InputInfo(backend="interception")
    version = VersionInfo(package="maple-agent", version="2.0.0")
    step = count()

    def publish() -> None:
        number = next(step)
        control.publish_snapshot(
            StatusResponse(
                state=BotState.ENABLED,
                state_since=NOW,
                capture=capture,
                input=keys,
                version=version,
                preset=str(number),  # the dear case: a field that sends SnapshotChanged
                routine_step=number,
            )
        )

    assert micros_per_call(publish) <= budget_limit("agent.control_snapshot")


def test_an_event_to_four_listeners():
    bus = EventBus()
    control = surface(bus)
    listeners = [control.listen() for _ in range(4)]
    event = RuneDetected(ts=NOW, position=ClientPoint(x=1, y=1))
    assert micros_per_call(lambda: bus.publish(event)) <= budget_limit("agent.control_event")
    assert all(listener.dropped for listener in listeners)  # full queues: dropping is part of the cost


def test_one_submit():
    control = surface()
    command = ActionRequest(name="change_channel", args={"channel": 3})
    envelopes = iter(
        [CommandEnvelope(command_id=f"c{n}", idempotency_key=f"k{n}", command=command) for n in range(SUBMITS * ROUNDS)]
    )
    measured = micros_per_call(lambda: control.submit(next(envelopes)), calls=SUBMITS, rounds=ROUNDS)
    assert measured <= budget_limit("agent.control_submit")
