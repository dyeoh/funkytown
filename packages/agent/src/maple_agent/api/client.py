"""The two directions of one connection's socket, each with its own bound.

Closing a socket under a thread that waits on it does not wake that thread on every system.
So each wait here is cut into slices, and ends when the API stops or the connection's place is wanted.
"""

from __future__ import annotations

import io
import socket
from contextlib import suppress
from http import HTTPStatus
from threading import Event
from typing import Any, BinaryIO

from maple_contracts.api.v1.routes import JSON
from maple_core.timing import Clock, Deadline

from .errors import ApiError
from .settings import ApiLimits

BLOCK = 64 * 1024
SHORTEST_WAIT_S = 0.001  # 0 would mean "do not wait", which is another error
HEADERS = "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n"


class Incoming(io.RawIOBase):
    """What a client sends, all of it under one deadline, so that trickling bytes buys no time."""

    def __init__(self, client: Client, deadline: Deadline) -> None:
        super().__init__()
        self._client = client
        self._deadline = deadline

    def readable(self) -> bool:
        """Yes."""
        return True

    def readinto(self, buffer: Any) -> int:
        """The next bytes; ``TimeoutError`` when the deadline has passed."""
        return self._client.receive_into(buffer, self._deadline)


class Client:
    """Whoever is at the other end, to be answered. Each method raises ``OSError`` when nobody takes the answer."""

    def __init__(self, sock: socket.socket, limits: ApiLimits, clock: Clock, stopping: Event, let_go: Event) -> None:
        self._sock = sock
        self._limits = limits
        self._clock = clock
        self._stopping = stopping
        self._let_go = let_go

    def receive_into(self, buffer: Any, deadline: Deadline) -> int:
        """The next bytes, 0 at the end; ``TimeoutError`` past the deadline or when it is time to leave."""
        while not self._must_leave() and not deadline.expired:
            self._sock.settimeout(max(min(deadline.remaining(), self._limits.read_look_s), SHORTEST_WAIT_S))
            with suppress(TimeoutError):
                return self._sock.recv_into(buffer)
        raise TimeoutError("nothing more came in time")

    def send(self, data: bytes) -> None:
        """Send ``data``; ``TimeoutError`` when the client does not take all of it in time.

        While the API stops, a client that still takes it gets the rest, and one that has stalled does not.
        """
        deadline = Deadline.after(self._limits.send_s, self._clock)
        left = memoryview(data)
        while left:
            self._sock.settimeout(max(min(deadline.remaining(), self._limits.look_s), SHORTEST_WAIT_S))
            try:
                sent = self._sock.send(left)
            except TimeoutError:
                sent = 0
                if self._must_leave():
                    raise
            else:
                if not sent:
                    raise BrokenPipeError("the socket takes nothing more")
            left = left[sent:]
            if left and deadline.expired:
                raise TimeoutError("the client did not take its answer in time")

    def ask_for_the_body(self) -> None:
        """The answer to ``Expect: 100-continue``."""
        self.send(b"HTTP/1.1 100 Continue\r\n\r\n")

    def answer(self, media_type: str, body: bytes) -> None:
        """A 200 with ``body``."""
        self.send(_head(HTTPStatus.OK, media_type, f"Content-Length: {len(body)}\r\n") + body)

    def begin_stream(self, media_type: str) -> None:
        """A 200 whose body ends when the connection does, and which nothing on the way may hold back."""
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        self.send(_head(HTTPStatus.OK, media_type, "X-Accel-Buffering: no\r\n"))

    def send_file(self, media_type: str, file: BinaryIO, size: int) -> None:
        """A 200 with the first ``size`` bytes of ``file``, a block at a time, for ``transfer_s`` at most."""
        self.send(_head(HTTPStatus.OK, media_type, f"Content-Length: {size}\r\n"))
        deadline = Deadline.after(self._limits.transfer_s, self._clock)
        left = size
        while left > 0 and not self._stopping.is_set() and not deadline.expired:
            block = file.read(min(BLOCK, left))
            if not block:
                return  # it was cut short meanwhile: the client sees that bytes are missing
            self.send(block)
            left -= len(block)

    def refuse(self, error: ApiError, *, with_body: bool = True) -> None:
        """An answer that is not a 200, and time for it to arrive."""
        self.send(_refusal(error, with_body=with_body))
        self._linger()

    def gone(self) -> bool:
        """Look, without waiting, whether the client has closed its sending side. What it still sends means nothing."""
        self._sock.settimeout(0)
        try:
            return not self._sock.recv(BLOCK)
        except BlockingIOError:
            return False

    def _must_leave(self) -> bool:
        return self._stopping.is_set() or self._let_go.is_set()

    def _linger(self) -> None:
        """Closing while the client still sends would reset the connection, and the answer with it."""
        self._sock.shutdown(socket.SHUT_WR)
        deadline = Deadline.after(self._limits.linger_s, self._clock)
        unread = bytearray(BLOCK)
        left = self._limits.linger_bytes
        while left > 0 and (count := self.receive_into(unread, deadline)):
            left -= count


def turn_away(sock: socket.socket, error: ApiError) -> None:
    """Refuse a connection without a thread and without waiting for anything.

    The listening thread does this, so it is one try: a client that sends while it is refused may
    see its connection reset in place of the answer.
    """
    with suppress(OSError):
        sock.settimeout(0)
        sock.send(_refusal(error))
        sock.shutdown(socket.SHUT_WR)
        sock.recv(BLOCK)  # what has come already would turn the close into a reset


def _refusal(error: ApiError, *, with_body: bool = True) -> bytes:
    body = error.body()
    extra = f"Content-Length: {len(body)}\r\n"
    if error.status == HTTPStatus.UNAUTHORIZED:
        extra += "WWW-Authenticate: Bearer\r\n"
    if error.allow is not None:
        extra += f"Allow: {error.allow}\r\n"
    return _head(error.status, JSON, extra) + (body if with_body else b"")


def _head(status: int, media_type: str, extra: str = "") -> bytes:
    content = f"Content-Type: {media_type}\r\n"
    return f"HTTP/1.1 {status} {HTTPStatus(status).phrase}\r\n{content}{HEADERS}{extra}\r\n".encode("ascii")
