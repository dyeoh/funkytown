"""The head of a request, taken strictly: whatever two readers could understand differently is refused.

``http.server`` does the parsing. What is here decides which lines it gets to see, and checks the
headers that say who the request is for and how long it is.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from email.message import Message
from ipaddress import ip_address
from typing import BinaryIO

from .errors import ApiError
from .settings import LOOPBACK

REQUEST_LINE = re.compile(rb"[A-Za-z]+ [\x21-\x7e]+ HTTP/1\.[01]\r?\n")
HEADER_LINE = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+:[^\r\n\0]*\r?\n")  # so no folded line and no bare CR
JSON_TYPE = re.compile(r'application/json(?:[ \t]*;[ \t]*charset="?utf-8"?)?', re.IGNORECASE)
DIGITS = re.compile(r"[0-9]+")
MAX_HEADERS = 64  # below the 100 at which ``http.client`` gives up on its own
MAX_LENGTH_DIGITS = 18
NEWEST = "HTTP/1.1"
FROM_A_BROWSER = ("Origin", "Sec-Fetch-Site")  # the second also comes with requests that have no ``Origin``


class HeadLines:
    """The lines of a request's head, up to a total length and a number of headers."""

    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self._stream = stream
        self._left = limit
        self._count = 0

    def readline(self, _size: int = -1) -> bytes:
        """The next line; a 431 past a limit, and a 400 for a line that is no request line or header."""
        line = self._stream.readline(self._left + 1)
        first, self._count = self._count == 0, self._count + 1
        self._left -= len(line)
        if not line:
            raise ConnectionResetError("closed before the end of the head")
        if self._left < 0:
            raise ApiError(431)
        if not first and line in (b"\r\n", b"\n"):
            return line
        if self._count > MAX_HEADERS + 1:
            raise ApiError(431)
        if not (REQUEST_LINE if first else HEADER_LINE).fullmatch(line):
            raise ApiError(400)
        return line


def check_address(headers: Message, version: str, address: tuple[str, int], allowed: Collection[str] = ()) -> None:
    """Refuse a request that a web page sent, or that was meant for another machine than this one.

    ``Host`` is ``address``, or one of the ``allowed`` names (in lower case) with or without the port.

    A page can make its reader's browser send requests to this machine, also under a name of
    its own that points here. The token stops both; this stops them before the token is looked at.
    """
    hosts = headers.get_all("Host", [])
    if len(hosts) > 1 or (not hosts and version == NEWEST):
        raise ApiError(400, ["one Host header is needed"])
    if any(name in headers for name in FROM_A_BROWSER):
        raise ApiError(403)
    host, port = address
    names = {host, LOOPBACK, "localhost"} if ip_address(host).is_loopback else {host}
    accepted = {f"{name}:{port}" for name in (*names, *allowed)}.union(allowed)
    if hosts and str(hosts[0]).strip(" \t").lower() not in accepted:
        raise ApiError(421)


def body_length(headers: Message) -> int:
    """How long the body says it is; a 400 when that is not said in the one way we read."""
    if "Transfer-Encoding" in headers:
        raise ApiError(400, ["send the body with a Content-Length"])
    lengths = headers.get_all("Content-Length", ["0"])
    text = str(lengths[0]).strip(" \t")
    if len(lengths) != 1 or not DIGITS.fullmatch(text):
        raise ApiError(400, ["one Content-Length is needed, a number"])
    return int(text.lstrip("0")[: MAX_LENGTH_DIGITS + 1] or "0")  # cut, it is still far over any limit


def check_body(headers: Message, version: str, length: int, *, wanted: bool, limit: int) -> bool:
    """Check what the head says about the body; True when the client waits to be asked for it."""
    expects = headers.get_all("Expect", [])
    asks = len(expects) == 1 and str(expects[0]).strip(" \t").lower() == "100-continue"
    if expects and not (asks and wanted and length and version == NEWEST):
        raise ApiError(417)
    if not wanted:
        if length:
            raise ApiError(400, ["this route takes no body"])
        return False
    types = headers.get_all("Content-Type", [])
    if len(types) != 1 or not JSON_TYPE.fullmatch(str(types[0]).strip(" \t")):
        raise ApiError(415)
    if length > limit:
        raise ApiError(413)
    return asks
