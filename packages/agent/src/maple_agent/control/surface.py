"""The control surface: one object with a side for the bot loop and a side for everybody else.

Everybody else, which is the local API, gets it as a ``ControlClient``. The bot loop calls
``run_next`` at its loop boundary and ``publish_snapshot`` when it has something to show.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from maple_contracts.api.v1 import (
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandState,
    CommandStatus,
    FailureReason,
    SnapshotChanged,
    StatusResponse,
)
from maple_core.bus import DEFAULT_QUEUE_SIZE, EventBus
from maple_core.errors import AbortedError, WaitTimeoutError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline

from .events import EventHub, EventListener
from .ledger import CommandLedger, Entry, LedgerLimits, Outcome
from .registry import CommandContext, CommandFailedError, CommandRefusedError, CommandRegistry, Done, Prepared
from .snapshots import SnapshotSlot

log = get_logger(__name__)


class ControlClient(Protocol):
    """What may be called from outside the bot thread, from any thread. Only ``EventListener.get`` waits."""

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
        """A listener for every event from now on; raises ``TooManyListenersError``."""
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
        self._ledger = CommandLedger(options.clock, options.utc_now, options.limits)
        self._snapshots = SnapshotSlot()
        self._hub = EventHub(bus, options.stream_id)

    # --- any thread (ControlClient) ---------------------------------------------------

    def submit(self, envelope: CommandEnvelope) -> CommandAck:
        """Queue a command, or refuse it with a reason. Never waits for the bot thread."""
        self._expire()  # commands nobody will start any more must not fill the queue
        ack = self._ledger.known(envelope) or self._check_and_add(envelope)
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
        """State and outcome of a command; None when it is unknown or forgotten."""
        self._expire()
        return self._ledger.status(command_id)

    def snapshot(self) -> StatusResponse | None:
        """The newest snapshot; None before the first. Takes no lock."""
        return self._snapshots.latest()

    def listen(self, maxsize: int = DEFAULT_QUEUE_SIZE) -> EventListener:
        """A listener for every event from now on; raises ``TooManyListenersError``."""
        return self._hub.listen(maxsize)

    # --- the bot thread ---------------------------------------------------------------

    def run_next(self, abort: AbortToken) -> bool:
        """Run the oldest waiting command, if any; True when one ran.

        Called at the loop boundary, so a command never interrupts a step. One command a
        call: whatever is critical gets its turn before the next. Nothing starts while
        ``abort`` is fired, and a command that is running when it fires ends as preempted.
        """
        if self._ledger.idle or abort.fired:
            return False
        self._expire()
        entry = self._ledger.start_next()
        if entry is None:
            return False
        outcome = Outcome(CommandState.FAILED, FailureReason.ERROR, "the agent was stopping")
        try:
            outcome = self._run(entry, abort)
        finally:  # also when the handler ends the process: no command stays "running"
            self._publish_end(self._ledger.finish(entry, outcome))
        return True

    def publish_snapshot(self, snapshot: StatusResponse) -> None:
        """Make ``snapshot`` the newest one, and say which fields changed."""
        changed = self._snapshots.replace(snapshot)
        if changed:
            self._bus.publish(SnapshotChanged(ts=self._utc_now(), changed=changed))

    # --- inside -----------------------------------------------------------------------

    def _check_and_add(self, envelope: CommandEnvelope) -> CommandAck:
        try:
            prepared: Prepared = self._registry.prepare(envelope.command)
        except CommandRefusedError as exc:
            return CommandAck(command_id=envelope.command_id, accepted=False, reason=exc.reason, detail=str(exc))
        return self._ledger.add(envelope, prepared)

    def _run(self, entry: Entry, abort: AbortToken) -> Outcome:
        deadline = Deadline.after(entry.prepared.timeout_s, self._clock)
        context = CommandContext(entry.envelope.command_id, deadline, abort)
        try:
            done = entry.prepared.run(context) or Done()
        except AbortedError as exc:
            return Outcome(CommandState.FAILED, FailureReason.PREEMPTED, exc.reason)
        except WaitTimeoutError as exc:
            return Outcome(CommandState.FAILED, FailureReason.TIMED_OUT, str(exc))
        except CommandFailedError as exc:
            return Outcome(CommandState.FAILED, FailureReason.FAILED, str(exc))
        except Exception as exc:
            log.exception("control.command_raised", command_id=context.command_id)
            return Outcome(CommandState.FAILED, FailureReason.ERROR, type(exc).__name__)
        return Outcome(CommandState.FINISHED, detail=done.detail, result=done.result)

    def _expire(self) -> None:
        if self._ledger.idle:
            return
        for status in self._ledger.expire():
            self._publish_end(status)

    def _publish_end(self, status: CommandStatus) -> None:
        log.info(
            "control.command_ended",
            command_id=status.command_id,
            kind=status.kind,
            name=status.name,
            state=status.state.value,
            reason=status.reason.value if status.reason else None,
            detail=status.detail,
            duration_s=status.duration_s,
        )
        self._bus.publish(CommandEnded(ts=self._utc_now(), command=status))
