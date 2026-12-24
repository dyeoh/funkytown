"""The request to end the agent, from whoever makes it: the ``stop`` command or the program itself."""

from __future__ import annotations

import threading


class StopRequest:
    """Set once, by the first who asks. The program waits for it and then stops the agent."""

    def __init__(self) -> None:
        self._asked = threading.Event()
        self._reason = ""

    @property
    def reason(self) -> str:
        """Why the agent is to stop; empty while nobody asked."""
        return self._reason

    def ask(self, reason: str) -> None:
        """Ask the agent to stop. Never waits."""
        if not self._asked.is_set():
            self._reason = reason
            self._asked.set()

    def wait(self, timeout_s: float) -> bool:
        """Wait up to ``timeout_s``; True once somebody has asked."""
        return self._asked.wait(timeout_s)
