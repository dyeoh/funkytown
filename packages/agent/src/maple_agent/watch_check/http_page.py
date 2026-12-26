"""One bounded HTTP request to a page on this machine."""

from __future__ import annotations

import http.client
import socket
import threading
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field

from maple_core.errors import MapleError

MAX_BYTES = 64 * 1024 * 1024  # 5000 log lines are about 1 MB
OK = 200


class PageError(MapleError):
    """The page did not answer in time, or not with what was asked for. Its text quotes nothing of an answer."""


@dataclass(frozen=True, slots=True)
class Address:
    """Where a page is served."""

    host: str
    port: int

    def __str__(self) -> str:
        return f"{self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class Request:
    """What to ask, and how long all of it may take. With a ``body`` it is a POST, else a GET."""

    path: str
    timeout_s: float
    headers: Mapping[str, str] = field(default_factory=dict[str, str])
    body: bytes | None = None


def fetch(address: Address, request: Request) -> bytes:
    """The body of a 200, whole. Anything else is a ``PageError``.

    ``timeout_s`` is for the whole request, however slowly it trickles in: a timer then cuts the connection.
    """
    where = f"{address}{request.path}"
    connection = http.client.HTTPConnection(address.host, address.port, timeout=request.timeout_s)
    late = threading.Event()

    def cut() -> None:
        late.set()
        with suppress(OSError, AttributeError):  # it may have ended just now
            connection.sock.shutdown(socket.SHUT_RDWR)

    timer = threading.Timer(request.timeout_s, cut)
    timer.daemon = True
    timer.start()
    try:
        connection.connect()
        connection.request("GET" if request.body is None else "POST", request.path, request.body, dict(request.headers))
        response = connection.getresponse()
        if response.status != OK:
            raise PageError(f"{where} answered {response.status}")
        if response.length is None or response.length > MAX_BYTES:
            raise PageError(f"{where} answered without a length, or with too much")
        data = response.read()  # raises when fewer bytes come than were announced
    except (OSError, ValueError, http.client.HTTPException) as exc:
        kind = "took too long" if late.is_set() else type(exc).__name__
        raise PageError(f"{where}: {kind}") from None
    else:
        return data
    finally:
        timer.cancel()
        connection.close()
