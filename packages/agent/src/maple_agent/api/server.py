"""The local API's life: listening, a thread for each connection, and the end of it all."""

from __future__ import annotations

import math
import socket
import socketserver
import sys
import threading
from typing import Any

from maple_core.errors import error_kind
from maple_core.logging import get_logger
from maple_core.secrets import SecretResolver
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline

from .auth import TokenGate
from .client import turn_away
from .connection import Connection, Service
from .errors import ApiError
from .handlers import Handlers
from .places import ConnectionThreads, Visitor
from .router import Router
from .settings import ApiLimits, ApiSettings
from .sources import ApiSources
from .throttle import Throttle
from .tokens import TokenError, ensure_token, read_token

log = get_logger(__name__)

BACKLOG = 16  # connections the system holds until the listening thread takes them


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
        """Hand a connection to a thread, or turn it away when there is no place for it."""

        def serve(visitor: Visitor) -> None:
            Connection(request, client_address, self, self._service, visitor)

        if not self._threads.start(request, str(client_address[0]), serve):
            turn_away(request, ApiError(503, ["too many connections are open"]))
            self.shutdown_request(request)
            count = self._service.throttle.count("full")
            if count:
                log.warning("api.connections_full", refused_count=count)

    def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: ARG002 (the base class's signature)
        """A connection that could not be handed over, as when the system gives no more threads."""
        count = self._service.throttle.count("handover")
        if count:
            log.exception("api.connection_failed", failed_count=count)


class LocalApi:
    """The agent's HTTP server (ADR-0007). It serves exactly ``AGENT_API_V1``.

    ``start`` returns at once and never fails because of the network or the token: the agent
    does not depend on its API. A thread of its own reads the token, or makes the machine's first
    one, and listens; while it cannot do either it tries again every ``retry_s``.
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
        self._router = Router(Handlers(sources, self._limits).table())
        self._throttle = Throttle(clock)
        self._stopping = threading.Event()
        self._listening = threading.Event()
        self._connections = ConnectionThreads(self._limits, self._throttle)
        self._thread = threading.Thread(target=self._run, name="api-listen", daemon=True)
        self._gate: TokenGate | None = None  # one for good: a stream that outlives the listening still sees a change
        self._address: tuple[str, int] | None = None
        self._problem = ("", "")  # why it does not listen, so that a new reason is logged and an old one is not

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

    def close(self, within_s: float = math.inf) -> bool:
        """Stop listening, end the streams and wait for the threads, ``close_s`` at most, or ``within_s`` if shorter.

        True when nothing is left. A thread that is stuck in a source is left behind; it cannot
        keep the process alive. The control surface is closed before this, so that the streams
        still carry its last events.
        """
        self._stopping.set()
        within_s = min(self._limits.close_s, within_s)
        deadline = Deadline.after(within_s, self._clock)
        if self._thread.ident is not None:  # half the time at most: a store that hangs must not cost the clients theirs
            self._thread.join(deadline.sub(within_s / 2).remaining())
        left = self._connections.close(deadline)
        if left:
            log.warning("api.threads_left", left_count=left)
        return not left and not self._thread.is_alive()

    # --- the listening thread ---------------------------------------------------------

    def _run(self) -> None:
        while not self._stopping.is_set():
            gate = self._open_gate()
            server = None if gate is None else self._bind(gate)
            if server is not None:
                self._accept(server)
            self._stopping.wait(self._limits.retry_s)

    def _open_gate(self) -> TokenGate | None:
        try:
            if self._gate is None:
                self._gate = self._new_gate()
            else:
                self._read_anew(self._gate)
        except TokenError as exc:  # one that is there stays as it is
            self._not_listening(exc.reason, exc.detail)
            return None
        return self._gate

    def _new_gate(self) -> TokenGate:
        secrets, ref = self._secrets, self._settings.token
        token = ensure_token(secrets, ref)
        return TokenGate(
            token, lambda: read_token(secrets, ref), self._throttle, self._clock, self._limits.token_reread_s
        )

    def _read_anew(self, gate: TokenGate) -> None:
        """Listening begins again: take the token that is stored now. None is made, for the gate has one."""
        token = read_token(self._secrets, self._settings.token)
        if token is not None:
            gate.accept(token)
            return
        count = self._throttle.count("token_missing")
        if count:
            log.warning("api.token_missing", missing_count=count)

    def _bind(self, gate: TokenGate) -> Listening | None:
        address = (str(self._settings.bind_host), self._settings.port)
        hosts = self._settings.allowed_hosts
        service = Service(self._router, gate, self._limits, self._clock, self._stopping, self._throttle, hosts)
        try:
            return Listening(address, service, self._connections)
        except OSError as exc:
            self._not_listening("cannot_bind", error_kind(exc))
            return None

    def _not_listening(self, reason: str, detail: str) -> None:
        if (reason, detail) != self._problem:
            log.warning(
                "api.not_listening",
                reason=reason,
                detail=detail,
                port=self._settings.port,
                retry_s=self._limits.retry_s,
            )
        self._problem = (reason, detail)

    def _accept(self, server: Listening) -> None:
        if self._stopping.is_set():
            server.server_close()
            return
        host, port = server.socket.getsockname()
        self._problem = ("", "")
        self._address = (host, port)
        self._listening.set()
        log.info("api.listening", host=host, port=port)
        if not self._settings.bind_host.is_loopback:
            log.warning("api.unencrypted", host=host, port=port)
        try:
            while not self._stopping.is_set():
                server.handle_request()
        except Exception:
            log.exception("api.listening_failed")
        finally:
            self._listening.clear()
            self._address = None
            server.server_close()
