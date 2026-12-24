"""The API's token in the machine's secret store: how it is made, replaced and named (ADR-0006, ADR-0007).

The agent makes the first one itself, and only where there is none. After that a person replaces it,
on the machine, through the UI or ``python -m maple_agent.api.token_cli``. Both call ``new_token``.
"""

from __future__ import annotations

import hashlib
import re
from secrets import token_urlsafe

from maple_core.errors import MapleError, SecretNotStoredError, error_kind
from maple_core.logging import get_logger
from maple_core.secrets import SecretResolver

log = get_logger(__name__)

TOKEN_BYTES = 32  # 256 bits, which are 43 characters
MIN_TOKEN_LENGTH = 32
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+")  # without the ``=`` of RFC 6750, which would only pad the length
FINGERPRINT_LENGTH = 8


ABSENT = "token_absent"
UNREADABLE = "token_unreadable"
UNUSABLE = "token_unusable"
NOT_STORED = "token_not_stored"


class TokenError(MapleError):
    """There is no token to work with. ``reason`` is one of the four above.

    ``detail`` is the kind of error and never a store's text, which may hold a part of the token.
    For the same reason the store's error is not chained to it.
    """

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def usable(token: str) -> str:
    """``token`` itself, or a ``TokenError`` when it is too short or holds something a header cannot carry."""
    if len(token) < MIN_TOKEN_LENGTH or not TOKEN_PATTERN.fullmatch(token):
        raise TokenError(UNUSABLE, f"not {MIN_TOKEN_LENGTH} characters or more out of A-Z a-z 0-9 -._~+/")
    return token


def digest_of(token: str) -> bytes:
    """What the agent keeps of a usable token."""
    return hashlib.sha256(token.encode("ascii")).digest()


def short_name(digest: bytes) -> str:
    """The fingerprint of the token with this digest."""
    return digest.hex()[:FINGERPRINT_LENGTH]


def fingerprint(token: str) -> str:
    """The first characters of a usable token's SHA-256: all of it that is ever logged, and what a UI shows."""
    return short_name(digest_of(token))


def read_token(secrets: SecretResolver, ref: str) -> str | None:
    """The stored token, or None when the store has none. A ``TokenError`` when it cannot be read or used."""
    try:
        token = secrets.find(ref)
    except Exception as exc:  # noqa: BLE001 (each store fails in its own way; its text is not passed on)
        raise TokenError(UNREADABLE, error_kind(exc)) from None
    return None if token is None else usable(token)


def ensure_token(secrets: SecretResolver, ref: str) -> str:
    """The stored token, made first when the store has none. For an agent's start, and nothing after it.

    A token that is there is never replaced here: one that cannot be read or used raises. A new one
    in its place would lock out every client without a word. Of two agents that start together one
    writes (``store_new``), and both use what the store then holds.
    """
    token = read_token(secrets, ref)
    if token is not None:
        return token
    try:
        token, made = secrets.store_new(ref, token_urlsafe(TOKEN_BYTES))
    except SecretNotStoredError as exc:
        raise TokenError(NOT_STORED, exc.kind) from None
    except Exception as exc:  # noqa: BLE001 (as above: one has appeared meanwhile, and cannot be read)
        raise TokenError(UNREADABLE, error_kind(exc)) from None
    usable(token)
    if made:
        log.info("api.token_created", token_fingerprint=fingerprint(token))
    return token


def new_token(secrets: SecretResolver, ref: str) -> str:
    """Replace the token, whatever is stored, and return the new one. Only for somebody who asked for it.

    A ``TokenError`` when the store does not take it, as the environment never does.
    """
    token = token_urlsafe(TOKEN_BYTES)
    try:
        secrets.store(ref, token)
    except SecretNotStoredError as exc:
        raise TokenError(NOT_STORED, exc.kind) from None
    except Exception as exc:  # noqa: BLE001 (as above)
        raise TokenError(NOT_STORED, error_kind(exc)) from None
    if read_token(secrets, ref) != token:
        raise TokenError(NOT_STORED, "the store holds something else")
    return token
