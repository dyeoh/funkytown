"""What the control surface costs the bot thread, and a sender (docs/standards/performance.md)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Annotated

import cv2
import numpy as np
import pytest
from maple_agent.bootstrap import AppContext, Given, Outside, build_context
from maple_agent.control import Action, CommandContext, CommandRegistry, ControlOptions, ControlSurface, LedgerLimits
from maple_agent.folders import DataFolder
from maple_agent.runtime import Act, Intent, IntentLanes, Lane, StepContext
from maple_agent.settings import AgentSettings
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
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
from maple_core.timing import NEVER, SYSTEM_CLOCK
from maple_devtools.bench import budget_limit, micros_per_call
from maple_input.backend import KEY_UP, FakeBackend
from maple_input.keys import resolve
from maple_vision.capture.backend import ClientGeometry
from maple_vision.capture.backend import FakeBackend as FakeCapture
from maple_vision.capture.stats import P95, percentile
from pydantic import Field

pytestmark = pytest.mark.bench

NOW = datetime(2026, 12, 24, tzinfo=UTC)
PREEMPTIONS, WAIT_S = 60, 20.0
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


# --- the bot loop -----------------------------------------------------------------------------


def running(folder: Path, acts: Mapping[str, Act] | None = None, *, sent: FakeBackend | None = None) -> AppContext:
    """An agent with a game window, a frame and a minimap. Its loop and its capture are turned by hand."""
    source = FakeCapture(ClientGeometry(1366, 768))
    outside = Outside(
        open_capture=lambda _title: source,
        open_input=lambda: sent or FakeBackend(),
        secrets=lambda _root: SecretResolver([]),
    )
    settings = AgentSettings(watch_only=sent is None)
    context = build_context(Given(settings, DataFolder(folder), RingBufferHandler()), outside, acts)
    context.capture.step()
    image = np.full((768, 1366, 4), 40, np.uint8)
    cv2.rectangle(image, (7, 68), (250, 146), (230, 230, 230, 255), 2)
    image[..., 3] = 255
    source.emit(image, SYSTEM_CLOCK.now())
    context.capture.step()
    return context


def looked(folder: Path) -> AppContext:
    """The same, with this thread as its bot thread: it has taken its first look and published it."""
    context = running(folder)
    context.bot.turn()
    snapshot = context.control.snapshot()
    assert snapshot is not None
    assert snapshot.capture.ready
    return context


def test_a_turn_with_nothing_to_do(tmp_path: Path):
    context = looked(tmp_path)
    assert micros_per_call(context.bot.turn) <= budget_limit("agent.loop_turn")


def test_the_status_from_its_real_sources(tmp_path: Path):
    context = looked(tmp_path)
    build = context.status.build
    with context.control.listen():
        measured = micros_per_call(lambda: context.control.publish_snapshot(build))
    assert measured <= budget_limit("agent.loop_status")


def test_handing_in_an_intent():
    lanes = IntentLanes()
    walk, death = Intent("walk", Lane.GAMEPLAY), Intent("death", Lane.CRITICAL)

    def hand_in() -> None:  # the dear case: one to flush, a token to fire, and taking it out again
        lanes.submit(walk)
        lanes.submit(death)
        lanes.take(Lane.CRITICAL)

    assert micros_per_call(hand_in) <= budget_limit("agent.intent_submit")


def test_a_tick_with_nothing_due(tmp_path: Path):
    measured: list[float] = []

    def step(_intent: Intent, step: StepContext) -> None:
        measured.append(micros_per_call(step.tick))

    context = running(tmp_path, {"step": step})
    context.lanes.submit(Intent("step", Lane.CRITICAL))
    context.bot.turn()
    assert measured[0] <= budget_limit("agent.step_tick")


def test_from_a_critical_intent_to_the_keys_let_go(tmp_path: Path):
    """The loop on its real thread, in a step that holds four keys and waits; to the last key, 95th percentile."""
    keys = [resolve(name) for name in ("a", "s", "left", "up")]
    sent = FakeBackend()
    holding, answered = threading.Event(), threading.Event()

    def combo(_intent: Intent, step: StepContext) -> None:
        for key in keys:
            context.input.guard.hold(key)
        holding.set()
        step.sleep(WAIT_S)

    acts: dict[str, Act] = {"combo": combo, "death": lambda _intent, _step: answered.set()}
    context = running(tmp_path, acts, sent=sent)
    took_ms: list[float] = []
    context.bot.start()
    try:
        for _ in range(PREEMPTIONS):
            holding.clear()
            answered.clear()
            context.lanes.submit(Intent("combo", Lane.RECOVERY))
            assert holding.wait(WAIT_S)
            handed_in = SYSTEM_CLOCK.now()
            context.lanes.submit(Intent("death", Lane.CRITICAL))
            assert answered.wait(WAIT_S)
            assert [event.kind for event in sent.events[-len(keys) :]] == [KEY_UP] * len(keys)
            took_ms.append((sent.events[-1].at - handed_in) * 1000)
    finally:
        assert context.bot.stop(WAIT_S)
    assert percentile(took_ms, P95) <= budget_limit("agent.preemption")
