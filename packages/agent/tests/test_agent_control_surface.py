"""The control surface on one thread: the life of a command, snapshots and events, on a fake clock."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import pytest
from maple_agent.control import (
    Action,
    CommandContext,
    CommandFailedError,
    CommandHandler,
    CommandRefusedError,
    CommandRegistry,
    ControlClient,
    ControlOptions,
    ControlSurface,
    Done,
    EventListener,
    LedgerLimits,
    TooManyListenersError,
    WrongThreadError,
)
from maple_agent.control.events import MAX_LISTENERS, MAX_QUEUE_SIZE, EventHub
from maple_agent.control.ledger import DETAIL_MAX_LENGTH, Outcome
from maple_agent.control.snapshots import COMPARED, UNREPORTED
from maple_contracts.api.v1 import (
    ActionRequest,
    AgentStatus,
    BotCommand,
    BotRequest,
    BotState,
    CaptureBackendName,
    CaptureInfo,
    CommandEnded,
    CommandEnvelope,
    CommandKind,
    CommandState,
    CommandStatus,
    EventBase,
    FailureReason,
    InputBackendName,
    InputInfo,
    RecordRequest,
    RecordResult,
    RejectReason,
    RuneDetected,
    SnapshotChanged,
    StatusResponse,
    UnknownEvent,
)
from maple_contracts.common import BuildStamp, ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.timing import NEVER, AbortToken, FakeClock, sleep
from pydantic import Field

START = datetime(2026, 12, 23, tzinfo=UTC)


class Number(Contract):
    n: Annotated[int, Field(ge=0, le=100)] = 0


class Bench:
    """A surface on a fake clock, with the actions the tests need and a record of what ran."""

    def __init__(self, **limits: Any) -> None:
        self.clock = FakeClock()
        self.bus = EventBus(self.clock)
        self.ran: list[int] = []
        self.abort = AbortToken()
        self.returned: Any = None  # what the ``answer`` handlers return
        self.refusing = True
        registry = CommandRegistry(
            handlers=[CommandHandler(BotRequest, self.exit), CommandHandler(RecordRequest, self.answer)],
            actions=[
                Action("answer", Number, self.answer),
                Action("refuse", Number, self.note, self.refuse),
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

    def answer(self, _arguments: Any, _context: CommandContext) -> Any:
        return self.returned

    def refuse(self, arguments: Number) -> None:
        if arguments.n:
            raise ValueError("private text")
        if self.refusing:
            raise CommandRefusedError("the cash shop is open")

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
    assert ack.expires_at == START + timedelta(seconds=60)
    assert bench.status().state is CommandState.QUEUED
    bench.clock.advance(2)
    assert bench.surface.run_next(NEVER)
    assert bench.status() == CommandStatus(
        stream_id="stream",
        command_id="c",
        idempotency_key="key-c",
        kind=CommandKind.ACTION,
        name="note",
        state=CommandState.FINISHED,
        detail="noted 4",
        submitted_at=START,
        expires_at=START + timedelta(seconds=60),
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


@pytest.mark.parametrize("broken", ["nothing", "a listener", "the clock"])
def test_a_planned_stop_ends_its_command_and_goes_on_stopping(broken: str):
    bench = Bench()
    ended = bench.client.listen()
    request = BotRequest(command=BotCommand.RESTART)
    bench.client.submit(CommandEnvelope(command_id="c", idempotency_key="k", command=request))

    def interrupt(_event: object) -> None:
        raise KeyboardInterrupt

    def no_time() -> datetime:
        raise OSError

    if broken == "a listener":
        bench.bus.subscribe(CommandEnded, interrupt)
    if broken == "the clock":
        bench.surface._utc_now = no_time
    with pytest.raises(SystemExit):
        bench.surface.run_next(NEVER)
    status = bench.status()
    assert (status.state, status.reason, status.name) == (
        CommandState.FAILED,
        FailureReason.AGENT_STOPPING,
        "restart",
    )
    if broken == "nothing":
        assert len(ended.drain()) == 1


def test_a_failed_announcement_costs_no_other_command_its_event():
    bench = Bench()
    ended = bench.client.listen()
    for n in range(3):
        bench.send(id=f"c{n}", expires_in_s=5)
    bench.clock.advance(6)
    times = iter([OSError(), START, START])

    def now() -> datetime:
        moment = next(times, START)
        if isinstance(moment, Exception):
            raise moment
        return moment

    bench.surface._utc_now = now
    bench.surface.run_next(NEVER)
    assert [e.event.command.command_id for e in ended.drain() if isinstance(e.event, CommandEnded)] == ["c1", "c2"]


@pytest.mark.parametrize(
    "returned",
    ["done", 0, Done(detail=5), Done(result="x"), Done(result=RecordResult(path="debug/x"))],  # type: ignore[arg-type]
)
def test_a_wrong_return_is_an_error_of_that_command_only(returned: Any):
    bench = Bench()
    bench.returned = returned
    bench.send("answer")
    assert bench.surface.run_next(NEVER)
    assert (bench.status().reason, bench.status().detail) == (FailureReason.ERROR, "TypeError")
    bench.send(id="next", n=3)
    bench.surface.run_next(NEVER)
    assert bench.ran == [3]


def test_a_result_belongs_to_its_kind_of_command():
    bench = Bench()
    bench.returned = Done(result=RecordResult(path="debug/x"))
    bench.client.submit(CommandEnvelope(command_id="c", idempotency_key="k", command=RecordRequest()))
    bench.surface.run_next(NEVER)
    assert (bench.status().state, bench.status().result) == (CommandState.FINISHED, RecordResult(path="debug/x"))


def test_a_long_detail_is_cut_where_it_is_made():
    bench = Bench()
    bench.returned = Done(detail="x" * 10_000)
    bench.send("answer")
    bench.surface.run_next(NEVER)
    assert bench.status().detail == "x" * DETAIL_MAX_LENGTH
    entry = bench.surface._ledger._by_id["c"]
    assert entry.stage.outcome.detail == "x" * DETAIL_MAX_LENGTH
    assert entry.prepared is None


def test_a_check_refuses_new_commands_but_not_a_retry():
    bench = Bench()
    refused = bench.send("refuse")
    assert (refused.reason, refused.detail) == (RejectReason.REFUSED, "the cash shop is open")
    bench.refusing = False
    assert bench.send("refuse").accepted
    bench.refusing = True
    assert bench.send("refuse").duplicate


def test_a_check_that_breaks_is_a_refusal_not_an_error_of_the_sender():
    refused = Bench().send("refuse", n=1)
    assert (refused.reason, refused.detail) == (RejectReason.REFUSED, "its check failed: ValueError")


def test_changing_what_was_sent_does_not_change_the_command():
    bench = Bench()
    args: dict[str, object] = {"n": 1}
    sent = CommandEnvelope(command_id="c", idempotency_key="k", command=ActionRequest(name="note", args=args))
    bench.client.submit(sent)
    args["n"] = 2
    assert isinstance(sent.command, ActionRequest)
    sent.command.args["n"] = 3
    bench.surface.run_next(NEVER)
    assert bench.ran == [1]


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
    assert bench.send("nothing", id="z").reason is RejectReason.UNKNOWN_ACTION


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


def test_an_overdue_command_is_seen_as_expired_makes_room_and_is_announced_by_the_bot_thread():
    bench = Bench(queued=1)
    ended = bench.client.listen()
    bench.send(id="late", expires_in_s=5)
    bench.clock.advance(20)
    late = bench.status("late")  # a lookup sees it although the bot is stuck
    assert (late.state, late.ended_at) == (CommandState.EXPIRED, START + timedelta(seconds=5))
    assert bench.send(id="next", expires_in_s=5).accepted
    assert ended.drain() == []  # neither the lookup nor the submit published
    bench.clock.advance(6)
    assert not bench.surface.run_next(NEVER)
    events = [envelope.event for envelope in ended.drain()]
    assert [e.command.command_id for e in events if isinstance(e, CommandEnded)] == ["late", "next"]
    assert bench.status("late") == late
    assert bench.ran == []
    assert not bench.surface.run_next(NEVER)
    assert ended.drain() == []


def test_a_command_is_not_started_when_its_time_ends_during_the_announcements():
    bench = Bench()
    bench.send(id="first", expires_in_s=1)
    bench.send(id="second", expires_in_s=5)
    bench.clock.advance(2)
    bench.bus.subscribe(CommandEnded, lambda _event: bench.clock.advance(10))  # a slow handler
    assert not bench.surface.run_next(NEVER)
    assert bench.status("second").state is CommandState.EXPIRED


def test_a_command_is_not_started_when_the_abort_fires_during_the_announcements():
    bench = Bench()
    bench.send(id="first", expires_in_s=1)
    bench.send(id="second")
    bench.clock.advance(2)
    bench.bus.subscribe(CommandEnded, lambda _event: bench.abort.fire("lie_detector"))
    assert not bench.surface.run_next(bench.abort)
    assert bench.status("second").state is CommandState.QUEUED


def test_an_expired_command_is_kept_from_when_it_was_due():
    bench = Bench(keep_ended_s=100)
    ended = bench.client.listen()
    bench.send(expires_in_s=5)
    bench.clock.advance(104)
    assert bench.status().state is CommandState.EXPIRED
    bench.clock.advance(1)
    assert bench.client.command("c") is None
    bench.surface.run_next(NEVER)
    assert len(ended.drain()) == 1  # forgotten, and announced all the same


def test_no_more_ends_wait_for_a_stuck_bot_than_the_limit():
    bench = Bench(queued=1, ended=2)
    ended = bench.client.listen()
    for n in range(5):
        bench.send(id=f"c{n}", expires_in_s=1)
        bench.clock.advance(1)
    bench.surface.run_next(NEVER)
    events = [envelope.event for envelope in ended.drain()]
    assert [e.command.command_id for e in events if isinstance(e, CommandEnded)] == ["c3", "c4"]


@pytest.mark.parametrize("limits", [{"queued": 0}, {"ended": 0}, {"keep_ended_s": 0}, {"keep_ended_s": float("inf")}])
def test_limits_are_limits(limits: dict[str, Any]):
    with pytest.raises(ValueError, match="limits"):
        LedgerLimits(**limits)


def test_a_command_ends_once():
    bench = Bench()
    bench.send()
    ledger = bench.surface._ledger
    taken = ledger.take(NEVER)
    assert taken is not None
    outcome = Outcome(CommandState.FINISHED)
    ledger.finish(taken[0], outcome)
    with pytest.raises(ValueError, match="already ended"):
        ledger.finish(taken[0], outcome)


def test_an_outcome_that_does_not_fit_leaves_the_command_running():
    bench = Bench()
    bench.send()
    taken = bench.surface._ledger.take(NEVER)
    assert taken is not None
    with pytest.raises(ValueError, match="reason"):
        bench.surface._ledger.finish(taken[0], Outcome(CommandState.FAILED))
    assert bench.status().state is CommandState.RUNNING


def test_a_closed_surface_takes_nothing_new_and_lets_its_listeners_go():
    bench = Bench()
    bench.send(id="before")
    listener = bench.client.listen()
    bench.surface.close()
    assert bench.send(id="after").reason is RejectReason.AGENT_STOPPING
    assert bench.send(id="before").duplicate
    assert listener.closed
    assert listener.get(20) is None  # at once
    assert bench.client.listen().closed
    bench.bus.publish(rune(1))
    assert listener.drain() == []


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


def agent_status(**changes: Any) -> AgentStatus:
    fields: dict[str, Any] = {
        "state": BotState.IDLE,
        "state_since": START,
        "capture": CaptureInfo(backend=CaptureBackendName.FAKE),
        "input": InputInfo(backend=InputBackendName.NONE),
        "version": VersionInfo(
            package="maple-agent", version="2", build=BuildStamp(version="2", commit="abc", files=("a.py",))
        ),
    }
    return AgentStatus(**{**fields, **changes})


def changes_in(events: EventListener) -> list[set[str]]:
    return [set(e.event.changed) for e in events.drain() if isinstance(e.event, SnapshotChanged)]


def test_the_newest_snapshot_is_read_with_its_place_in_the_stream():
    bench = Bench()
    assert bench.client.snapshot() is None
    bench.surface.publish_snapshot(agent_status)
    bench.bus.publish(rune(1))
    bench.clock.advance(3)
    bench.surface.publish_snapshot(lambda: agent_status(preset="1"))
    expected = StatusResponse(
        **dict(agent_status(preset="1")),
        stream_id="stream",
        event_seq=2,  # the first snapshot's own event, and the rune
        published_at=START + timedelta(seconds=3),
    )
    assert bench.client.snapshot() == expected


def test_an_event_during_the_build_is_not_claimed_to_be_in_the_snapshot():
    bench = Bench()

    def build() -> AgentStatus:
        built = agent_status()
        bench.bus.publish(rune(1))
        return built

    bench.surface.publish_snapshot(build)
    snapshot = bench.client.snapshot()
    assert snapshot is not None
    assert snapshot.event_seq == 0


def test_a_snapshot_holds_nothing_that_can_be_changed():
    published = agent_status(capture=CaptureInfo(backend=CaptureBackendName.FAKE, client_size=(1366, 768)))
    hash(published)  # every field is hashable, so none is a list or a dict
    with pytest.raises(ValueError, match="frozen"):
        published.preset = "2"  # type: ignore[misc]


def test_the_first_snapshot_names_every_field_and_a_later_one_what_changed():
    bench = Bench()
    events = bench.client.listen()
    bench.surface.publish_snapshot(agent_status)
    assert changes_in(events) == [{*COMPARED, "capture"}]
    moving = {"player": ClientPoint(x=1, y=2), "routine_step": 3, "watchers_idle_s": 0.4}
    measured = CaptureInfo(backend=CaptureBackendName.FAKE, fps=30)
    bench.surface.publish_snapshot(lambda: agent_status(**moving, capture=measured))
    assert events.drain() == []
    ready = CaptureInfo(backend=CaptureBackendName.FAKE, ready=True)
    bench.surface.publish_snapshot(lambda: agent_status(preset="2", daily_limit_reached=True, capture=ready))
    assert changes_in(events) == [{"preset", "daily_limit_reached", "capture"}]


def test_every_status_field_is_either_compared_or_left_out_on_purpose():
    assert set(COMPARED) | UNREPORTED == set(AgentStatus.model_fields)


def test_only_one_thread_is_the_bot_thread():
    bench = Bench()
    bench.surface.publish_snapshot(agent_status)
    bench.send()
    with ThreadPoolExecutor(1) as other:
        with pytest.raises(WrongThreadError):
            other.submit(bench.surface.run_next, NEVER).result(20)
        with pytest.raises(WrongThreadError):
            other.submit(bench.surface.publish_snapshot, agent_status).result(20)
    assert bench.status().state is CommandState.QUEUED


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
    with pytest.raises(TooManyListenersError, match="must close it"):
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


@pytest.mark.parametrize("maxsize", [0, -1, MAX_QUEUE_SIZE + 1])
def test_a_listeners_queue_has_a_sensible_size(maxsize: int):
    with pytest.raises(ValueError, match="holds 1 to"):
        Bench().client.listen(maxsize)


@pytest.mark.parametrize("stream_id", ["", "a b", "x" * 65, "x\n"])
def test_a_stream_has_an_identifier(stream_id: str):
    with pytest.raises(ValueError, match="identifier"):
        EventHub(EventBus(), stream_id)


def test_only_the_contracts_events_are_numbered():
    class Inner(EventBase):
        """An event of the agent's own that the contract does not know."""

    bench = Bench()
    listener = bench.client.listen()
    bench.bus.publish(Inner(ts=START))
    bench.bus.publish(UnknownEvent(type="x"))
    bench.bus.publish(rune(1))
    assert [envelope.seq for envelope in listener.drain()] == [1]


def test_a_step_that_runs_takes_only_the_bot_commands_it_may_and_leaves_the_rest_in_order():
    ran: list[str] = []

    def bot(request: BotRequest, _context: CommandContext) -> None:
        ran.append(request.command.value)

    def action(_arguments: Number, _context: CommandContext) -> None:
        ran.append("an action called stop")

    registry = CommandRegistry([CommandHandler(BotRequest, bot)], [Action("stop", Number, action)])
    surface = ControlSurface(registry, EventBus())
    waiting = (ActionRequest(name="stop"), *(BotRequest(command=c) for c in (BotCommand.RESUME, BotCommand.STOP)))
    for number, sent in enumerate(waiting):
        surface.submit(CommandEnvelope(command_id=f"c{number}", idempotency_key=f"c{number}", command=sent))
    assert surface.run_next(NEVER, {BotCommand.STOP})
    assert not surface.run_next(NEVER, {BotCommand.STOP})
    assert ran == ["stop"]
    while surface.run_next(NEVER):
        pass
    assert ran == ["stop", "an action called stop", "resume"]
