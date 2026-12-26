"""What the control surface, the bot loop and the watchers cost (docs/standards/performance.md)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from itertools import count, pairwise
from pathlib import Path
from typing import Annotated

import cv2
import numpy as np
import pytest
from maple_agent.bootstrap import AppContext, Given, Outside, build_context
from maple_agent.control import Action, CommandContext, CommandRegistry, ControlOptions, ControlSurface, LedgerLimits
from maple_agent.folders import DataFolder, installation
from maple_agent.runtime import Act, Intent, IntentLanes, Lane, StepContext
from maple_agent.settings import AgentSettings
from maple_agent.watch import Kit, Plan, Sight, Sighting, SightingAnswers, Sightings, View, What, watcher_plans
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
from maple_contracts.common import BuildStamp, ClientBox, ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
from maple_core.timing import NEVER, SYSTEM_CLOCK, Deadline, sleep, wait_until
from maple_devtools.bench import budget_limit, micros_per_call
from maple_input.backend import KEY_UP, FakeBackend
from maple_input.keys import resolve
from maple_vision.capture.backend import ClientGeometry
from maple_vision.capture.backend import FakeBackend as FakeCapture
from maple_vision.capture.stats import P50, P95, percentile
from maple_vision.frames import as_image
from maple_vision.minimap.box import Box
from pydantic import Field

pytestmark = pytest.mark.bench

NOW = datetime(2026, 12, 24, tzinfo=UTC)
PREEMPTIONS, WAIT_S = 60, 20.0
EFFECTS = installation() / "tests" / "fixtures" / "lie_detector" / "starburst_neg_effects2.jpg"
LOOK_CALLS, LOOK_ROUNDS, ANSWER_CALLS, MICROS_PER_MS = 12, 4, 50, 1000.0  # 12: a round of the notice's tilts
FED_IMAGES, PASS_ROUNDS = 150, 24
ALL_DUE_S = 3.0  # longer than the slowest watcher's pace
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
        open_desktop=lambda: None,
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

    acts: dict[str, Act] = {"combo": combo, "alarm": lambda _intent, _step: answered.set()}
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
            context.lanes.submit(Intent("alarm", Lane.CRITICAL))
            assert answered.wait(WAIT_S)
            assert [event.kind for event in sent.events[-len(keys) :]] == [KEY_UP] * len(keys)
            took_ms.append((sent.events[-1].at - handed_in) * 1000)
    finally:
        assert context.bot.stop(WAIT_S)
    assert percentile(took_ms, P95) <= budget_limit("agent.preemption")


# --- the watchers -----------------------------------------------------------------------------


def busy_view(seq: int, now: float) -> View:
    """A recorded game frame full of skill effects, with a minimap: nothing is there, so every check is made."""
    image = as_image(cv2.imread(str(EFFECTS), cv2.IMREAD_COLOR))
    box = Box(9, 70, 249, 145)
    return View(seq, 1, image, box.crop(image), box, has_player=False, now=now, at=NOW)


def look_ms(plan: Plan) -> float:
    """One look of a watcher on a new frame each time; a look every ``every_s``, as it has them."""
    look = plan.load(Kit(installation() / "assets"))
    looks = count(1)

    def once() -> None:  # a view of its own: its gray picture is part of the cost
        number = next(looks)
        look.look(busy_view_of(shown, number, number * plan.every_s))

    shown = busy_view(1, 0.0)
    return micros_per_call(once, calls=LOOK_CALLS, rounds=LOOK_ROUNDS) / MICROS_PER_MS


def busy_view_of(shown: View, seq: int, now: float) -> View:
    """The same picture as another frame."""
    return View(seq, 1, shown.image, shown.minimap, shown.minimap_box, has_player=False, now=now, at=NOW)


def look_limits() -> dict[str, float]:
    return {
        "death": budget_limit("agent.watch_death"),
        "max_meso": budget_limit("agent.watch_max_meso"),
        "entry_notice": budget_limit("agent.watch_entry_notice"),
        "text_panel": budget_limit("agent.watch_text_panel"),
        "minigames": budget_limit("agent.watch_minigames"),
        "room_of_truth": budget_limit("agent.watch_room_of_truth"),
        "rune": budget_limit("agent.watch_rune"),
        "lost_game": budget_limit("agent.watch_lost_game"),
    }


@pytest.mark.parametrize("plan", watcher_plans(), ids=lambda plan: plan.name)
def test_one_look_of_each_watcher(plan: Plan):
    measured = look_ms(plan)
    print(f"{plan.name}: {measured:.2f} ms")  # noqa: T201 (the figure, for the record)
    assert measured <= look_limits()[plan.name]


def test_the_longest_pass_when_every_watcher_is_due(tmp_path: Path):
    """The quick ones and the dearest look. The passes that follow at once for the other dear ones are shorter."""
    context = running(tmp_path)
    context.watchers.load()
    shown, longest, rounds = busy_view(1, SYSTEM_CLOCK.now()), [], []
    for number in range(1, PASS_ROUNDS + 1):
        view, took = busy_view_of(shown, number, shown.now + number * ALL_DUE_S), []
        more = True
        while more:
            began = SYSTEM_CLOCK.now()
            more = context.watchers.run_pass(view)
            took.append((SYSTEM_CLOCK.now() - began) * MICROS_PER_MS)
        longest.append(max(took))
        rounds.append(sum(took))
    print(f"pass: {percentile(longest, P50):.1f} ms, all of them {percentile(rounds, P50):.1f}")  # noqa: T201 (for the record)
    assert percentile(longest, P50) <= budget_limit("agent.watch_pass")


def test_answering_a_sighting(tmp_path: Path):
    context = looked(tmp_path)
    answers = SightingAnswers(["rune"], context.bus)
    sight = Sight(What.RUNE, 0.97, ClientBox(x1=100, y1=100, x2=111, y2=111))
    step = StepContext(Lane.RECOVERY, NEVER, lambda _step: None)
    numbers = count(1)

    def answer() -> None:
        sightings = Sightings("rune", (Sighting("rune", next(numbers), sight, 7, NOW),))
        answers.answer(Intent("rune", Lane.RECOVERY, sightings), step)

    with context.control.listen():
        measured = micros_per_call(answer, calls=ANSWER_CALLS)
    print(f"answer: {measured:.0f} us")  # noqa: T201 (the figure, for the record)
    assert measured <= budget_limit("agent.watch_answer")


def test_the_bot_loop_and_the_deaths_looks_while_every_watcher_looks(tmp_path: Path):
    """Real threads and 30 images a second, without a player: the dear case, in which every watcher has work."""
    context = running(tmp_path)
    image = cv2.cvtColor(cv2.imread(str(EFFECTS), cv2.IMREAD_COLOR), cv2.COLOR_BGR2BGRA)
    image[:170, :270, :3] = 0  # no minimap and no player; the alpha stays, or the image counts as unwritten
    source = context.capture._backend
    assert isinstance(source, FakeCapture)
    [death] = [eye for eye in context.watchers._eyes if eye.plan.name == "death"]
    look, looked_at = death.look, []
    death.look = lambda view, tell: (looked_at.append(SYSTEM_CLOCK.now()), look(view, tell))[1]  # type: ignore[method-assign]
    context.watchers.start()
    context.bot.start()
    try:
        wait_until(lambda: all(facts.on for facts in context.watchers.facts), Deadline.after(WAIT_S))
        looked_at.clear()
        for _ in range(FED_IMAGES):
            source.emit(image.copy(), SYSTEM_CLOCK.now())
            context.capture.step()
            sleep(1 / 30)
        facts = context.watchers.facts
    finally:
        assert context.bot.stop(WAIT_S)
        assert context.watchers.stop(WAIT_S)
    assert all(one.on and one.looked_at is not None for one in facts)
    gaps_ms = [(after - before) * MICROS_PER_MS for before, after in pairwise(looked_at)]
    turns_ms = context.bot.times._times  # the thread that wrote them has ended
    assert len(gaps_ms) > FED_IMAGES / 10
    print(f"turn: {percentile(turns_ms, P95):.2f} ms")  # noqa: T201 (the figure, for the record)
    print(f"death: p50 {percentile(gaps_ms, P50):.0f} p95 {percentile(gaps_ms, P95):.0f} ms")  # noqa: T201 (likewise)
    assert percentile(turns_ms, P95) <= budget_limit("agent.watch_loop_turn")
    assert percentile(gaps_ms, P95) <= budget_limit("agent.watch_death_gap")
