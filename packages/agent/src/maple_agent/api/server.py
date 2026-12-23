"""The local API's life: listening, a thread for each connection, and the end of it all."""

from __future__ import annotations

import socket
import socketserver
import sys
import threading
from collections.abc import Callable
from typing import Any

from maple_core.errors import MapleError
from maple_core.logging import get_logger
from maple_core.secrets import SecretResolver
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline

from .auth import TokenGate
from .connection import Connection, Service
from .handlers import Handlers
from .router import Router
from .settings import ApiLimits, ApiSettings
from .sources import ApiSources
from .throttle import Throttle

log = get_logger(__name__)

BACKLOG = 16  # connections the system holds until the listening thread takes them


class ConnectionThreads:
    """The threads that serve connections: at most so many, and all of them known.

    They are daemon threads, so that one stuck in a source can never keep the process alive.
    """

    def __init__(self, limits: ApiLimits) -> None:
        self._limits = limits
        self._places = threading.BoundedSemaphore(limits.connections)
        self._refusals = threading.BoundedSemaphore(limits.refusals)
        self._lock = threading.Lock()
        self._open: set[threading.Thread] = set()

    @property
    def count(self) -> int:
        """How many connections are open, those being refused included."""
        with self._lock:
            return len(self._open)

    def start(self, sock: socket.socket, serve: Callable[[bool], None]) -> bool:
        """Run ``serve(busy)`` on a thread of its own and then close ``sock``.

        ``busy`` is set when every place is taken. False when even the threads that say so are:
        then nothing runs, and the caller closes ``sock``.
        """
        busy = not self._places.acquire(blocking=False)
        if busy and not self._refusals.acquire(blocking=False):
            return False
        place = self._refusals if busy else self._places
        thread = threading.Thread(target=self._run, args=(sock, serve, place, busy), name="api-connection", daemon=True)
        with self._lock:
            self._open.add(thread)
        try:
            thread.start()
        except RuntimeError:  # the system gives no more threads
            self._forget(thread, place)
            raise
        return True

    def close(self, deadline: Deadline) -> int:
        """Wait for the open connections to end; returns how many are still open when the deadline has passed."""
        with self._lock:
            threads = list(self._open)
        for thread in threads:
            thread.join(deadline.remaining())
        return self.count

    def _run(
        self,
        sock: socket.socket,
        serve: Callable[[bool], None],
        place: threading.Semaphore,
        busy: bool,  # noqa: FBT001 (a thread's positional arguments)
    ) -> None:
        try:
            serve(busy)
        except OSError:  # gone before it was served
            pass
        except Exception:
            log.exception("api.connection_failed")
        finally:
            sock.close()
            self._forget(threading.current_thread(), place)

    def _forget(self, thread: threading.Thread, place: threading.Semaphore) -> None:
        with self._lock:
            self._open.remove(thread)
        place.release()


class Listening(socketserver.TCPServer):
    """The listening socket. ``handle_request`` takes one connection, or gives up after ``accept_s``."""

    allow_reuse_address = sys.platform != "win32"  # there it would let another program take the same port
    request_queue_size = BACKLOG

    def __init__(self, address: tuple[str, int], service: Service, threads: ConnectionThreads) -> None:
        self._service = service
        self._threads = threads
        super().__init__(address, socketserver.BaseRequestHandler)  # not used: ``process_request`` is ours
        self.socket.settimeout(service.limits.accept_s)

    def server_bind(self) -> None:
        """Bind, and on Windows keep every other program off the port."""
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request: Any, client_address: Any) -> None:
        """Hand a connection to a thread, or close it when there are far too many."""

        def serve(busy: bool) -> None:  # noqa: FBT001 (called by ConnectionThreads)
            Connection(request, client_address, self, self._service, busy=busy)

        if not self._threads.start(request, serve):
            self.shutdown_request(request)
            count = self._service.throttle.count("full")
            if count:
                log.warning("api.connections_full", closed_count=count)

    def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: ARG002 (the base class's signature)
        """A connection that could not be handed over."""
        if self._service.throttle.count("handover"):
            log.exception("api.connection_failed")


class LocalApi:
    """The agent's HTTP server (ADR-0007). It serves exactly ``AGENT_API_V1``.

    ``start`` returns at once and never fails because of the network or the token: the agent
    does not depend on its API. A thread of its own reads the token, listens, and while it cannot
    do either tries again every ``retry_s``.
    """

    def __init__(
        self,
        settings: ApiSettings,
        secrets: SecretResolver,
        sources: ApiSources,
        limits: ApiLimits | None = None,
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._settings = settings
        self._secrets = secrets
        self._limits = limits or ApiLimits()
        self._clock = clock
        self._router = Router(Handlers(sources, self._limits.stream_queue).table())
        self._throttle = Throttle(clock)
        self._stopping = threading.Event()
        self._listening = threading.Event()
        self._connections = ConnectionThreads(self._limits)
        self._thread = threading.Thread(target=self._run, name="api-listen", daemon=True)
        self._address: tuple[str, int] | None = None
        self._problem = ""  # why it does not listen, so that a new reason is logged and an old one is not

    @property
    def address(self) -> tuple[str, int] | None:
        """Host and port it listens on; None while it does not."""
        return self._address

    @property
    def connections(self) -> int:
        """How many connections are open."""
        return self._connections.count

    def start(self) -> None:
        """Begin to listen, on a thread of its own. Once only."""
        self._thread.start()

    def wait_listening(self, timeout_s: float) -> bool:
        """Wait until it listens; False when it does not within ``timeout_s``."""
        return self._listening.wait(timeout_s)

    def close(self) -> bool:
        """Stop listening, end the streams and wait for the threads, ``close_s`` at most.

        True when nothing is left. A thread that is stuck in a source is left behind; it cannot
        keep the process alive. The control surface is closed before this, so that the streams
        still carry its last events.
        """
        self._stopping.set()
        deadline = Deadline.after(self._limits.close_s, self._clock)
        if self._thread.ident is not None:
            self._thread.join(deadline.remaining())
        left = self._connections.close(deadline)
        if left:
            log.warning("api.threads_left", left_count=left)
        return not left and not self._thread.is_alive()

    # --- the listening thread ---------------------------------------------------------

    def _run(self) -> None:
        while not self._stopping.is_set():
            gate = self._read_token()
            server = None if gate is None else self._bind(gate)
            if server is not None:
                self._accept(server)
            self._stopping.wait(self._limits.retry_s)

    def _read_token(self) -> TokenGate | None:
        try:
            return TokenGate(self._secrets.resolve(self._settings.token))
        except Exception as exc:  # noqa: BLE001 (a store fails in its own ways, and each is logged)
            self._not_listening("no_usable_token", exc)
            return None

    def _bind(self, gate: TokenGate) -> Listening | None:
        address = (str(self._settings.bind_host), self._settings.port)
        service = Service(self._router, gate, self._limits, self._clock, self._stopping, self._throttle)
        try:
            return Listening(address, service, self._connections)
        except OSError as exc:
            self._not_listening("cannot_bind", exc)
            return None

    def _not_listening(self, reason: str, exc: Exception) -> None:
        if reason != self._problem:
            log.warning(
                "api.not_listening",
                reason=reason,
                detail=str(exc) if isinstance(exc, (MapleError, OSError)) else type(exc).__name__,
                port=self._settings.port,
                retry_s=self._limits.retry_s,
            )
        self._problem = reason

    def _accept(self, server: Listening) -> None:
        host, port = server.socket.getsockname()
        self._problem = ""
        self._address = (host, port)
        self._listening.set()
        log.info("api.listening", host=host, port=port)
        try:
            while not self._stopping.is_set():
                server.handle_request()
        except Exception:
            log.exception("api.listening_failed")
        finally:
            self._listening.clear()
            self._address = None
            server.server_close()
