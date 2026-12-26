"""One bounded HTTP request to a page on this machine."""

from __future__ import annotations

import http.client
from collections.abc import Mapping
from dataclasses import dataclass, field

from maple_core.errors import MapleError

MAX_BYTES = 64 * 1024 * 1024  # 5000 log lines are about 1 MB
OK = 200


class PageError(MapleError):
    """The page did not answer in time, or not with what was asked for."""


@dataclass(frozen=True, slots=True)
class Address:
    """Where a page is served."""

    host: str
    port: int

    def __str__(self) -> str:
        return f"{self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class Request:
    """What to ask. With a ``body`` it is a POST, else a GET."""

    path: str
    timeout_s: float
    headers: Mapping[str, str] = field(default_factory=dict[str, str])
    body: bytes | None = None


def fetch(address: Address, request: Request) -> bytes:
    """The body of a 200. Anything else is a ``PageError``."""
    connection = http.client.HTTPConnection(address.host, address.port, timeout=request.timeout_s)
    try:
        method = "GET" if request.body is None else "POST"
        connection.request(method, request.path, request.body, dict(request.headers))
        response = connection.getresponse()
        data = response.read(MAX_BYTES)
        if response.status != OK:
            raise PageError(f"{address}{request.path} answered {response.status}")
        return data
    except (OSError, http.client.HTTPException) as exc:
        raise PageError(f"{address}{request.path}: {type(exc).__name__}") from None
    finally:
        connection.close()
