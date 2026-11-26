"""Explicit transition-table state machine.

The agent defines its table (``{(state, trigger): Transition}``); this module
only enforces it. Unknown (state, trigger) pairs and refused guards raise
``IllegalTransitionError`` instead of silently changing state, so every state
change in the system is declared in exactly one place and is testable.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

from .errors import IllegalTransitionError
from .timing import SYSTEM_CLOCK, Clock

S = TypeVar("S", bound=Enum)
Guard = Callable[[], bool]
Listener = Callable[["StateChange[S]"], None]

ANY = "*"  # wildcard source state in a table key, e.g. (ANY, "fatal_error")


@dataclass(frozen=True)
class Transition(Generic[S]):
    """Target state plus an optional guard that must return True."""

    target: S
    guard: Guard | None = None
    name: str = ""


@dataclass(frozen=True)
class StateChange(Generic[S]):
    """Delivered to listeners after every successful transition."""

    previous: S
    current: S
    trigger: str
    at: float


class StateMachine(Generic[S]):
    """Thread-safe FSM driven by named triggers."""

    def __init__(
        self,
        initial: S,
        table: Mapping[tuple[S | str, Hashable], Transition[S]],
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._state = initial
        self._since = clock.now()
        self._table = dict(table)
        self._clock = clock
        self._lock = threading.RLock()
        self._listeners: list[Listener[S]] = []

    @property
    def state(self) -> S:
        """The current state."""
        with self._lock:
            return self._state

    @property
    def since(self) -> float:
        """Clock time of the last transition (or construction)."""
        with self._lock:
            return self._since

    def on_change(self, listener: Listener[S]) -> None:
        """Register a callback invoked (outside the lock) after each transition."""
        self._listeners.append(listener)

    def can_fire(self, trigger: str) -> bool:
        """True if ``trigger`` has a transition here and its guard allows it."""
        with self._lock:
            transition = self._lookup(trigger)
            return transition is not None and (transition.guard is None or transition.guard())

    def fire(self, trigger: str) -> S:
        """Apply ``trigger``; returns the new state or raises ``IllegalTransitionError``."""
        with self._lock:
            transition = self._lookup(trigger)
            if transition is None:
                raise IllegalTransitionError(f"no transition from {self._state.name} on {trigger!r}")
            if transition.guard is not None and not transition.guard():
                raise IllegalTransitionError(
                    f"guard refused {self._state.name} -[{trigger}]-> {transition.target.name}"
                )
            change = StateChange(self._state, transition.target, trigger, self._clock.now())
            self._state = transition.target
            self._since = change.at
        for listener in list(self._listeners):
            listener(change)
        return change.current

    def triggers(self) -> list[str]:
        """Triggers valid from the current state (ignoring guards)."""
        with self._lock:
            return sorted({str(t) for (s, t) in self._table if s in (self._state, ANY)})

    def _lookup(self, trigger: str) -> Transition[S] | None:
        transition = self._table.get((self._state, trigger))
        if transition is None:
            transition = self._table.get((ANY, trigger))
        return transition
