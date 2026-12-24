"""The control surface: one object with a side for the bot loop and a side for everybody else.

Everybody else, which is the local API, gets it as a ``ControlClient``. The bot loop calls
``run_next`` at its loop boundary and ``publish_snapshot`` when it has something to show.
Only the bot thread publishes: a bus handler never runs on an API thread because of a call
made here, and the ends of commands are announced in one order.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType, NoneType
from typing import Protocol, cast

from maple_contracts.api.v1 import (
    AgentStatus,
    BotCommand,
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandKind,
    CommandState,
    CommandStatus,
    FailureReason,
    InputSelfTestResult,
    RecordResult,
    RejectReason,
    SnapshotChanged,
    StatusResponse,
)
from maple_core.bus import DEFAULT_QUEUE_SIZE, EventBus
from maple_core.errors import AbortedError, MapleError, WaitTimeoutError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline

from .events import EventHub, EventListener
from .ledger import CommandLedger, Entry, LedgerLimits, Outcome, rejected, shorten
from .registry import CommandContext, CommandFailedError, CommandRefusedError, CommandRegistry, Done, Prepared
from .snapshots import Published, SnapshotSlot

log = get_logger(__name__)

RESULTS = MappingProxyType({CommandKind.INPUT_SELFTEST: InputSelfTestResult, CommandKind.RECORD: RecordResult})


class WrongThreadError(MapleError):
    """The bot thread's side of the surface was called from a second thread."""


class ControlClient(Protocol):
    """What may be called from outside the bot thread, from any thread.

    ``EventListener.get`` is the only call that waits for something to happen. The others
    take at most a short lock.
    """

    def submit(self, envelope: CommandEnvelope) -> CommandAck:
        """Queue a command, or refuse it with a reason."""
        ...

    def command(self, command_id: str) -> CommandStatus | None:
        """State and outcome of a command; None when it is unknown or forgotten."""
        ...

    def snapshot(self) -> StatusResponse | None:
        """The newest snapshot; None before the bot has published one."""
        ...

    def listen(self, maxsize: int = DEFAULT_QUEUE_SIZE) -> EventListener:
        """A listener for every event from now on, which the caller must close.

        Raises ``TooManyListenersError``, or ``ValueError`` for a size out of range.
        """
        ...


def utc_now() -> datetime:
    """The wall clock, for timestamps people read. Durations and expiry use the ``Clock``."""
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ControlOptions:
    """What tests and the settings may change."""

    clock: Clock = SYSTEM_CLOCK
    utc_now: Callable[[], datetime] = utc_now
    limits: LedgerLimits = field(default_factory=LedgerLimits)
    stream_id: str | None = None  # None: a new one


class ControlSurface:
    """Commands in, snapshots and events out."""

    def __init__(self, registry: CommandRegistry, bus: EventBus, options: ControlOptions | None = None) -> None:
        options = options or ControlOptions()
        self._registry = registry
        self._bus = bus
        self._clock = options.clock
        self._utc_now = options.utc_now
        self._hub = EventHub(bus, options.stream_id)
        self._ledger = CommandLedger(options.clock, options.utc_now, options.limits, self._hub.stream_id)
        self._snapshots = SnapshotSlot()
        self._bot_thread: int | None = None

    # --- any thread (ControlClient) ---------------------------------------------------

    def submit(self, envelope: CommandEnvelope) -> CommandAck:
        """Queue a command, or refuse it with a reason. Never waits for the bot thread, and publishes nothing."""
        ack = self._answer(envelope)
        if ack.reason is not None:
            log.warning(
                "control.command_rejected",
                command_id=envelope.command_id,
                kind=envelope.command.kind,
                reason=ack.reason.value,
                detail=ack.detail,
            )
        return ack

    def command(self, command_id: str) -> CommandStatus | None:
        """State and outcome of a command; None when it is unknown or forgotten. Changes nothing."""
        return self._ledger.status(command_id)

    def snapshot(self) -> StatusResponse | None:
        """The newest snapshot; None before the first. Takes no lock."""
        latest = self._snapshots.latest()
        return None if latest is None else latest.response(self._hub.stream_id)

    def listen(self, maxsize: int = DEFAULT_QUEUE_SIZE) -> EventListener:
        """A listener for every event from now on; the caller must close it."""
        return self._hub.listen(maxsize)

    def close(self) -> None:
        """The agent is stopping: refuse new commands, leave the bus and close every listener.

        Called after the bot loop has ended, or its last events reach nobody.
        """
        self._ledger.close()
        self._hub.close()

    # --- the bot thread ---------------------------------------------------------------

    def run_next(self, abort: AbortToken, only: Collection[BotCommand] | None = None) -> bool:
        """Announce the commands that expired, then run the oldest waiting one, if any; True when one ran.

        With ``only`` it runs the oldest of those ``bot`` commands and leaves the others waiting: that
        is for a long step, which serves what may end it and nothing else.

        Called at the loop boundary, so a command never interrupts a step. One command a
        call: whatever is critical gets its turn before the next. Nothing starts while
        ``abort`` is fired, and a command that is running when it fires ends as preempted.
        """
        if not self._ledger.has_work:
            return False
        self._claim_thread()
        self._announce()
        taken = self._ledger.take(abort, None if only is None else lambda entry: _is_one_of(entry, only))
        if taken is None:
            return False
        entry, prepared = taken
        try:
            outcome = self._run(entry, prepared, abort)
        except BaseException as exc:  # the process is ending, as a restart does it
            with suppress(BaseException):  # nothing may take the place of what is ending it
                self._ledger.finish(entry, _failed(FailureReason.AGENT_STOPPING, type(exc).__name__))
                self._announce()
            raise
        self._ledger.finish(entry, outcome)
        self._announce()
        return True

    def publish_snapshot(self, build: Callable[[], AgentStatus]) -> None:
        """Make what ``build`` returns the newest snapshot, and say which fields changed.

        The event number is read before ``build`` is called. So whatever changed the state
        before publishing an event up to that number, on any thread, is in the snapshot.
        """
        self._claim_thread()
        seq = self._hub.seq
        now = self._utc_now()
        changed = self._snapshots.replace(Published(build(), seq, now))
        if changed:
            self._bus.publish(SnapshotChanged(ts=now, changed=changed))

    # --- inside -----------------------------------------------------------------------

    def _answer(self, envelope: CommandEnvelope) -> CommandAck:
        try:
            prepared = self._registry.prepare(envelope.command)
            new = self._ledger.entry(envelope, prepared)
            ack = self._ledger.known(new)
            if ack is not None:
                return ack  # before the check: a retry gets its command back whatever the check says now
            prepared.check()
        except CommandRefusedError as exc:
            return rejected(envelope.command_id, exc.reason, str(exc))
        except Exception as exc:
            log.exception("control.check_raised", command_id=envelope.command_id)
            return rejected(envelope.command_id, RejectReason.REFUSED, f"its check failed: {type(exc).__name__}")
        return self._ledger.add(new)

    def _claim_thread(self) -> None:
        """The first thread to use the bot's side is the bot thread; any other is refused."""
        thread = threading.get_ident()
        if self._bot_thread is None:
            self._bot_thread = thread
        if self._bot_thread != thread:
            raise WrongThreadError("only the bot thread may run commands and publish snapshots")

    def _run(self, entry: Entry, prepared: Prepared, abort: AbortToken) -> Outcome:
        deadline = Deadline.after(prepared.timeout_s, self._clock)
        try:
            return _finished(entry, prepared.run(CommandContext(entry.command_id, deadline, abort)))
        except AbortedError as exc:
            return _failed(FailureReason.PREEMPTED, exc.reason)
        except WaitTimeoutError as exc:
            return _failed(FailureReason.TIMED_OUT, str(exc))
        except CommandFailedError as exc:
            return _failed(FailureReason.FAILED, str(exc))
        except Exception as exc:
            log.exception("control.command_raised", command_id=entry.command_id)
            return _failed(FailureReason.ERROR, type(exc).__name__)

    def _announce(self) -> None:
        for _ in range(self._ledger.sweep()):  # taken one by one: a failure costs no other command its event
            status = self._ledger.next_end()
            if status is not None:
                self._announce_one(status)
        lost = self._ledger.take_lost()
        if lost:
            log.warning("control.ends_dropped", dropped_count=lost)

    def _announce_one(self, status: CommandStatus) -> None:
        try:
            self._bus.publish(CommandEnded(ts=self._utc_now(), command=status))
        except Exception:
            log.exception("control.announcement_failed", command_id=status.command_id)
        log.info(
            "control.command_ended",
            command_id=status.command_id,
            kind=status.kind.value,
            name=status.name,
            state=status.state.value,
            reason=status.reason.value if status.reason else None,
            detail=status.detail,
            duration_s=status.duration_s,
        )


def _is_one_of(entry: Entry, commands: Collection[BotCommand]) -> bool:
    return entry.kind is CommandKind.BOT and entry.name in commands  # an action may be called "stop" too


def _failed(reason: FailureReason, detail: str) -> Outcome:
    return Outcome(CommandState.FAILED, reason, shorten(detail))


def _finished(entry: Entry, returned: object) -> Outcome:
    """What a handler returned, checked: a handler is our own code, but a wrong return must not end the loop."""
    done = Done() if returned is None else returned
    if not isinstance(done, Done):
        raise TypeError(f"a handler returns Done or None, not {type(done).__name__}")
    if not isinstance(cast("object", done.detail), (str, NoneType)):
        raise TypeError(f"Done.detail is text, not {type(done.detail).__name__}")
    if done.result is not None and type(done.result) is not RESULTS.get(entry.kind):
        raise TypeError(f"a {type(done.result).__name__} is no result of a {entry.kind.value!r} command")
    return Outcome(CommandState.FINISHED, detail=shorten(done.detail), result=done.result)
