"""The bearer token every route but the liveness probe asks for."""

from __future__ import annotations

import hashlib
import hmac
import re
from email.message import Message

from maple_core.errors import MapleError

MIN_TOKEN_LENGTH = 32
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+=*")  # what a header may carry (RFC 6750)
HEADER = "Authorization"
SCHEME = "bearer"


class UnusableTokenError(MapleError):
    """The machine's token is too short, or holds something a header cannot carry."""


class TokenGate:
    """Knows a digest of the token and says whether a request carries it."""

    def __init__(self, token: str) -> None:
        if len(token) < MIN_TOKEN_LENGTH or not TOKEN_PATTERN.fullmatch(token):
            raise UnusableTokenError(
                f"the API token needs at least {MIN_TOKEN_LENGTH} characters, letters, digits and -._~+/ only"
            )
        self._digest = _digest(token)

    def admits(self, headers: Message) -> bool:
        """True for exactly one ``Authorization: Bearer <token>``.

        Digests of equal length are compared in constant time, so the time taken tells
        neither the token's length nor how much of a guess was right.
        """
        sent = headers.get_all(HEADER, [])
        scheme, _, token = str(sent[0]).partition(" ") if len(sent) == 1 else ("", "", "")
        same = hmac.compare_digest(_digest(token.strip()), self._digest)
        return same and scheme.lower() == SCHEME


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8", "replace")).digest()
