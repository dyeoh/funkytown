"""What the control surface costs the bot thread, and a sender (docs/standards/performance.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Annotated

import pytest
from maple_agent.control import Action, CommandContext, CommandRegistry, ControlOptions, ControlSurface, LedgerLimits
from maple_contracts.api.v1 import (
    ActionRequest,
    AgentStatus,
    BotState,
    CaptureBackendName,
    CaptureInfo,
    CommandEnded,
    CommandEnvelope,
    CommandKind,
    CommandState,
    CommandStatus,
    InputBackendName,
    InputInfo,
)
from maple_contracts.common import BuildStamp, ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import NEVER
from maple_devtools.bench import budget_limit, micros_per_call
from pydantic import Field

pytestmark = pytest.mark.bench

NOW = datetime(2026, 12, 24, tzinfo=UTC)
SUBMITS, ROUNDS = 32, 5  # the last round has up to 160 commands waiting, five times the real limit


class Channel(Contract):
    channel: Annotated[int, Field(ge=1, le=40)]


def change(_arguments: Channel, _context: CommandContext) -> None:
    return None


def surface(bus: EventBus | None = None, queued: int = 32) -> ControlSurface:
    registry = CommandRegistry(actions=[Action("change_channel", Channel, change)])
    return ControlSurface(registry, bus or EventBus(), ControlOptions(limits=LedgerLimits(queued=queued)))


def full_status(number: int) -> AgentStatus:
    """Every field set and every part built anew, with a build stamp the size of a real deploy's."""
    stamp = BuildStamp(
        version="2.0.0",
        commit="7e2df198",
        branch="develop",
        deployed_at=NOW,
        lock_sha256="0" * 64,
        files=tuple(f"src/modules/module_{n}.py" for n in range(30)),
        folders=("assets", "resources"),
        wheels=tuple(f"maple_{n}-0.1.0-py3-none-any.whl" for n in range(6)),
    )
    return AgentStatus(
        state=BotState.ENABLED,
        state_since=NOW,
        preset=str(number),  # the dear case: a changed field, which sends SnapshotChanged
        routine="lowerlevel3loot",
        routine_step=number,
        routine_length=40,
        map_name="lowerlevel3",
        player=ClientPoint(x=number, y=60),
        capture=CaptureInfo(
            backend=CaptureBackendName.WGC,
            client_size=(1366, 768),
            ready=True,
            fps=30.1,
            p50_latency_ms=6.5,
            p95_latency_ms=11.2,
            window_s=60.0,
            positions_per_s=29.8,
            unwritten=3,
            overrun=1,
        ),
        input=InputInfo(backend=InputBackendName.INTERCEPTION, keyboard_id=1, mouse_id=11, self_test_ok=True),
        server_online=True,
        watchers_idle_s=0.4,
        version=VersionInfo(package="maple-agent", version="2.0.0", git_sha="7e2df198", started_at=NOW, build=stamp),
    )


def test_a_loop_turn_with_no_command_waiting():
    control = surface()
    assert micros_per_call(lambda: control.run_next(NEVER)) <= budget_limit("agent.control_idle")


def test_building_and_publishing_a_snapshot_that_changed():
    control = surface()
    numbers = count()

    def publish() -> None:
        control.publish_snapshot(lambda: full_status(next(numbers)))

    with control.listen():
        assert micros_per_call(publish) <= budget_limit("agent.control_snapshot")


def test_a_commands_end_to_four_listeners():
    bus = EventBus()
    control = surface(bus)
    listeners = [control.listen() for _ in range(4)]
    status = CommandStatus(
        stream_id="s",
        command_id="c",
        idempotency_key="k",
        kind=CommandKind.ACTION,
        name="change_channel",
        state=CommandState.FINISHED,
        submitted_at=NOW,
        expires_at=NOW + timedelta(seconds=60),
        started_at=NOW,
        ended_at=NOW,
        duration_s=1.0,
    )
    event = CommandEnded(ts=NOW, command=status)
    assert micros_per_call(lambda: bus.publish(event)) <= budget_limit("agent.control_event")
    assert all(listener.dropped for listener in listeners)  # full queues: dropping is part of the cost


def test_one_submit():
    control = surface(queued=SUBMITS * ROUNDS)
    command = ActionRequest(name="change_channel", args={"channel": 3})
    waiting = iter(
        [CommandEnvelope(command_id=f"c{n}", idempotency_key=f"c{n}", command=command) for n in range(SUBMITS * ROUNDS)]
    )
    measured = micros_per_call(lambda: control.submit(next(waiting)), calls=SUBMITS, rounds=ROUNDS)
    assert measured <= budget_limit("agent.control_submit")
