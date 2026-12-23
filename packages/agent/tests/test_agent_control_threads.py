"""The control surface between real threads and a fake bot loop. Every wait is bounded."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from maple_agent.control import Action, CommandContext, CommandRegistry, ControlSurface, LedgerLimits
from maple_agent.control.surface import ControlOptions
from maple_contracts.api.v1 import (
    ActionRequest,
    BotState,
    CaptureInfo,
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandState,
    InputInfo,
    RejectReason,
    RuneDetected,
    StatusResponse,
)
from maple_contracts.common import ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import AbortToken, Deadline

WAIT_S = 20.0  # bound on every wait: reached only when something hangs
SENDERS = 8
EACH = 25
NOW = datetime(2026, 12, 23, tzinfo=UTC)


class From(Contract):
    sender: int
    n: int


def envelope(sender: int, n: int, key: str | None = None) -> CommandEnvelope:
    name = f"s{sender}-{n}"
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


def together(work: Callable[[int], object], count: int = SENDERS) -> list[object]:
    """``work(0..count-1)`` on as many threads, all let go at the same moment."""
    gate = threading.Barrier(count)

    def run(index: int) -> object:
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
    with BotLoop(LedgerLimits()) as bot:
        ended = bot.surface.listen()
        answers = together(
            lambda index: bot.surface.submit(envelope(0, 0, key="k").model_copy(update={"command_id": f"id{index}"}))
        )
        assert ended.get(WAIT_S) is not None
    acks = [answer for answer in answers if isinstance(answer, CommandAck)]
    assert len({ack.command_id for ack in acks}) == 1
    assert [ack.duplicate for ack in acks].count(False) == 1
    assert bot.ran == [(0, 0)]


def test_a_full_queue_takes_exactly_its_limit_and_answers_although_the_bot_is_stuck():
    bot = BotLoop(LedgerLimits(queued=5))  # its loop is never started
    answers = together(lambda sender: [bot.surface.submit(envelope(sender, n)) for n in range(3)])
    acks = [ack for answer in answers if isinstance(answer, list) for ack in answer]
    assert sum(ack.accepted for ack in acks) == 5
    assert {ack.reason for ack in acks if not ack.accepted} == {RejectReason.QUEUE_FULL}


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


def test_a_reader_sees_only_whole_snapshots_and_never_an_older_one():
    surface = ControlSurface(CommandRegistry(), EventBus())
    last = 2000

    def publish() -> None:
        for step in range(1, last + 1):
            surface.publish_snapshot(
                StatusResponse(
                    state=BotState.ENABLED,
                    state_since=NOW,
                    capture=CaptureInfo(backend="fake"),
                    input=InputInfo(backend="none"),
                    version=VersionInfo(package="maple-agent", version="2"),
                    routine_step=step,
                    routine_length=step,
                )
            )

    def read(index: int) -> bool:
        if index == 0:
            publish()
            return True
        seen = 0
        deadline = Deadline.after(WAIT_S)
        while seen < last:
            deadline.check("the last snapshot")
            now = surface.snapshot()
            if now is None or now.routine_step is None:
                continue
            if now.routine_step != now.routine_length or now.routine_step < seen:
                return False
            seen = now.routine_step
        return True

    assert all(together(read, 4))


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
