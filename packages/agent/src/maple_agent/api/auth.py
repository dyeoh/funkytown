"""The bearer token every route but the liveness probe asks for."""

from __future__ import annotations

import hashlib
import hmac
import re
from email.message import Message

from maple_core.errors import MapleError

MIN_TOKEN_LENGTH = 32
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+")  # without the ``=`` of RFC 6750, which would only pad the length
HEADER_PATTERN = re.compile(r"Bearer +([A-Za-z0-9._~+/-]+)")
HEADER = "Authorization"


class UnusableTokenError(MapleError):
    """The machine's token is too short, or holds something a header cannot carry."""


class TokenGate:
    """Knows a digest of the token and says whether a request carries it."""

    def __init__(self, token: str) -> None:
        if len(token) < MIN_TOKEN_LENGTH or not TOKEN_PATTERN.fullmatch(token):
            raise UnusableTokenError(
                f"the API token needs at least {MIN_TOKEN_LENGTH} characters, each a letter, a digit or one of -._~+/"
            )
        self._digest = _digest(token)

    def admits(self, headers: Message) -> bool:
        """True for exactly one ``Authorization: Bearer <token>``: that word, one space or more, and the token.

        Digests of equal length are compared in constant time, so the time taken tells
        neither the token's length nor how much of a guess was right.
        """
        sent = headers.get_all(HEADER, [])
        found = HEADER_PATTERN.fullmatch(str(sent[0])) if len(sent) == 1 else None
        return found is not None and hmac.compare_digest(_digest(found[1]), self._digest)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()
