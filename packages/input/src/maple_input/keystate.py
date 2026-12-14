"""Asking Windows which keys are down.

``GetAsyncKeyState`` reads the state of the whole desktop session without
installing a keyboard hook (the ``keyboard`` library's hook could block
typing system-wide after the process ended). It sees every key that is
down, whoever pressed it: the bot through the driver, or a person.
"""

from __future__ import annotations

import sys
from typing import Protocol

from maple_core.timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep

from .keys import Key, known_keys

DOWN_NOW = 0x8000  # the other bit GetAsyncKeyState sets (0x0001) means "pressed since the last call"
POLL_S = 0.005
RELEASE_POLL_S = 0.01


class KeyState(Protocol):
    """Tells whether a key is down right now."""

    def is_down(self, key: Key) -> bool:
        """True while ``key`` is down."""
        ...


class WindowsKeyState:
    """The desktop session's key state, from ``GetAsyncKeyState``."""

    def is_down(self, key: Key) -> bool:
        """True while ``key`` is down in this desktop session (always False off Windows)."""
        return bool(_async_key_state(key.vk) & DOWN_NOW)


class FakeKeyState:
    """A key state a test sets by hand: the names in ``down`` are down."""

    def __init__(self, down: set[str] | None = None) -> None:
        self.down: set[str] = set(down or ())

    def is_down(self, key: Key) -> bool:
        """True if the test put ``key`` in ``down``."""
        return key.name in self.down


def _async_key_state(vk: int) -> int:
    if sys.platform != "win32":
        return 0
    import ctypes

    return int(ctypes.windll.user32.GetAsyncKeyState(vk))


def first_down(state: KeyState, keys: tuple[Key, ...] | None = None) -> Key | None:
    """The first of ``keys`` (default: every known key) that is down, or None."""
    for key in keys if keys is not None else known_keys():
        if state.is_down(key):
            return key
    return None


def wait_for_press(
    state: KeyState, deadline: Deadline, abort: AbortToken = NEVER, clock: Clock = SYSTEM_CLOCK
) -> Key | None:
    """The next key pressed and let go again, or None when ``deadline`` passes (for binding a hotkey).

    It returns once the key is up again, so the press is not read twice.
    Raises ``AbortedError`` if ``abort`` fires.
    """
    while not deadline.expired:
        key = first_down(state)
        if key is None:
            sleep(POLL_S, abort, clock)
            continue
        while state.is_down(key):
            if deadline.expired:
                return None  # still held: not a finished press
            sleep(RELEASE_POLL_S, abort, clock)
        return key
    return None
