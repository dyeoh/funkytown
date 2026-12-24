"""Who may take a thread: a fixed number of places, and few for those who have not shown the token."""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable
from contextlib import suppress

from maple_core.logging import get_logger
from maple_core.timing import Deadline

from .settings import ApiLimits
from .throttle import Throttle

log = get_logger(__name__)


class Visitor:
    """One connection, from the moment it has a place."""

    def __init__(self, host: str, lock: threading.Lock) -> None:
        self.host = host
        self.admitted = False
        self.let_go = threading.Event()  # its place is wanted: stop waiting for it
        self._lock = lock

    def admit(self) -> None:
        """It has shown the token: from now on its place is its own."""
        with self._lock:
            self.admitted = True
            self.let_go.clear()


class ConnectionThreads:
    """The threads that serve connections: at most so many, and all of them known.

    An address keeps at most ``pending`` connections that have not shown the token. One more, and
    the oldest of them is let go, so that sockets which only sit there cannot keep a client out;
    their threads end within ``read_look_s``. Everything is counted under one lock.

    They are daemon threads, so that one stuck in a source can never keep the process alive.
    """

    def __init__(self, limits: ApiLimits, throttle: Throttle) -> None:
        self._limits = limits
        self._throttle = throttle
        self._lock = threading.Lock()
        self._open: dict[Visitor, threading.Thread] = {}  # oldest first

    @property
    def count(self) -> int:
        """How many connections are open."""
        with self._lock:
            return len(self._open)

    def start(self, sock: socket.socket, host: str, serve: Callable[[Visitor], None]) -> bool:
        """Run ``serve`` on a thread of its own and then close ``sock``. False, and nothing runs, without a place."""
        visitor = Visitor(host, self._lock)
        thread = threading.Thread(target=self._run, args=(sock, serve, visitor), name="api-connection", daemon=True)
        with self._lock:
            if not self._has_place(host):
                return False
            thread.start()  # under the lock: a thread that is known has started
            self._open[visitor] = thread
        return True

    def close(self, deadline: Deadline) -> int:
        """Wait for the open connections to end; returns how many are still open when the deadline has passed."""
        with self._lock:
            threads = list(self._open.values())
        for thread in threads:
            thread.join(deadline.remaining())
        return self.count

    def _has_place(self, host: str) -> bool:
        pending = [visitor for visitor in self._open if visitor.host == host and not visitor.admitted]
        limits = self._limits
        if len(self._open) >= limits.connections or len(pending) >= limits.pending + limits.leaving:
            return False
        waiting = [visitor for visitor in pending if not visitor.let_go.is_set()]
        if len(waiting) >= limits.pending:
            waiting[0].let_go.set()
        return True

    def _run(self, sock: socket.socket, serve: Callable[[Visitor], None], visitor: Visitor) -> None:
        try:
            serve(visitor)
        except OSError:  # gone before it was served
            pass
        except Exception:  # noqa: BLE001 (logged with its traceback, at most once a minute)
            self._note_failure()
        finally:
            with suppress(OSError):
                sock.close()
            with self._lock:
                self._open.pop(visitor, None)

    def _note_failure(self) -> None:
        count = self._throttle.count("connection")
        if count:
            log.exception("api.connection_failed", failed_count=count)
