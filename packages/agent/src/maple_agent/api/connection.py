"""One connection: one request, one answer, and the thread is free again."""

from __future__ import annotations

import io
import socket
from contextlib import suppress
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from threading import Event
from typing import Any, BinaryIO, cast

from maple_core.logging import get_logger
from maple_core.timing import Clock, Deadline

from ..control import EventListener
from .auth import TokenGate
from .client import Client, Incoming
from .errors import ApiError
from .files import OpenFile
from .handlers import Call, Reply
from .head import HeadLines, body_length, check_address, check_body
from .places import Visitor
from .router import Match, Router, read_body, read_query
from .settings import ApiLimits
from .stream import EventStream
from .throttle import Throttle

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Service:
    """What every connection shares."""

    router: Router
    gate: TokenGate = field(repr=False)
    limits: ApiLimits
    clock: Clock
    stopping: Event
    throttle: Throttle
    allowed_hosts: tuple[str, ...] = ()


class Connection(BaseHTTPRequestHandler):
    """Reads one request with ``http.server``'s parser, and answers it.

    The standard class runs everything from its constructor.
    """

    protocol_version = "HTTP/1.1"
    command: str = ""
    generation = 0  # of the token this request was admitted with

    def __init__(self, sock: socket.socket, peer: Any, server: Any, service: Service, visitor: Visitor) -> None:
        self._service = service
        self._visitor = visitor
        super().__init__(sock, peer, server)

    def setup(self) -> None:
        """Put the bounds between the socket and the parser."""
        limits, clock = self._service.limits, self._service.clock
        self._client = Client(self.request, limits, clock, self._service.stopping, self._visitor.let_go)
        incoming = Incoming(self._client, Deadline.after(limits.request_s, clock))
        self._stream = cast("BinaryIO", io.BufferedReader(incoming))

    def finish(self) -> None:
        """Nothing is left to flush. Whoever accepted the socket closes it."""

    def handle(self) -> None:
        """Answer one request. A client that is too slow or has gone gets no answer: there is nobody to read it."""
        with suppress(OSError):
            try:
                match, reply = self._reply()
            except ApiError as exc:
                self._client.refuse(exc, with_body=self.command != "HEAD")
            else:
                self._send(match, reply)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:  # noqa: ARG002 (the base class's signature; all of them quote the client)
        """How the parser refuses what ``HeadLines`` let through."""
        raise ApiError(400)

    def handle_expect_100(self) -> bool:
        """Say nothing yet: the body is asked for once the head has been accepted."""
        return True

    def _reply(self) -> tuple[Match, Reply]:
        length = self._read_head()
        service = self._service
        path, _, query = self.path.partition("?")
        if not service.router.is_open(self.command, path):
            generation = service.gate.admits(self.headers)
            if generation is None:
                self._note_refusal()
                raise ApiError(401)  # before a word about whether the path exists
            self.generation = generation
            self._visitor.admit()
        match = service.router.find(self.command, path)
        wanted, limit = match.route.request is not None, service.limits.body_bytes
        asks = check_body(self.headers, self.request_version, length, wanted=wanted, limit=limit)
        checked = read_query(match, query)
        body = read_body(match, self._read_body(length, asks=asks)) if wanted else None
        return match, self._call(match, Call(match.segments, checked, body))

    def _read_head(self) -> int:
        """Read and check the head; returns the length of the body it announces."""
        self.rfile = cast("Any", HeadLines(self._stream, self._service.limits.head_bytes))
        self.raw_requestline = self.rfile.readline()
        self.parse_request()
        host, port = self.request.getsockname()
        check_address(self.headers, self.request_version, (host, port), self._service.allowed_hosts)
        return body_length(self.headers)

    def _read_body(self, length: int, *, asks: bool) -> bytes:
        if asks:
            self._client.ask_for_the_body()
        body = self._stream.read(length)
        if len(body) < length:
            raise ConnectionResetError("closed in the middle of the body")
        return body

    def _call(self, match: Match, call: Call) -> Reply:
        try:
            return match.handler(call)
        except ApiError:
            raise
        except Exception as exc:
            self._note_failure(match.route.path)
            raise ApiError(500) from exc

    def _send(self, match: Match, reply: Reply) -> None:
        media_type = match.route.media_type
        if isinstance(reply, bytes):
            self._client.answer(media_type, reply)
        elif isinstance(reply, OpenFile):
            with reply.file as file:
                self._client.send_file(media_type, file, reply.size)
        else:
            with reply:
                self._send_events(match, reply)

    def _send_events(self, match: Match, listener: EventListener) -> None:
        if not self._still_admitted():  # the token was replaced since this request was read
            self._note_refusal()
            self._client.refuse(ApiError(401))
            return
        self._client.begin_stream(match.route.media_type)
        self._stream_events(listener, match.route.path)

    def _still_admitted(self) -> bool:
        return self._service.gate.still_admits(self.generation)

    def _stream_events(self, listener: EventListener, path: str) -> None:
        service = self._service
        stream = EventStream(self._client, service.stopping, service.limits, service.clock)
        try:
            stream.run(listener, self._still_admitted)
        except OSError:
            raise
        except Exception:  # noqa: BLE001 (logged; the head is out, so all that is left is to close)
            self._note_failure(path)

    def _note_refusal(self) -> None:
        count = self._service.throttle.count("unauthorized")
        if count:
            log.warning("api.unauthorized", client_host=self.client_address[0], refused_count=count)

    def _note_failure(self, path: str) -> None:
        count = self._service.throttle.count(path)
        if count:
            log.exception("api.request_failed", route=path, failed_count=count)
