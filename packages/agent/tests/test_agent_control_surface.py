"""The control surface on one thread: the life of a command, snapshots and events, on a fake clock."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from maple_agent.control import (
    Action,
    CommandContext,
    CommandFailedError,
    CommandHandler,
    CommandRegistry,
    ControlClient,
    ControlSurface,
    Done,
    LedgerLimits,
    TooManyListenersError,
)
from maple_agent.control.events import MAX_LISTENERS
from maple_agent.control.snapshots import COMPARED, UNREPORTED
from maple_agent.control.surface import ControlOptions
from maple_contracts.api.v1 import (
    ActionRequest,
    BotCommand,
    BotRequest,
    BotState,
    CaptureInfo,
    CommandEnded,
    CommandEnvelope,
    CommandState,
    CommandStatus,
    FailureReason,
    InputInfo,
    RejectReason,
    RuneDetected,
    SnapshotChanged,
    StatusResponse,
)
from maple_contracts.common import BuildStamp, ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import NEVER, AbortToken, FakeClock, sleep

START = datetime(2026, 12, 23, tzinfo=UTC)


class Number(Contract):
    n: int = 0


class Bench:
    """A surface on a fake clock, with the actions the tests need and a record of what ran."""

    def __init__(self, **limits: Any) -> None:
        self.clock = FakeClock()
        self.bus = EventBus(self.clock)
        self.ran: list[int] = []
        self.abort = AbortToken()
        registry = CommandRegistry(
            handlers=[CommandHandler(BotRequest, self.exit)],
            actions=[
                Action("note", Number, self.note),
                Action("give_up", Number, self.give_up),
                Action("crash", Number, self.crash),
                Action("wait", Number, self.wait),
            ],
        )
        options = ControlOptions(
            self.clock, lambda: START + timedelta(seconds=self.clock.now()), LedgerLimits(**limits), "stream"
        )
        self.surface = ControlSurface(registry, self.bus, options)
        self.client: ControlClient = self.surface  # what the local API will hold

    def note(self, arguments: Number, _context: CommandContext) -> Done:
        self.ran.append(arguments.n)
        self.clock.advance(1.5)
        return Done(detail=f"noted {arguments.n}")

    def give_up(self, _arguments: Number, _context: CommandContext) -> None:
        raise CommandFailedError("no such map")

    def crash(self, _arguments: Number, _context: CommandContext) -> None:
        raise ValueError("private text")

    def wait(self, arguments: Number, context: CommandContext) -> None:
        if arguments.n:  # something critical comes up while it runs
            self.abort.fire("lie_detector")
        while True:
            context.deadline.check("the wait")
            sleep(1.0, context.abort, self.clock)

    def exit(self, _request: BotRequest, _context: CommandContext) -> None:
        raise SystemExit

    def send(self, name: str = "note", n: int = 0, *, id: str = "c", key: str | None = None, **more: Any) -> Any:  # noqa: A002 (reads as the contract does)
        action = ActionRequest(name=name, args={"n": n}, timeout_s=5)
        return self.client.submit(
            CommandEnvelope(command_id=id, idempotency_key=key or f"key-{id}", command=action, **more)
        )

    def status(self, command_id: str = "c") -> CommandStatus:
        found = self.client.command(command_id)
        assert found is not None
        return found


def test_a_command_is_queued_then_finished():
    bench = Bench()
    ack = bench.send(n=4)
    assert (ack.accepted, ack.state, bench.ran) == (True, CommandState.QUEUED, [])
    assert bench.status().state is CommandState.QUEUED
    bench.clock.advance(2)
    assert bench.surface.run_next(NEVER)
    assert bench.status() == CommandStatus(
        command_id="c",
        kind="action",
        name="note",
        state=CommandState.FINISHED,
        detail="noted 4",
        submitted_at=START,
        started_at=START + timedelta(seconds=2),
        ended_at=START + timedelta(seconds=3.5),
        duration_s=1.5,
    )
    assert not bench.surface.run_next(NEVER)


def test_one_command_runs_per_turn_in_the_order_they_came():
    bench = Bench()
    for n in range(3):
        bench.send(n=n, id=f"c{n}")
    bench.surface.run_next(NEVER)
    assert bench.ran == [0]
    while bench.surface.run_next(NEVER):
        pass
    assert bench.ran == [0, 1, 2]


@pytest.mark.parametrize(
    ("name", "n", "reason", "detail"),
    [
        ("give_up", 0, FailureReason.FAILED, "no such map"),
        ("crash", 0, FailureReason.ERROR, "ValueError"),
        ("wait", 0, FailureReason.TIMED_OUT, "the wait timed out"),
        ("wait", 1, FailureReason.PREEMPTED, "lie_detector"),
    ],
)
def test_a_failed_command_says_why_and_the_loop_goes_on(name: str, n: int, reason: FailureReason, detail: str):
    bench = Bench()
    bench.send(name, n)
    assert bench.surface.run_next(bench.abort)
    status = bench.status()
    assert (status.state, status.reason, status.detail) == (CommandState.FAILED, reason, detail)
    bench.abort.reset()
    bench.send(id="next", n=8)
    bench.surface.run_next(bench.abort)
    assert bench.ran == [8]


def test_nothing_starts_while_something_critical_has_the_bot_thread():
    bench = Bench()
    bench.send()
    bench.abort.fire("lie_detector")
    assert not bench.surface.run_next(bench.abort)
    assert bench.status().state is CommandState.QUEUED


def test_a_handler_that_ends_the_process_leaves_no_running_command():
    bench = Bench()
    request = BotRequest(command=BotCommand.RESTART)
    bench.client.submit(CommandEnvelope(command_id="c", idempotency_key="k", command=request))
    with pytest.raises(SystemExit):
        bench.surface.run_next(NEVER)
    assert (bench.status().state, bench.status().name) == (CommandState.FAILED, "restart")


def test_the_same_key_gives_the_same_command_back():
    bench = Bench()
    bench.send(n=1, id="first", key="k")
    again = bench.send(n=1, id="second", key="k")
    assert (again.command_id, again.duplicate, again.state) == ("first", True, CommandState.QUEUED)
    assert bench.client.command("second") is None
    bench.surface.run_next(NEVER)
    assert bench.send(n=1, id="third", key="k").state is CommandState.FINISHED
    assert not bench.surface.run_next(NEVER)
    assert bench.ran == [1]


def test_a_key_or_an_id_of_another_command_is_refused():
    bench = Bench()
    bench.send(n=1, id="a", key="k")
    assert bench.send(n=2, id="b", key="k").reason is RejectReason.KEY_REUSED
    assert bench.send(n=1, id="a", key="other").reason is RejectReason.ID_IN_USE
    assert bench.send("nothing", id="z").reason is RejectReason.UNKNOWN_COMMAND


def test_a_full_queue_refuses_and_a_retry_of_a_queued_command_does_not_count():
    bench = Bench(queued=2)
    bench.send(id="a")
    bench.send(id="b")
    refused = bench.send(id="c")
    assert (refused.accepted, refused.reason) == (False, RejectReason.QUEUE_FULL)
    assert bench.client.command("c") is None
    assert bench.send(id="b").duplicate
    bench.surface.run_next(NEVER)
    assert bench.send(id="c").accepted  # the refusal was not remembered against the key


def test_a_command_nobody_starts_expires_and_makes_room():
    bench = Bench(queued=1)
    ended = bench.bus.subscribe_queue(CommandEnded)
    bench.send(id="late", expires_in_s=5)
    bench.clock.advance(5)
    assert bench.status("late").state is CommandState.EXPIRED  # a lookup sees it although the bot is stuck
    assert bench.send(id="next", expires_in_s=5).accepted
    bench.clock.advance(6)
    assert not bench.surface.run_next(NEVER)
    assert [event.command.command_id for event in ended.drain()] == ["late", "next"]
    assert bench.ran == []


def test_outcomes_and_their_keys_are_kept_for_a_while():
    bench = Bench(keep_ended_s=100)
    bench.send(n=1)
    bench.surface.run_next(NEVER)
    bench.clock.advance(99)
    assert bench.send(n=1).duplicate
    bench.clock.advance(1)
    assert bench.client.command("c") is None
    assert not bench.send(n=1).duplicate


def test_no_more_outcomes_are_kept_than_the_limit():
    bench = Bench(ended=2)
    for n in range(4):
        bench.send(id=f"c{n}")
        bench.surface.run_next(NEVER)
    assert [bench.client.command(f"c{n}") is None for n in range(4)] == [True, True, False, False]


# --- snapshots ----------------------------------------------------------------------------


def snapshot(**changes: Any) -> StatusResponse:
    fields: dict[str, Any] = {
        "state": BotState.IDLE,
        "state_since": START,
        "capture": CaptureInfo(backend="fake"),
        "input": InputInfo(backend="none"),
        "version": VersionInfo(
            package="maple-agent", version="2", build=BuildStamp(version="2", commit="abc", files=("a.py",))
        ),
    }
    return StatusResponse(**{**fields, **changes})


def test_the_newest_snapshot_is_read_as_it_was_published():
    bench = Bench()
    assert bench.client.snapshot() is None
    first, second = snapshot(), snapshot(preset="1")
    bench.surface.publish_snapshot(first)
    assert bench.client.snapshot() is first
    bench.surface.publish_snapshot(second)
    assert bench.client.snapshot() is second


def test_a_snapshot_holds_nothing_that_can_be_changed():
    published = snapshot(capture=CaptureInfo(backend="fake", client_size=(1366, 768)))
    hash(published)  # every field is hashable, so none is a list or a dict
    with pytest.raises(ValueError, match="frozen"):
        published.preset = "2"  # type: ignore[misc]


def test_a_change_no_other_event_reports_is_announced_by_name():
    bench = Bench()
    events = bench.client.listen()
    moving = {"player": ClientPoint(x=1, y=2), "routine_step": 3, "watchers_idle_s": 0.4}
    bench.surface.publish_snapshot(snapshot())
    bench.surface.publish_snapshot(snapshot(**moving, capture=CaptureInfo(backend="fake", fps=30)))
    assert events.drain() == []
    ready = CaptureInfo(backend="fake", ready=True)
    bench.surface.publish_snapshot(snapshot(preset="2", daily_limit_reached=True, capture=ready))
    (envelope,) = events.drain()
    assert isinstance(envelope.event, SnapshotChanged)
    assert set(envelope.event.changed) == {"preset", "daily_limit_reached", "capture"}


def test_every_status_field_is_either_compared_or_left_out_on_purpose():
    assert set(COMPARED) | UNREPORTED == set(StatusResponse.model_fields)


# --- events -------------------------------------------------------------------------------


def rune(x: int) -> RuneDetected:
    return RuneDetected(ts=START, position=ClientPoint(x=x, y=0))


def test_events_are_numbered_for_every_listener_alike():
    bench = Bench()
    bench.bus.publish(rune(1))  # before anybody listens: it still has a number
    with bench.client.listen() as early:
        bench.bus.publish(rune(2))
        late = bench.client.listen()
        bench.bus.publish(rune(3))
    bench.bus.publish(rune(4))
    assert [(e.stream_id, e.seq) for e in early.drain()] == [("stream", 2), ("stream", 3)]
    assert [e.seq for e in late.drain()] == [3, 4]


def test_a_slow_listener_loses_the_oldest_and_sees_the_gap():
    bench = Bench()
    slow = bench.client.listen(maxsize=2)
    bench.bus.publish(rune(1))
    first = slow.get(0)
    for x in range(2, 7):
        bench.bus.publish(rune(x))
    assert first is not None
    assert (first.seq, [e.seq for e in slow.drain()], slow.dropped) == (1, [5, 6], 3)
    assert slow.get(0) is None


def test_the_number_of_listeners_is_bounded():
    bench = Bench()
    listeners = [bench.client.listen() for _ in range(MAX_LISTENERS)]
    with pytest.raises(TooManyListenersError):
        bench.client.listen()
    listeners[0].close()
    bench.client.listen()


def test_a_commands_end_is_an_event():
    bench = Bench()
    events = bench.client.listen()
    bench.send()
    bench.surface.run_next(NEVER)
    (envelope,) = events.drain()
    assert isinstance(envelope.event, CommandEnded)
    assert envelope.event.command == bench.status()
