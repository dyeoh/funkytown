"""The agent's way to the keyboard and the mouse, and the lock on it.

Watch-only (the default): the backend is ``WatchOnlyBackend``, which sends nothing and refuses
everything. The real one is not even loaded, and nothing in a running agent can put it in place.

Whatever the backend is, ``BotThreadBackend`` stands before it: only the bot thread may press, move
or click (ADR-0003). Letting go is allowed from any thread, so that an agent whose bot thread hangs
can still be stopped without leaving a key down.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import NoReturn

from maple_contracts.api.v1 import InputBackendName, InputInfo
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_input.backend import Button, InputBackend, InputBackendError
from maple_input.guard import KeyGuard
from maple_input.keys import Key

from ..api.throttle import Throttle

log = get_logger(__name__)

WATCH_ONLY_NAME = "none"
WATCH_ONLY = "the agent only watches"
DISARM_WAIT_S = 0.2
REPORTED = MappingProxyType(
    {
        WATCH_ONLY_NAME: InputBackendName.NONE,
        "interception": InputBackendName.INTERCEPTION,
        "fake": InputBackendName.RECORDING,
    }
)


class InputRefusedError(InputBackendError):
    """An event was not sent, on purpose: the agent only watches, or a thread asked that may not send."""


class Refusals:
    """Counts what was refused, from any thread, and logs it once a minute for each kind and reason."""

    def __init__(self, clock: Clock = SYSTEM_CLOCK) -> None:
        self._throttle = Throttle(clock)
        self._lock = threading.Lock()
        self._count = 0

    @property
    def count(self) -> int:
        """How many there were."""
        return self._count

    def refuse(self, kind: str, reason: str) -> NoReturn:
        """Count one more, and raise."""
        with self._lock:
            self._count += 1
        due = self._throttle.count(f"{kind} {reason}")
        if due:
            log.error("input.refused", kind=kind, reason=reason, refused_count=due)
        raise InputRefusedError(f"{kind} was not sent: {reason}")


class WatchOnlyBackend:
    """An input backend that sends nothing: every call is counted, logged once a minute, and raises."""

    name = WATCH_ONLY_NAME

    def __init__(self, refusals: Refusals | None = None) -> None:
        self._refusals = refusals or Refusals()

    def key_down(self, key: Key) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refusals.refuse("key_down", WATCH_ONLY)

    def key_up(self, key: Key) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refusals.refuse("key_up", WATCH_ONLY)

    def move_to(self, x: int, y: int) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refusals.refuse("move", WATCH_ONLY)

    def button_down(self, button: Button) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refusals.refuse("button_down", WATCH_ONLY)

    def button_up(self, button: Button) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refusals.refuse("button_up", WATCH_ONLY)

    def cursor_position(self) -> tuple[int, int]:
        """Refuse: whoever asks is about to move it."""
        self._refusals.refuse("cursor_position", WATCH_ONLY)


class BotThreadBackend:
    """Another backend, for one thread, until it is disarmed. Before ``claim`` nobody can use it."""

    def __init__(self, backend: InputBackend, refusals: Refusals | None = None) -> None:
        self._backend = backend
        self._refusals = refusals or Refusals()
        self._sending = threading.Lock()  # the check and the event are one step for ``disarm``
        self._owner: int | None = None
        self._armed = True
        self.name = backend.name

    def claim(self) -> None:
        """The calling thread is the bot thread, for good. Once only, by whichever thread."""
        with self._sending:
            if self._owner is not None or not self._armed:
                self._refusals.refuse("claim", "already claimed or disarmed")
            self._owner = threading.get_ident()

    def disarm(self) -> None:
        """Refuse every press, move and click from now on, whoever asks. Letting go stays possible.

        One event that is being sent at this moment is waited for, briefly: a driver that hangs must
        not hang the stop as well.
        """
        self._armed = False
        if self._sending.acquire(timeout=DISARM_WAIT_S):
            self._sending.release()

    def key_down(self, key: Key) -> None:
        """Put ``key`` down; the bot thread only."""
        with self._sending:
            self._check("key_down")
            self._backend.key_down(key)

    def key_up(self, key: Key) -> None:
        """Let ``key`` up, from any thread."""
        self._backend.key_up(key)

    def move_to(self, x: int, y: int) -> None:
        """Move the cursor; the bot thread only."""
        with self._sending:
            self._check("move")
            self._backend.move_to(x, y)

    def button_down(self, button: Button) -> None:
        """Put a mouse button down; the bot thread only."""
        with self._sending:
            self._check("button_down")
            self._backend.button_down(button)

    def button_up(self, button: Button) -> None:
        """Let a mouse button up, from any thread."""
        self._backend.button_up(button)

    def cursor_position(self) -> tuple[int, int]:
        """Where the cursor is; the bot thread only."""
        with self._sending:
            self._check("cursor_position")
            return self._backend.cursor_position()

    def _check(self, kind: str) -> None:
        if not self._armed:
            self._refusals.refuse(kind, "the agent is stopping")
        if threading.get_ident() != self._owner:
            self._refusals.refuse(kind, "only the bot thread sends input")


@dataclass(frozen=True, slots=True)
class AgentInput:
    """The input as the rest of the agent gets it: the guard to press through, and what is behind it."""

    guard: KeyGuard
    backend: BotThreadBackend
    refusals: Refusals

    def info(self) -> InputInfo:
        """The input part of the status snapshot."""
        return InputInfo(backend=REPORTED[self.backend.name])

    def let_go(self) -> None:
        """Let every key up that the guard holds, and forget its holds. Does and logs nothing when it has none."""
        guard = self.guard
        if guard.down_keys or guard.holds or guard.suspended_now:
            guard.release_all()

    def disarm_and_let_go(self) -> None:
        """For the end, from any thread: nothing goes down any more, and then everything goes up."""
        self.backend.disarm()
        self.let_go()


def open_interception() -> InputBackend:
    """The real backend. Its module is imported here, so that a watch-only agent never loads it."""
    from maple_input.driver import InterceptionBackend

    return InterceptionBackend()


def open_agent_input(
    *, watch_only: bool, open_backend: Callable[[], InputBackend] = open_interception, clock: Clock = SYSTEM_CLOCK
) -> AgentInput:
    """The agent's input. With ``watch_only`` the real backend is not opened: ``open_backend`` is not called."""
    refusals = Refusals(clock)
    backend = WatchOnlyBackend(refusals) if watch_only else open_backend()
    own = BotThreadBackend(backend, refusals)
    # No key state: with one, a sweep would let up what a legacy bot on the same desktop holds down.
    return AgentInput(KeyGuard(own), own, refusals)
