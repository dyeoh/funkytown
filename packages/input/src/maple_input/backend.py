"""What sends a key or mouse event, and a stand-in for tests.

A backend is instant: one call is one event, with no pause before or after.
Pauses between events belong to whoever composes them into a press or a
click, on an injected clock, where they can be aborted (ADR-0003).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from maple_core.timing import SYSTEM_CLOCK, Clock

from .keys import Key

Button = Literal["left", "right"]
KEY_DOWN, KEY_UP, MOVE, BUTTON_DOWN, BUTTON_UP = "key_down", "key_up", "move", "button_down", "button_up"


class InputBackendError(RuntimeError):
    """The backend cannot send: the driver is not installed, or a send failed."""


class InputBackend(Protocol):
    """Sends single key and mouse events. Screen coordinates are pixels of the primary display."""

    name: str

    def key_down(self, key: Key) -> None:
        """Put ``key`` down."""
        ...

    def key_up(self, key: Key) -> None:
        """Let ``key`` up."""
        ...

    def move_to(self, x: int, y: int) -> None:
        """Put the cursor at ``(x, y)``."""
        ...

    def button_down(self, button: Button) -> None:
        """Put a mouse button down where the cursor is."""
        ...

    def button_up(self, button: Button) -> None:
        """Let a mouse button up."""
        ...

    def cursor_position(self) -> tuple[int, int]:
        """Where the cursor is."""
        ...


@dataclass(frozen=True, slots=True)
class InputEvent:
    """One event a ``FakeBackend`` was asked to send."""

    at: float  # the clock's time
    kind: str  # KEY_DOWN, KEY_UP, MOVE, BUTTON_DOWN or BUTTON_UP
    what: str  # the key's name, the button, or "x,y"


class FakeBackend:
    """A backend that sends nothing and writes down what it was asked to send.

    ``fail_next`` makes the next call of that kind raise ``InputBackendError``
    once; ``broken`` makes every call raise until it is cleared.
    """

    name = "fake"

    def __init__(self, clock: Clock = SYSTEM_CLOCK) -> None:
        self._clock = clock
        self.events: list[InputEvent] = []
        self.cursor = (0, 0)
        self.broken = False
        self._fail_next: list[str] = []

    def fail_next(self, kind: str) -> None:
        """Make the next ``kind`` event raise instead of being recorded."""
        self._fail_next.append(kind)

    def key_down(self, key: Key) -> None:
        """Record a key going down."""
        self._record(KEY_DOWN, key.name)

    def key_up(self, key: Key) -> None:
        """Record a key coming up."""
        self._record(KEY_UP, key.name)

    def move_to(self, x: int, y: int) -> None:
        """Record a move and put the fake cursor there."""
        self._record(MOVE, f"{x},{y}")
        self.cursor = (x, y)

    def button_down(self, button: Button) -> None:
        """Record a button going down."""
        self._record(BUTTON_DOWN, button)

    def button_up(self, button: Button) -> None:
        """Record a button coming up."""
        self._record(BUTTON_UP, button)

    def cursor_position(self) -> tuple[int, int]:
        """Where the last move put the fake cursor."""
        return self.cursor

    def sent(self) -> list[tuple[str, str]]:
        """``(kind, what)`` of every recorded event, in order."""
        return [(event.kind, event.what) for event in self.events]

    def _record(self, kind: str, what: str) -> None:
        if self.broken:
            raise InputBackendError(f"fake backend is broken: {kind} {what}")
        if kind in self._fail_next:
            self._fail_next.remove(kind)
            raise InputBackendError(f"fake backend failed once: {kind} {what}")
        self.events.append(InputEvent(self._clock.now(), kind, what))
