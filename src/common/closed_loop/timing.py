# Vendored from packages/core/src/maple_core/timing.py (monorepo port/movement@5859f0f).
# Do not edit here: change it in the monorepo and re-copy.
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
import weakref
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

    ``fire(reason)`` is thread-safe and sticky until ``reset()``. Firing is
    pushed down to child tokens immediately (no polling), so one CRITICAL
    preemption wakes every nested wait of the running step at once, and
    ``wait`` is a plain OS event wait with no idle wake-ups.
    """

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason = ""
        self._lock = threading.Lock()
        self._children: weakref.WeakSet[AbortToken] = weakref.WeakSet()
        # Strong ref upward, weak refs downward: a live descendant keeps its whole
        # ancestor chain alive (so propagation can reach it), while finished step
        # tokens are collected without the parent leaking them.
        self._parent: AbortToken | None = None

    def fire(self, reason: str = "aborted") -> None:
        """Request cancellation of this token and all its children (thread-safe)."""
        with self._lock:
            if not self._event.is_set():
                self._reason = reason
                self._event.set()
            children = list(self._children)
        for child in children:
            child.fire(reason)

    def reset(self) -> None:
        """Clear this token and its children so they can be reused for the next step."""
        with self._lock:
            self._reason = ""
            self._event.clear()
            children = list(self._children)
        for child in children:
            child.reset()

    @property
    def fired(self) -> bool:
        """True once this token (or an ancestor, via propagation) has fired."""
        return self._event.is_set()

    @property
    def reason(self) -> str:
        """Why it fired (empty if it has not)."""
        return self._reason if self._event.is_set() else ""

    def check(self) -> None:
        """Raise ``AbortedError`` if this token has fired."""
        if self._event.is_set():
            raise AbortedError(self._reason)

    def child(self) -> AbortToken:
        """A token that also fires when this one does (for nested steps).

        Children are held weakly, so short-lived step tokens never leak.
        """
        token = AbortToken()
        token._parent = self
        with self._lock:
            self._children.add(token)
            already = self._event.is_set()
            reason = self._reason
        if already:
            token.fire(reason)
        return token

    def wait(self, timeout: float) -> bool:
        """Block up to ``timeout`` seconds; True if fired meanwhile."""
        return self._event.wait(timeout)


class _NeverToken(AbortToken):
    """A token that can never fire, so it cannot poison every wait in the process."""

    def fire(self, reason: str = "aborted") -> None:
        """Refuse: firing the shared NEVER token would abort unrelated waits."""
        raise RuntimeError(f"NEVER cannot be fired (reason={reason!r}); use a dedicated AbortToken")

    def reset(self) -> None:
        """No-op: NEVER is never fired."""


NEVER: AbortToken = _NeverToken()  # for call sites that cannot be preempted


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
