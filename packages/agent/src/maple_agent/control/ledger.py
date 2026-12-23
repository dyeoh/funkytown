"""The commands the agent knows: those that wait, the one that runs, and those that ended lately.

The ledger is the queue, the lookup and the memory of idempotency keys in one, because the
three must agree. Everything in it is bounded. Its lock is held for bookkeeping only, never
while a command is checked, run, logged or published.
"""

from __future__ import annotations

import threading
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from maple_contracts.api.v1 import (
    ActionRequest,
    BotRequest,
    CommandAck,
    CommandEnvelope,
    CommandResult,
    CommandState,
    CommandStatus,
    FailureReason,
    RejectReason,
)
from maple_core.timing import Clock

from .registry import Prepared

DURATION_DECIMALS = 3
DETAIL_MAX_LENGTH = 500


@dataclass(frozen=True, slots=True)
class LedgerLimits:
    """How much the ledger holds."""

    queued: int = 32
    ended: int = 256  # past this the oldest outcome is forgotten early, and its key with it
    keep_ended_s: float = 600.0


@dataclass(frozen=True, slots=True)
class Outcome:
    """How a command ended."""

    state: CommandState
    reason: FailureReason | None = None
    detail: str | None = None
    result: CommandResult | None = None


EXPIRED = Outcome(CommandState.EXPIRED, detail="not started in time")


@dataclass(slots=True, eq=False)
class Entry:
    """One accepted command. Only the ledger changes it, under its lock."""

    envelope: CommandEnvelope
    prepared: Prepared
    expires_at: float
    submitted_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    began: float = 0.0
    ended: float = 0.0
    state: CommandState = CommandState.QUEUED
    outcome: Outcome | None = None

    @property
    def command_name(self) -> str | None:
        """The action's name or the bot command; None for the other kinds."""
        command = self.envelope.command
        if isinstance(command, ActionRequest):
            return command.name
        return command.command.value if isinstance(command, BotRequest) else None

    def status(self) -> CommandStatus:
        """The command as the contract shows it."""
        outcome = self.outcome or Outcome(self.state)
        ran = self.started_at is not None and self.ended_at is not None
        return CommandStatus(
            command_id=self.envelope.command_id,
            kind=self.envelope.command.kind,
            name=self.command_name,
            state=self.state,
            reason=outcome.reason,
            detail=outcome.detail[:DETAIL_MAX_LENGTH] if outcome.detail else None,
            result=outcome.result,
            submitted_at=self.submitted_at,
            started_at=self.started_at,
            ended_at=self.ended_at,
            duration_s=round(self.ended - self.began, DURATION_DECIMALS) if ran else None,
        )


@dataclass(slots=True)
class CommandLedger:
    """Thread-safe book of commands. Methods that can end commands return what they ended."""

    clock: Clock
    utc_now: Callable[[], datetime]
    limits: LedgerLimits = field(default_factory=LedgerLimits)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _queue: deque[Entry] = field(default_factory=deque[Entry], init=False)
    _by_id: dict[str, Entry] = field(default_factory=dict[str, Entry], init=False)
    _by_key: dict[str, Entry] = field(default_factory=dict[str, Entry], init=False)
    _ended: OrderedDict[str, Entry] = field(default_factory=OrderedDict[str, Entry], init=False)

    @property
    def idle(self) -> bool:
        """True when nothing waits. Takes no lock: this is what the bot loop asks every turn."""
        return not self._queue

    def known(self, envelope: CommandEnvelope) -> CommandAck | None:
        """The answer to an envelope whose key or id is already in the book, else None."""
        with self._lock:
            self._forget()
            return self._known(envelope)

    def add(self, envelope: CommandEnvelope, prepared: Prepared) -> CommandAck:
        """Queue a checked command, or say why not. Never waits for room."""
        with self._lock:
            self._forget()
            known = self._known(envelope)  # another thread may have sent the same key meanwhile
            if known is not None:
                return known
            if len(self._queue) >= self.limits.queued:
                return _rejected(envelope, RejectReason.QUEUE_FULL, f"{self.limits.queued} commands are waiting")
            entry = Entry(envelope, prepared, self.clock.now() + envelope.expires_in_s, self.utc_now())
            self._by_id[envelope.command_id] = entry
            self._by_key[envelope.idempotency_key] = entry
            self._queue.append(entry)
            return CommandAck(command_id=envelope.command_id, accepted=True, state=entry.state)

    def status(self, command_id: str) -> CommandStatus | None:
        """Where a command is, or None when it is unknown or forgotten."""
        with self._lock:
            self._forget()
            entry = self._by_id.get(command_id)
            return entry.status() if entry is not None else None

    def expire(self) -> list[CommandStatus]:
        """End every waiting command whose time to start has passed."""
        with self._lock:
            now = self.clock.now()
            late = [entry for entry in self._queue if now >= entry.expires_at]
            if late:
                self._queue = deque(entry for entry in self._queue if now < entry.expires_at)
            for entry in late:
                self._end(entry, EXPIRED)
            return [entry.status() for entry in late]

    def start_next(self) -> Entry | None:
        """Take the oldest waiting command and mark it running."""
        with self._lock:
            if not self._queue:
                return None
            entry = self._queue.popleft()
            entry.state = CommandState.RUNNING
            entry.started_at, entry.began = self.utc_now(), self.clock.now()
            return entry

    def finish(self, entry: Entry, outcome: Outcome) -> CommandStatus:
        """Record how a running command ended."""
        with self._lock:
            self._end(entry, outcome)
            return entry.status()

    def _known(self, envelope: CommandEnvelope) -> CommandAck | None:
        first = self._by_key.get(envelope.idempotency_key)
        if first is None:
            if envelope.command_id in self._by_id:
                return _rejected(envelope, RejectReason.ID_IN_USE, "the id belongs to another command")
            return None
        if first.envelope.command != envelope.command:
            return _rejected(envelope, RejectReason.KEY_REUSED, "the idempotency key belongs to another command")
        return CommandAck(command_id=first.envelope.command_id, accepted=True, duplicate=True, state=first.state)

    def _end(self, entry: Entry, outcome: Outcome) -> None:
        entry.state, entry.outcome = outcome.state, outcome
        entry.ended_at, entry.ended = self.utc_now(), self.clock.now()
        self._ended[entry.envelope.command_id] = entry
        if len(self._ended) > self.limits.ended:
            self._drop_oldest()

    def _forget(self) -> None:
        """Drop outcomes past their time."""
        oldest_kept = self.clock.now() - self.limits.keep_ended_s
        while self._ended and next(iter(self._ended.values())).ended <= oldest_kept:
            self._drop_oldest()

    def _drop_oldest(self) -> None:
        command_id, entry = self._ended.popitem(last=False)
        del self._by_id[command_id]
        del self._by_key[entry.envelope.idempotency_key]


def _rejected(envelope: CommandEnvelope, reason: RejectReason, detail: str) -> CommandAck:
    return CommandAck(command_id=envelope.command_id, accepted=False, reason=reason, detail=detail)
