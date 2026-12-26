"""Ctrl+C: once it ends the check, and after that it cannot disturb the ending."""

from __future__ import annotations

import signal
import threading
from types import FrameType, TracebackType
from typing import Any, Self


class Interrupts:
    """While it is entered the first Ctrl+C raises ``KeyboardInterrupt``, unless ``ignore`` came first, and no other."""

    def __init__(self) -> None:
        self._ignored = False
        self._before: Any = None

    def ignore(self) -> None:
        """From now on nothing interrupts: the agent is being ended and the result written."""
        self._ignored = True

    def __enter__(self) -> Self:
        if (
            threading.current_thread() is threading.main_thread()
        ):  # only there can it be changed, and only there it comes
            self._before = signal.signal(signal.SIGINT, self._come)
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        if self._before is not None:
            signal.signal(signal.SIGINT, self._before)

    def _come(self, _number: int, _frame: FrameType | None) -> None:
        if self._ignored:
            return
        self._ignored = True
        raise KeyboardInterrupt
