"""The request to end the agent, from whoever makes it: a command, the program, or a bot thread that has died."""

from __future__ import annotations

import threading


class StopRequest:
    """The first who asks gives the reason. The program waits for it and then stops the agent."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asked = threading.Event()
        self._reason = ""
        self._failed = False

    @property
    def asked(self) -> bool:
        """True once somebody has asked."""
        return self._asked.is_set()

    @property
    def reason(self) -> str:
        """Why the agent is to stop; empty while nobody asked."""
        return self._reason

    @property
    def failed(self) -> bool:
        """True when anybody asked because the agent cannot go on, whoever was first."""
        return self._failed

    def ask(self, reason: str, *, failed: bool = False) -> None:
        """Ask the agent to stop. Waits for nothing but another ``ask``."""
        with self._lock:
            self._failed = self._failed or failed
            if not self._asked.is_set():
                self._reason = reason
                self._asked.set()

    def wait(self, timeout_s: float) -> bool:
        """Wait up to ``timeout_s``; True once somebody has asked."""
        return self._asked.wait(timeout_s)
