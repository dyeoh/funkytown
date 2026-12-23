"""One connection: one request, one answer, and the thread is free again."""

from __future__ import annotations

import http.client
import io
import socket
from contextlib import suppress
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from threading import Event
from typing import Any, BinaryIO, cast

from maple_core.logging import get_logger
from maple_core.timing import Clock, Deadline

from ..control import EventListener
from .auth import TokenGate
from .client import Client, HeadLines, Incoming
from .errors import ApiError
from .files import OpenFile
from .handlers import Call, Reply
from .router import Match, Router, read_body, read_query
from .settings import ApiLimits
from .stream import EventStream
from .throttle import Throttle

log = get_logger(__name__)

REQUEST_LINE_WORDS = 3


@dataclass(frozen=True, slots=True)
class Service:
    """What every connection shares."""

    router: Router
    gate: TokenGate = field(repr=False)
    limits: ApiLimits
    clock: Clock
    stopping: Event
    throttle: Throttle


class Connection(BaseHTTPRequestHandler):
    """Reads one request with ``http.server``'s parser, and answers it.

    The standard class runs everything from its constructor. ``busy`` is for a client over the
    limit: it gets a 503 and nothing it sends is looked at.
    """

    protocol_version = "HTTP/1.1"
    command: str = ""

    def __init__(self, sock: socket.socket, peer: Any, server: Any, service: Service, *, busy: bool) -> None:
        self._service = service
        self._busy = busy
        super().__init__(sock, peer, server)

    def setup(self) -> None:
        """Put the bounds between the socket and the parser."""
        limits, clock = self._service.limits, self._service.clock
        self._client = Client(self.request, limits, clock, self._service.stopping)
        self._stream = cast(
            "BinaryIO", io.BufferedReader(Incoming(self._client, Deadline.after(limits.request_s, clock)))
        )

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

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:  # noqa: ARG002 (the base class's signature; both quote the client)
        """How the parser refuses a head: too large, or not one we can read."""
        raise ApiError(431 if code == HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE else 400)

    def handle_expect_100(self) -> bool:
        """Say nothing yet: the body is asked for once the head has been accepted."""
        return True

    def _reply(self) -> tuple[Match, Reply]:
        if self._busy:
            raise ApiError(503, ["too many connections are open"])
        self._read_head()
        service = self._service
        path, _, query = self.path.partition("?")
        if not service.router.is_open(self.command, path) and not service.gate.admits(self.headers):
            self._note_refusal()
            raise ApiError(401)  # before a word about whether the path exists
        match = service.router.find(self.command, path)
        checked = read_query(match.route, query)
        body = None if match.route.request is None else read_body(match.route, self._read_body())
        return match, self._call(match, Call(match.segments, checked, body))

    def _read_head(self) -> None:
        self.rfile = cast("Any", HeadLines(self._stream, self._service.limits.head_bytes))
        try:
            self.raw_requestline = self.rfile.readline()
        except http.client.LineTooLong as exc:
            raise ApiError(431) from exc
        if not self.raw_requestline:
            raise ConnectionResetError("closed without a request")
        if len(self.raw_requestline.split()) != REQUEST_LINE_WORDS:  # two words would be HTTP/0.9
            raise ApiError(400)
        self.parse_request()

    def _read_body(self) -> bytes:
        if "Transfer-Encoding" in self.headers:
            raise ApiError(422, ["send the body with a Content-Length"])
        lengths = self.headers.get_all("Content-Length", ["0"])
        text = str(lengths[0]).strip()
        if len(lengths) != 1 or not (text.isascii() and text.isdigit()):
            raise ApiError(400)
        limit = self._service.limits.body_bytes
        if len(text) > len(str(limit)) or int(text) > limit:
            raise ApiError(413)
        if "Expect" in self.headers:
            self._client.ask_for_the_body()
        body = self._stream.read(int(text))
        if len(body) < int(text):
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
                self._client.begin_stream(media_type)
                self._stream_events(reply, match.route.path)

    def _stream_events(self, listener: EventListener, path: str) -> None:
        service = self._service
        stream = EventStream(self._client, service.stopping, service.limits, service.clock)
        try:
            stream.run(listener)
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
