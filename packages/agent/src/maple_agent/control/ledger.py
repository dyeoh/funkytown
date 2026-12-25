"""The commands the agent knows: those that wait, the one that runs, and those that ended lately.

The ledger is the queue, the lookup and the memory of idempotency keys in one, because the
three must agree. It holds at most ``queued`` + 1 + ``ended`` commands (32 waiting, one
running and 256 ended by default), and at most ``ended`` ends that still have to be
announced. It publishes and logs nothing: ends wait in it until the bot thread takes them.

What the threading relies on:

- One lock guards the queue and the indexes. It is held for bookkeeping only: contract models
  are built, and commands checked and run, outside it.
- What happens to a command is one frozen ``Stage`` that is replaced, never changed. A thread
  that has read ``entry.stage`` has a consistent picture without the lock.
- ``has_work`` is a plain attribute, set under the lock and read without it. CPython reads and
  writes an attribute in one step, so the bot loop sees the old or the new value; seeing the
  old one costs it one turn.
"""

from __future__ import annotations

import math
import threading
from bisect import insort
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType

from maple_contracts.api.v1 import (
    CommandAck,
    CommandEnvelope,
    CommandKind,
    CommandResult,
    CommandState,
    CommandStatus,
    FailureReason,
    RejectReason,
)
from maple_core.timing import AbortToken, Clock

from .registry import Prepared

DURATION_DECIMALS = 3
DETAIL_MAX_LENGTH = 500
REFUSALS = MappingProxyType(
    {
        RejectReason.QUEUE_FULL: "too many commands are waiting",
        RejectReason.ID_IN_USE: "the id belongs to another command",
        RejectReason.KEY_REUSED: "the idempotency key belongs to another command",
        RejectReason.AGENT_STOPPING: "the agent is stopping",
    }
)


def shorten(detail: str | None) -> str | None:
    """``detail`` cut to ``DETAIL_MAX_LENGTH``."""
    return detail[:DETAIL_MAX_LENGTH] if detail else None


def rejected(command_id: str, reason: RejectReason, detail: str) -> CommandAck:
    """The answer to a command that is not accepted."""
    return CommandAck(command_id=command_id, accepted=False, reason=reason, detail=shorten(detail))


@dataclass(frozen=True, slots=True)
class LedgerLimits:
    """How much the ledger holds."""

    queued: int = 32
    ended: int = 256  # past this the oldest outcome is forgotten early, and its key with it
    keep_ended_s: float = 600.0

    def __post_init__(self) -> None:
        if self.queued < 1 or self.ended < 1 or not (0 < self.keep_ended_s < math.inf):
            raise ValueError(f"limits must be positive and finite: {self}")


@dataclass(frozen=True, slots=True)
class Outcome:
    """How a command that was started ended."""

    state: CommandState
    reason: FailureReason | None = None
    detail: str | None = None
    result: CommandResult | None = None


@dataclass(frozen=True, slots=True)
class Stage:
    """Where a command is in its life. ``began`` and ``ended`` are clock times."""

    outcome: Outcome
    started_at: datetime | None = None
    began: float | None = None
    ended_at: datetime | None = None
    ended: float | None = None


QUEUED = Stage(Outcome(CommandState.QUEUED))
EXPIRED = Outcome(CommandState.EXPIRED, detail="not started in time")


@dataclass(slots=True, eq=False)
class Entry:
    """One accepted command. Only ``stage`` and ``prepared`` change, and only the ledger changes them."""

    command_id: str
    key: str
    prepared: Prepared | None  # None once the command has ended: only its fingerprint is kept
    submitted_at: datetime
    expires_at: datetime
    due: float  # ``expires_at`` on the clock
    kind: CommandKind
    name: str | None
    fingerprint: str
    stage: Stage = QUEUED

    @property
    def ended(self) -> float:
        """Clock time of the end; infinity before it."""
        return math.inf if self.stage.ended is None else self.stage.ended

    def overdue_stage(self) -> Stage:
        """The stage of a command nobody started: it ended when it was due, whenever that is noticed."""
        return Stage(EXPIRED, ended_at=self.expires_at, ended=self.due)


class CommandLedger:
    """Thread-safe book of commands. ``take`` and ``finish`` are for the bot thread."""

    def __init__(self, clock: Clock, utc_now: Callable[[], datetime], limits: LedgerLimits, stream_id: str) -> None:
        self.has_work = False  # a command waits, or an end has to be announced; read without the lock
        self._clock = clock
        self._utc_now = utc_now
        self._limits = limits
        self._stream_id = stream_id
        self._lock = threading.Lock()
        self._closed = False
        self._queue: deque[Entry] = deque()
        self._by_id: dict[str, Entry] = {}
        self._by_key: dict[str, Entry] = {}
        self._ended: list[Entry] = []  # by time of end
        self._unannounced: deque[Entry] = deque()
        self._lost = 0

    # --- any thread -------------------------------------------------------------------

    def entry(self, envelope: CommandEnvelope, prepared: Prepared) -> Entry:
        """A new command, not in the book yet."""
        now = self._utc_now()
        return Entry(
            command_id=envelope.command_id,
            key=envelope.idempotency_key,
            prepared=prepared,
            submitted_at=now,
            expires_at=now + timedelta(seconds=envelope.expires_in_s),
            due=self._clock.now() + envelope.expires_in_s,
            kind=prepared.kind,
            name=prepared.name,
            fingerprint=prepared.fingerprint,
        )

    def known(self, new: Entry) -> CommandAck | None:
        """The answer when the key or the id of ``new`` is already in the book, else None."""
        now = self._clock.now()
        with self._lock:
            self._sweep(now)
            found = self._find(new)
        return None if found is None else self._answer(new, found)

    def add(self, new: Entry) -> CommandAck:
        """Queue a checked command, or say why not. Never waits for room."""
        now = self._clock.now()
        with self._lock:
            self._sweep(now)
            found = self._find(new)  # again: another thread may have sent the same key meanwhile
            if found is None:
                found = self._refusal() or new
            if found is new:
                self._by_id[new.command_id] = self._by_key[new.key] = new
                self._queue.append(new)
                self.has_work = True
        return self._answer(new, found)

    def status(self, command_id: str) -> CommandStatus | None:
        """Where a command is, or None when it is unknown or forgotten. Changes nothing."""
        now = self._clock.now()
        with self._lock:
            entry = self._by_id.get(command_id)
        if entry is None:
            return None
        stage = entry.stage
        if stage is QUEUED and now >= entry.due:
            stage = entry.overdue_stage()  # the bot thread will find it so
        if stage.ended is not None and stage.ended <= now - self._limits.keep_ended_s:
            return None
        return self._status(entry, stage)

    def close(self) -> None:
        """Accept nothing more."""
        with self._lock:
            self._closed = True

    # --- the bot thread ---------------------------------------------------------------

    def take(self, abort: AbortToken, wanted: Callable[[Entry], bool] | None = None) -> tuple[Entry, Prepared] | None:
        """The oldest waiting command, or the oldest ``wanted`` one, now running; None when there is none.

        None also when ``abort`` is fired.

        One step under the lock, with the clock read inside it: a command that is overdue, or
        a command at all once ``abort`` has fired, is not started.
        """
        started_at = self._utc_now()
        with self._lock:
            now = self._clock.now()
            self._sweep(now)
            entry = next((waiting for waiting in self._queue if wanted is None or wanted(waiting)), None)
            if abort.fired or entry is None:
                return None
            self._queue.remove(entry)
            entry.stage = Stage(Outcome(CommandState.RUNNING), started_at, now)
            self._mark()
            prepared = entry.prepared
        if prepared is None:
            raise ValueError(f"command {entry.command_id} has already ended")
        return entry, prepared

    def finish(self, entry: Entry, outcome: Outcome) -> None:
        """Record how a running command ended."""
        begun = entry.stage
        stage = Stage(outcome, begun.started_at, begun.began, self._utc_now(), self._clock.now())
        self._status(entry, stage)  # raises here, before anything has changed, if the outcome is no good
        with self._lock:
            self._end(entry, stage)
            self._mark()

    def sweep(self) -> int:
        """End the waiting commands that are overdue; returns how many ends wait to be announced."""
        now = self._clock.now()
        with self._lock:
            self._sweep(now)
            return len(self._unannounced)

    def next_end(self) -> CommandStatus | None:
        """The oldest end not announced yet, given out once."""
        with self._lock:
            entry = self._unannounced.popleft() if self._unannounced else None
            self._mark()
        return None if entry is None else self._status(entry, entry.stage)

    def take_lost(self) -> int:
        """How many ends were dropped unannounced since the last call, because too many waited."""
        with self._lock:
            lost, self._lost = self._lost, 0
        return lost

    # --- inside, with the lock held ---------------------------------------------------

    def _find(self, new: Entry) -> Entry | RejectReason | None:
        first = self._by_key.get(new.key)
        if first is None:
            return RejectReason.ID_IN_USE if new.command_id in self._by_id else None
        return first if first.fingerprint == new.fingerprint else RejectReason.KEY_REUSED

    def _refusal(self) -> RejectReason | None:
        if self._closed:
            return RejectReason.AGENT_STOPPING
        return RejectReason.QUEUE_FULL if len(self._queue) >= self._limits.queued else None

    def _sweep(self, now: float) -> None:
        """End what is overdue and forget what ended long ago."""
        for entry in [waiting for waiting in self._queue if now >= waiting.due]:
            self._queue.remove(entry)
            self._end(entry, entry.overdue_stage())
        while self._ended and self._ended[0].ended <= now - self._limits.keep_ended_s:
            self._drop_oldest()
        self._mark()

    def _end(self, entry: Entry, stage: Stage) -> None:
        if entry.stage.ended is not None:
            raise ValueError(f"command {entry.command_id} has already ended")
        entry.stage, entry.prepared = stage, None
        insort(self._ended, entry, key=lambda ended: ended.ended)
        self._unannounced.append(entry)
        if len(self._ended) > self._limits.ended:
            self._drop_oldest()
        if len(self._unannounced) > self._limits.ended:
            self._unannounced.popleft()
            self._lost += 1

    def _drop_oldest(self) -> None:
        entry = self._ended.pop(0)
        del self._by_id[entry.command_id]
        del self._by_key[entry.key]

    def _mark(self) -> None:
        self.has_work = bool(self._queue or self._unannounced)

    # --- inside, without the lock -----------------------------------------------------

    def _answer(self, new: Entry, found: Entry | RejectReason) -> CommandAck:
        if isinstance(found, RejectReason):
            return rejected(new.command_id, found, REFUSALS[found])
        return CommandAck(
            command_id=found.command_id,
            accepted=True,
            duplicate=found is not new,
            state=found.stage.outcome.state,
            expires_at=found.expires_at,
        )

    def _status(self, entry: Entry, stage: Stage) -> CommandStatus:
        duration_s = None
        if stage.began is not None and stage.ended is not None:
            duration_s = round(stage.ended - stage.began, DURATION_DECIMALS)
        return CommandStatus(
            stream_id=self._stream_id,
            command_id=entry.command_id,
            idempotency_key=entry.key,
            kind=entry.kind,
            name=entry.name,
            state=stage.outcome.state,
            reason=stage.outcome.reason,
            detail=stage.outcome.detail,
            result=stage.outcome.result,
            submitted_at=entry.submitted_at,
            expires_at=entry.expires_at,
            started_at=stage.started_at,
            ended_at=stage.ended_at,
            duration_s=duration_s,
        )
