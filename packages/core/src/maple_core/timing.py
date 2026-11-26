"""Deadlines, abort tokens and interruptible waits (ADR-003).

Rules enforced by this module and by lint:

* Every wait has a timeout: pass a ``Deadline``; there is no unbounded wait.
* Every sleep is interruptible: ``sleep()`` returns early (raising ``AbortedError``)
  as soon as its ``AbortToken`` fires, so a lie detector or death can preempt
  a combo or a walk within one step. Raw ``time.sleep`` is banned in agent code.
* Timing uses ``time.perf_counter`` through an injectable ``Clock`` so tests
  can run without real time passing.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .errors import AbortedError, WaitTimeoutError

DEFAULT_POLL_S = 0.01  # poll interval for wait_until when the caller gives none


class Clock(Protocol):
    """Monotonic clock in seconds."""

    def now(self) -> float:
        """Current time in seconds (arbitrary epoch, never goes backwards)."""
        ...


class PerfClock:
    """Real clock backed by ``time.perf_counter``."""

    def now(self) -> float:
        """``time.perf_counter()``."""
        return time.perf_counter()


class FakeClock:
    """Manually advanced clock for tests (``sleep`` advances it instantly)."""

    def __init__(self, start: float = 0.0) -> None:
        self._t = start
        self._lock = threading.Lock()

    def now(self) -> float:
        """The manually set time."""
        with self._lock:
            return self._t

    def advance(self, seconds: float) -> None:
        """Move time forward by ``seconds``."""
        with self._lock:
            self._t += seconds


SYSTEM_CLOCK = PerfClock()


class AbortToken:
    """Cooperative cancellation shared between a requester and a worker.

    ``fire(reason)`` is thread-safe and sticky until ``reset()``. Child tokens
    fire when their parent fires, so one CRITICAL preemption cancels every
    nested wait of the step that is running.
    """

    def __init__(self, parent: AbortToken | None = None) -> None:
        self._event = threading.Event()
        self._reason = ""
        self._parent = parent

    def fire(self, reason: str = "aborted") -> None:
        """Request cancellation (thread-safe, idempotent)."""
        self._reason = reason
        self._event.set()

    def reset(self) -> None:
        """Clear this token so it can be reused for the next step."""
        self._reason = ""
        self._event.clear()

    @property
    def fired(self) -> bool:
        """True once this token or any ancestor has fired."""
        if self._event.is_set():
            return True
        return self._parent is not None and self._parent.fired

    @property
    def reason(self) -> str:
        """Why it fired (empty if it has not)."""
        if self._event.is_set():
            return self._reason
        if self._parent is not None:
            return self._parent.reason
        return ""

    def check(self) -> None:
        """Raise ``AbortedError`` if this token (or an ancestor) has fired."""
        if self.fired:
            raise AbortedError(self.reason)

    def child(self) -> AbortToken:
        """A token that also fires when this one does (for nested steps)."""
        return AbortToken(parent=self)

    def wait(self, timeout: float) -> bool:
        """Block up to ``timeout`` seconds; True if fired meanwhile."""
        if self._parent is None:
            return self._event.wait(timeout)
        end = time.perf_counter() + timeout
        while True:
            if self.fired:
                return True
            remaining = end - time.perf_counter()
            if remaining <= 0:
                return False
            self._event.wait(min(remaining, DEFAULT_POLL_S))


NEVER = AbortToken()  # a token nobody fires, for call sites that cannot be preempted


@dataclass
class Deadline:
    """A point in time after which a wait must give up.

    ``Deadline.after(2.0)`` expires two seconds from now. Pass it down instead
    of raw timeouts so nested waits share one budget.
    """

    expires_at: float
    clock: Clock = field(default=SYSTEM_CLOCK)

    @classmethod
    def after(cls, seconds: float, clock: Clock = SYSTEM_CLOCK) -> Deadline:
        """A deadline ``seconds`` from now."""
        return cls(clock.now() + seconds, clock)

    def remaining(self) -> float:
        """Seconds left (never negative)."""
        return max(0.0, self.expires_at - self.clock.now())

    @property
    def expired(self) -> bool:
        """True once the deadline has passed."""
        return self.clock.now() >= self.expires_at

    def check(self, what: str = "operation") -> None:
        """Raise ``WaitTimeoutError`` naming ``what`` if the deadline has passed."""
        if self.expired:
            raise WaitTimeoutError(f"{what} timed out")

    def sub(self, seconds: float) -> Deadline:
        """A child budget: ``seconds`` from now, never later than this deadline."""
        return Deadline(min(self.expires_at, self.clock.now() + seconds), self.clock)


def sleep(seconds: float, abort: AbortToken = NEVER, clock: Clock = SYSTEM_CLOCK) -> None:
    """Sleep ``seconds`` unless aborted (raises ``AbortedError``).

    With a ``FakeClock`` the clock is advanced instead of blocking.
    """
    abort.check()
    if seconds <= 0:
        return
    if isinstance(clock, FakeClock):
        clock.advance(seconds)
        abort.check()
        return
    if abort.wait(seconds):
        raise AbortedError(abort.reason)


def wait_until(
    predicate: Callable[[], bool],
    deadline: Deadline,
    abort: AbortToken = NEVER,
    poll_s: float = DEFAULT_POLL_S,
    what: str = "condition",
) -> None:
    """Poll ``predicate`` until true; raise ``WaitTimeoutError`` or ``AbortedError``."""
    while True:
        if predicate():
            return
        deadline.check(what)
        sleep(min(poll_s, max(deadline.remaining(), 0.0)), abort, deadline.clock)
