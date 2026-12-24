"""The API's token in the machine's secret store: how it is made, replaced and named (ADR-0006, ADR-0007).

The agent makes the first one itself, and only where there is none. After that a person replaces it,
on the machine, through the UI or ``python -m maple_agent.api.token_cli``. Both call ``new_token``.
"""

from __future__ import annotations

import hashlib
import re
from secrets import token_urlsafe

from maple_core.errors import MapleError
from maple_core.logging import get_logger
from maple_core.secrets import SecretResolver

log = get_logger(__name__)

TOKEN_BYTES = 32  # 256 bits, which are 43 characters
MIN_TOKEN_LENGTH = 32
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+")  # without the ``=`` of RFC 6750, which would only pad the length
FINGERPRINT_LENGTH = 8


class UnusableTokenError(MapleError):
    """The machine's token is too short, or holds something a header cannot carry."""


class TokenNotStoredError(MapleError):
    """A token was made, but the store did not take it. The cause is the store's own error."""


def usable(token: str) -> str:
    """``token`` itself, or ``UnusableTokenError``, which does not repeat it."""
    if len(token) < MIN_TOKEN_LENGTH or not TOKEN_PATTERN.fullmatch(token):
        raise UnusableTokenError(
            f"the API token needs at least {MIN_TOKEN_LENGTH} characters, each a letter, a digit or one of -._~+/"
        )
    return token


def digest_of(token: str) -> bytes:
    """What the agent keeps of a token."""
    return hashlib.sha256(token.encode()).digest()


def short_name(digest: bytes) -> str:
    """The fingerprint of the token with this digest."""
    return digest.hex()[:FINGERPRINT_LENGTH]


def fingerprint(token: str) -> str:
    """The first characters of the token's SHA-256: the only form of it that is logged, and what a UI shows."""
    return short_name(digest_of(token))


def ensure_token(secrets: SecretResolver, ref: str) -> str:
    """The stored token, made first when the store has none.

    A token that is there is never replaced here: one that cannot be read raises the store's own
    error, and one that is too weak an ``UnusableTokenError``. A new one in its place would lock out
    every client without a word. Of two agents that start together one writes (``store_new``), and
    both use what they then read.
    """
    stored = secrets.find(ref)
    return usable(_first_token(secrets, ref) if stored is None else stored)


def new_token(secrets: SecretResolver, ref: str) -> str:
    """Replace the token, whatever is stored, and return the new one. Only for somebody who asked for it.

    A running agent takes it at the first request that carries it, and the old one is refused from then on.
    """
    token = token_urlsafe(TOKEN_BYTES)
    secrets.store(ref, token)
    if secrets.resolve(ref) != token:
        raise TokenNotStoredError("the store holds another token than the one just written")
    return token


def _first_token(secrets: SecretResolver, ref: str) -> str:
    try:
        made = secrets.store_new(ref, token_urlsafe(TOKEN_BYTES))
        stored = secrets.resolve(ref)
    except Exception as exc:
        raise TokenNotStoredError("the first token could not be stored") from exc
    if made:
        log.info("api.token_created", token_fingerprint=fingerprint(stored))
    return stored
