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
REPORTED = MappingProxyType(
    {
        WATCH_ONLY_NAME: InputBackendName.NONE,
        "interception": InputBackendName.INTERCEPTION,
        "fake": InputBackendName.RECORDING,
    }
)


class InputRefusedError(InputBackendError):
    """An event was not sent, on purpose: the agent only watches, or a thread asked that may not send."""


class WatchOnlyBackend:
    """An input backend that sends nothing: every call is counted, logged once a minute, and raises."""

    name = WATCH_ONLY_NAME

    def __init__(self, clock: Clock = SYSTEM_CLOCK) -> None:
        self._throttle = Throttle(clock)
        self.refused = 0

    def key_down(self, key: Key) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refuse("key_down")

    def key_up(self, key: Key) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refuse("key_up")

    def move_to(self, x: int, y: int) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refuse("move")

    def button_down(self, button: Button) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refuse("button_down")

    def button_up(self, button: Button) -> None:  # noqa: ARG002 (the InputBackend signature)
        """Refuse."""
        self._refuse("button_up")

    def cursor_position(self) -> tuple[int, int]:
        """Refuse: whoever asks is about to move it."""
        self._refuse("cursor_position")

    def _refuse(self, kind: str) -> NoReturn:
        self.refused += 1
        count = self._throttle.count(kind)
        if count:
            log.error("input.refused", kind=kind, refused_count=count, reason="watch_only")
        raise InputRefusedError(f"the agent only watches: {kind} was not sent")


class BotThreadBackend:
    """Another backend, for one thread. Before ``claim`` nobody can press anything."""

    def __init__(self, backend: InputBackend) -> None:
        self._backend = backend
        self._owner: int | None = None
        self.name = backend.name

    def claim(self) -> None:
        """The calling thread is the bot thread from now on."""
        self._owner = threading.get_ident()

    def key_down(self, key: Key) -> None:
        """Put ``key`` down; the bot thread only."""
        self._check()
        self._backend.key_down(key)

    def key_up(self, key: Key) -> None:
        """Let ``key`` up, from any thread."""
        self._backend.key_up(key)

    def move_to(self, x: int, y: int) -> None:
        """Move the cursor; the bot thread only."""
        self._check()
        self._backend.move_to(x, y)

    def button_down(self, button: Button) -> None:
        """Put a mouse button down; the bot thread only."""
        self._check()
        self._backend.button_down(button)

    def button_up(self, button: Button) -> None:
        """Let a mouse button up, from any thread."""
        self._backend.button_up(button)

    def cursor_position(self) -> tuple[int, int]:
        """Where the cursor is."""
        return self._backend.cursor_position()

    def _check(self) -> None:
        if threading.get_ident() != self._owner:
            raise InputRefusedError("only the bot thread sends input")


@dataclass(frozen=True, slots=True)
class AgentInput:
    """The input as the rest of the agent gets it: the guard to press through, and what is behind it."""

    guard: KeyGuard
    backend: BotThreadBackend
    refusals: Callable[[], int]  # how many events watch-only has refused

    def info(self) -> InputInfo:
        """The input part of the status snapshot."""
        return InputInfo(backend=REPORTED[self.backend.name])


def open_interception() -> InputBackend:
    """The real backend. Its module is imported here, so that a watch-only agent never loads it."""
    from maple_input.driver import InterceptionBackend

    return InterceptionBackend()


def open_agent_input(
    *, watch_only: bool, open_backend: Callable[[], InputBackend] = open_interception, clock: Clock = SYSTEM_CLOCK
) -> AgentInput:
    """The agent's input. With ``watch_only`` the real backend is not opened: ``open_backend`` is not called."""
    if watch_only:
        refusing = WatchOnlyBackend(clock)
        return _behind_the_guard(refusing, lambda: refusing.refused)
    return _behind_the_guard(open_backend(), lambda: 0)


def _behind_the_guard(backend: InputBackend, refusals: Callable[[], int]) -> AgentInput:
    # No key state: with one, a sweep would let up what a legacy bot on the same desktop holds down.
    own = BotThreadBackend(backend)
    return AgentInput(KeyGuard(own), own, refusals)
