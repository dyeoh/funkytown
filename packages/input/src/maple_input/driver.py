"""The Interception driver as an input backend.

``interception-python`` waits after every event it sends: 25 ms after a key
down or up, 30 ms after a mouse button. Here every event is sent without
that wait (a key with a wait of zero; a button with the shortest wait the
package accepts, which Windows rounds up to about half a millisecond).
Whoever needs a pause between events adds it on its own clock.

The driver's device slots are one setting for the whole process: slots 0 to
9 are keyboards, 10 to 19 mice, and every event goes to the selected one.
"""

from __future__ import annotations

import inspect
import sys
from typing import Any

from .backend import Button, InputBackendError
from .keys import Key

INTERCEPTION_NAME = "interception"
MOUSE_SLOTS = range(10, 20)
NO_WAIT = 0
SHORTEST_WAIT_S = 1e-9  # the package replaces a wait of 0 by its 30 ms default
NOT_WINDOWS = "the Interception driver needs Windows"
NO_DESKTOP = "Windows would not give or take the cursor position (no interactive desktop: locked or disconnected?)"


def _load_inputs() -> Any:
    """The package's ``inputs`` module, checked to be usable; raises ``InputBackendError``.

    It is imported here, not at the top of the module: it exists on Windows
    only, and this package must import anywhere.
    """
    if sys.platform != "win32":
        raise InputBackendError(NOT_WINDOWS)
    try:
        import interception
    except ImportError as error:
        raise InputBackendError("the interception-python package is not installed") from error
    inputs: Any = interception.inputs
    if "delay" not in inspect.signature(inputs.key_down).parameters:
        raise InputBackendError("this interception-python cannot send a key without its built-in wait: too old")
    try:
        inputs.get_mouse()
    except Exception as error:
        raise InputBackendError(f"the Interception driver is not usable: {error!r}") from error
    return inputs


def _user32() -> Any:
    if sys.platform != "win32":
        raise InputBackendError(NOT_WINDOWS)
    import ctypes

    return ctypes.windll.user32


class InterceptionBackend:
    """Sends keys and mouse events through the Interception kernel driver."""

    name = INTERCEPTION_NAME

    def __init__(self) -> None:
        self._inputs = _load_inputs()

    # --- events ---------------------------------------------------------------------------

    def key_down(self, key: Key) -> None:
        """Put ``key`` down, with no wait afterwards."""
        self._send(self._inputs.key_down, key.driver_name, NO_WAIT)

    def key_up(self, key: Key) -> None:
        """Let ``key`` up, with no wait afterwards."""
        self._send(self._inputs.key_up, key.driver_name, NO_WAIT)

    def move_to(self, x: int, y: int) -> None:
        """Put the cursor at ``(x, y)`` in one absolute move."""
        self._send(self._inputs.move_to, x, y)

    def button_down(self, button: Button) -> None:
        """Put a mouse button down where the cursor is."""
        self._send(self._inputs.mouse_down, button, SHORTEST_WAIT_S)

    def button_up(self, button: Button) -> None:
        """Let a mouse button up."""
        self._send(self._inputs.mouse_up, button, SHORTEST_WAIT_S)

    def cursor_position(self) -> tuple[int, int]:
        """Where Windows says the cursor is."""
        import ctypes
        from ctypes import wintypes

        point = wintypes.POINT()
        if not _user32().GetCursorPos(ctypes.byref(point)):
            raise InputBackendError(NO_DESKTOP)
        return int(point.x), int(point.y)

    def set_cursor(self, x: int, y: int) -> None:
        """Put the cursor at ``(x, y)`` through Windows, not through the driver (to put it back after a test)."""
        if not _user32().SetCursorPos(x, y):
            raise InputBackendError(NO_DESKTOP)

    # --- device slots ---------------------------------------------------------------------

    def mouse_slot(self) -> int:
        """The mouse slot events are sent to."""
        return int(self._inputs.get_mouse())

    def select_mouse(self, slot: int) -> None:
        """Send mouse events to ``slot`` from now on (process-wide)."""
        self._send(self._inputs.set_devices, mouse=slot)

    def keyboard_slot(self) -> int:
        """The keyboard slot events are sent to."""
        return int(self._inputs.get_keyboard())

    def select_keyboard(self, slot: int) -> None:
        """Send key events to ``slot`` from now on (process-wide)."""
        self._send(self._inputs.set_devices, keyboard=slot)

    def hardware_id(self, slot: int) -> str | None:
        """The hardware id of the device in ``slot``, or None for an empty slot."""
        try:
            context: Any = self._inputs._g_context  # noqa: SLF001 (the package offers no public way to a slot's device)
            found: Any = context.devices[slot].get_HWID()
        except Exception:  # noqa: BLE001 (an empty or invalid slot fails in several ways)
            return None
        return (str(found or "")).strip("\x00").strip() or None

    def _send(self, call: Any, *args: object, **kwargs: object) -> None:
        try:
            call(*args, **kwargs)
        except Exception as error:
            raise InputBackendError(f"{getattr(call, '__name__', 'send')} failed: {error!r}") from error
