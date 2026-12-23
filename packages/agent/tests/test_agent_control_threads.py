"""The control surface between real threads and a fake bot loop. Every wait is bounded."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Annotated, TypeVar

from maple_agent.control import (
    Action,
    CommandContext,
    CommandRegistry,
    ControlOptions,
    ControlSurface,
    EventListener,
    LedgerLimits,
)
from maple_contracts.api.v1 import (
    ActionRequest,
    AgentStatus,
    BotState,
    CaptureBackendName,
    CaptureInfo,
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandState,
    InputBackendName,
    InputInfo,
    RejectReason,
    RuneDetected,
)
from maple_contracts.common import ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import AbortToken, Deadline, FakeClock
from pydantic import Field

WAIT_S = 20.0  # bound on every wait: reached only when something hangs
SENDERS = 8
EACH = 25
ROUNDS = 40  # of a race whose winner differs from one round to the next
T = TypeVar("T")
NOW = datetime(2026, 12, 23, tzinfo=UTC)


class From(Contract):
    sender: Annotated[int, Field(ge=0, le=1000)]
    n: Annotated[int, Field(ge=0, le=1000)]


def ignore(_arguments: From, _context: CommandContext) -> None:
    return None


def envelope(sender: int, n: int, key: str | None = None, command_id: str | None = None) -> CommandEnvelope:
    name = command_id or f"s{sender}-{n}"
    command = ActionRequest(name="note", args={"sender": sender, "n": n})
    return CommandEnvelope(command_id=name, idempotency_key=key or name, command=command)


class BotLoop:
    """A bot thread that does nothing but take commands, until it is told to stop."""

    def __init__(self, limits: LedgerLimits) -> None:
        self.bus = EventBus()
        self.ran: list[tuple[int, int]] = []
        self.ran_on: set[int] = set()
        self.abort = AbortToken()
        registry = CommandRegistry(actions=[Action("note", From, self.note)])
        self.surface = ControlSurface(registry, self.bus, ControlOptions(limits=limits))
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def note(self, arguments: From, _context: CommandContext) -> None:
        self.ran.append((arguments.sender, arguments.n))
        self.ran_on.add(threading.get_ident())

    def run(self) -> None:
        while not self.stopping.is_set():
            if not self.surface.run_next(self.abort):
                self.stopping.wait(0.0005)

    def __enter__(self) -> "BotLoop":
        self.thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stopping.set()
        self.thread.join(WAIT_S)
        assert not self.thread.is_alive()


def together(work: Callable[[int], T], count: int = SENDERS) -> list[T]:
    """``work(0..count-1)`` on as many threads, all let go at the same moment."""
    gate = threading.Barrier(count)

    def run(index: int) -> T:
        gate.wait(WAIT_S)
        return work(index)

    with ThreadPoolExecutor(count) as pool:
        return [future.result(WAIT_S) for future in [pool.submit(run, index) for index in range(count)]]


def test_commands_of_many_senders_all_run_once_on_the_bot_thread_in_each_senders_order():
    total = SENDERS * EACH
    with BotLoop(LedgerLimits(queued=total, ended=total)) as bot:
        ended = bot.surface.listen(maxsize=total)
        together(lambda sender: [bot.surface.submit(envelope(sender, n)) for n in range(EACH)])
        events = [ended.get(WAIT_S) for _ in range(total)]
    assert sorted(bot.ran) == [(sender, n) for sender in range(SENDERS) for n in range(EACH)]
    for sender in range(SENDERS):
        assert [n for who, n in bot.ran if who == sender] == list(range(EACH))
    assert bot.ran_on == {bot.thread.ident}
    assert [event.seq for event in events if event is not None] == list(range(1, total + 1))
    for event in events:
        assert event is not None
        assert isinstance(event.event, CommandEnded)
        assert event.event.command.state is CommandState.FINISHED


def test_senders_retrying_one_key_at_once_get_one_command():
    with BotLoop(LedgerLimits(queued=ROUNDS, ended=ROUNDS)) as bot:
        ended = bot.surface.listen()

        def retry(index: int) -> list[CommandAck]:
            acks: list[CommandAck] = []
            for n in range(ROUNDS):
                gate.wait(WAIT_S)
                acks.append(bot.surface.submit(envelope(0, n, key=f"k{n}", command_id=f"id{index}-{n}")))
            return acks

        gate = threading.Barrier(SENDERS)
        answers = together(retry)
        assert all(ended.get(WAIT_S) is not None for _ in range(ROUNDS))
        assert ended.drain() == []
    assert bot.ran == [(0, n) for n in range(ROUNDS)]
    for acks in zip(*answers, strict=True):
        assert len({ack.command_id for ack in acks}) == 1
        assert [ack.duplicate for ack in acks].count(False) == 1


def test_a_full_queue_takes_exactly_its_limit_and_answers_although_the_bot_is_stuck():
    for _ in range(ROUNDS):
        surface = ControlSurface(
            CommandRegistry(actions=[Action("note", From, ignore)]),
            EventBus(),
            ControlOptions(limits=LedgerLimits(queued=5)),
        )
        answers = together(lambda sender, taker=surface: [taker.submit(envelope(sender, n)) for n in range(3)])
        acks = [ack for answer in answers for ack in answer]
        assert sum(ack.accepted for ack in acks) == 5
        assert {ack.reason for ack in acks if not ack.accepted} == {RejectReason.QUEUE_FULL}


def test_bus_handlers_run_on_the_bot_thread_whoever_finds_a_command_expired():
    clock = FakeClock()
    limits = LedgerLimits(queued=SENDERS * EACH, ended=SENDERS * EACH)
    bus = EventBus()
    surface = ControlSurface(
        CommandRegistry(actions=[Action("note", From, ignore)]), bus, ControlOptions(clock, limits=limits)
    )
    heard_on: list[int] = []
    bus.subscribe(CommandEnded, lambda _event: heard_on.append(threading.get_ident()))

    def send_and_look(sender: int) -> None:
        for n in range(EACH):
            surface.submit(envelope(sender, n))
            clock.advance(5)  # so that most are overdue for the next submit or lookup
            surface.command(f"s{sender}-{n}")

    together(send_and_look)
    assert heard_on == []
    clock.advance(1000)
    surface.run_next(AbortToken())
    assert heard_on == [threading.get_ident()] * (SENDERS * EACH)


def race_abort_against_the_loop() -> tuple[int, int, list[CommandState]]:
    """Commands started when ``fire`` had returned, commands started in all, and every command's state."""
    started: list[int] = []
    abort = AbortToken()

    def note(arguments: From, _context: CommandContext) -> None:
        started.append(arguments.n)

    surface = ControlSurface(CommandRegistry(actions=[Action("note", From, note)]), EventBus())
    for n in range(20):
        surface.submit(envelope(0, n))

    def run_or_fire(index: int) -> int:
        if index == 0:
            return sum(surface.run_next(abort) for _ in range(20))
        abort.fire("lie_detector")
        return len(started)

    _, when_fired = together(run_or_fire, 2)
    found = [surface.command(f"s0-{n}") for n in range(20)]
    return when_fired, len(started), [status.state for status in found if status is not None]


def test_no_command_starts_once_the_abort_has_fired():
    for _ in range(ROUNDS):
        when_fired, ran, states = race_abort_against_the_loop()
        assert ran <= when_fired + 1  # one may have been taken just before
        assert states == [CommandState.FINISHED] * ran + [CommandState.QUEUED] * (20 - ran)


def test_submitting_and_reading_do_not_wait_for_a_running_command():
    started, release = threading.Event(), threading.Event()

    def hold(_arguments: From, _context: CommandContext) -> None:
        started.set()
        assert release.wait(WAIT_S)

    surface = ControlSurface(CommandRegistry(actions=[Action("note", From, hold)]), EventBus())
    surface.submit(envelope(0, 0))
    bot = threading.Thread(target=surface.run_next, args=(AbortToken(),), daemon=True)
    bot.start()
    try:
        assert started.wait(WAIT_S)
        status = surface.command("s0-0")  # would hang here if the bot thread held a lock meanwhile
        assert status is not None
        assert status.state is CommandState.RUNNING
        assert surface.submit(envelope(0, 1)).state is CommandState.QUEUED
        assert surface.submit(envelope(0, 0)).state is CommandState.RUNNING
    finally:
        release.set()
        bot.join(WAIT_S)


def status(step: int) -> AgentStatus:
    return AgentStatus(
        state=BotState.ENABLED,
        state_since=NOW,
        capture=CaptureInfo(backend=CaptureBackendName.FAKE),
        input=InputInfo(backend=InputBackendName.NONE),
        version=VersionInfo(package="maple-agent", version="2"),
        routine_step=step,
        routine_length=step,
    )


def test_a_reader_sees_only_whole_snapshots_and_never_an_older_one():
    bus = EventBus()
    surface = ControlSurface(CommandRegistry(), bus)
    last = 2000
    readers = 3
    halfway = threading.Barrier(readers + 1)

    def publish() -> list[int]:
        for step in range(1, last + 1):
            surface.publish_snapshot(lambda step=step: status(step))
            if step == last // 2:
                halfway.wait(WAIT_S)  # every reader has read one by now, and none the last
        return []

    def read(index: int) -> list[int]:
        if index == 0:
            return publish()
        deadline = Deadline.after(WAIT_S)
        seen: list[int] = []
        while not seen or seen[-1] < last:
            deadline.check("the last snapshot")
            now = surface.snapshot()
            if now is None or now.routine_step is None:
                continue
            assert now.routine_step == now.routine_length
            assert now.event_seq == now.routine_step - 1  # each publish sends one event
            if not seen:
                halfway.wait(WAIT_S)
            seen.append(now.routine_step)
        return seen

    for seen in together(read, readers + 1)[1:]:
        assert seen == sorted(seen)
        assert len(set(seen)) >= 2


def test_events_of_several_publishers_reach_every_listener_in_number_order():
    bus = EventBus()
    surface = ControlSurface(CommandRegistry(), bus)
    everything, slow = surface.listen(maxsize=1000), surface.listen(maxsize=10)

    def publish(sender: int) -> None:
        for n in range(EACH):
            bus.publish(RuneDetected(ts=NOW, position=ClientPoint(x=sender, y=n)))

    together(publish)
    total = SENDERS * EACH
    assert [event.seq for event in everything.drain()] == list(range(1, total + 1))
    assert [event.seq for event in slow.drain()] == list(range(total - 9, total + 1))
    assert slow.dropped == total - 10


def test_listeners_come_and_go_while_events_are_published():
    bus = EventBus()
    surface = ControlSurface(CommandRegistry(), bus)
    total = 3000
    steady = surface.listen(maxsize=total)
    published = threading.Event()

    def publish() -> int:
        try:
            for n in range(total):
                bus.publish(RuneDetected(ts=NOW, position=ClientPoint(x=n, y=0)))
        finally:
            published.set()
        return 0

    def visit(index: int) -> int:
        if index == 0:
            return publish()
        heard, visits = 0, 0
        while visits < 5 or not published.is_set():
            with surface.listen(maxsize=8) as listener:
                first = listener.get(0.001)
                numbers = [first.seq] if first else []
                numbers += [event.seq for event in listener.drain()]
            numbers += [event.seq for event in listener.drain()]  # what came between the drain and the close
            assert numbers == sorted(set(numbers))
            heard += len(numbers)
            visits += 1
        return heard

    together(visit, 5)
    assert [event.seq for event in steady.drain()] == list(range(1, total + 1))
    steady.close()
    assert surface._hub._queues == ()


def test_closing_wakes_a_listener_that_is_waiting():
    surface = ControlSurface(CommandRegistry(), EventBus())
    for close in (lambda listener: listener.close(), lambda _listener: surface.close()):
        listener = surface.listen()
        waiting = threading.Event()
        answers: list[object] = []

        def wait(listener: EventListener = listener, waiting: threading.Event = waiting) -> None:
            waiting.set()
            answers.append(listener.get(10 * WAIT_S))  # noqa: B023 (joined within this round)

        thread = threading.Thread(target=wait, daemon=True)
        thread.start()
        assert waiting.wait(WAIT_S)
        close(listener)
        thread.join(WAIT_S)
        assert answers == [None]
