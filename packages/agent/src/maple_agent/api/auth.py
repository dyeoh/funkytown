"""The bearer token every route but the liveness probe asks for."""

from __future__ import annotations

import hmac
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import Message

from maple_core.logging import get_logger
from maple_core.timing import Clock

from .throttle import Throttle
from .tokens import ABSENT, MIN_TOKEN_LENGTH, TokenError, digest_of, short_name, usable

log = get_logger(__name__)

HEADER_PATTERN = re.compile(r"Bearer +([A-Za-z0-9._~+/-]+)")
HEADER = "Authorization"


@dataclass(frozen=True, slots=True)
class Accepted:
    """The token that is accepted now. A new one is a new object, so a reader sees both fields change at once."""

    digest: bytes = field(repr=False)
    generation: int


class TokenGate:
    """Knows a digest of the token and says whether a request carries it.

    A token that does not match makes it read the store again (``stored``), at most once in
    ``reread_s`` and on one thread at a time; meanwhile the others are refused without waiting. If
    the stored token is the one that was sent, it takes the place of the old one, at once and for all.
    """

    def __init__(
        self, token: str, stored: Callable[[], str | None], throttle: Throttle, clock: Clock, reread_s: float
    ) -> None:
        self._accepted = Accepted(digest_of(usable(token)), 1)
        self._stored = stored
        self._throttle = throttle  # for the log lines
        self._rereads = Throttle(clock, reread_s)
        self._changing = threading.Lock()
        self._reading = threading.Lock()
        self._last_read: bytes | None = None  # what the store held then

    @property
    def generation(self) -> int:
        """Grows by one with every new token."""
        return self._accepted.generation

    def admits(self, headers: Message) -> int | None:
        """The generation of the token a request carries, or None when it does not carry the right one.

        It takes exactly one ``Authorization: Bearer <token>``: that word, one space or more, and
        the token. Digests of equal length are compared in constant time, so the time taken tells
        neither the token's length nor how much of a guess was right.
        """
        sent = headers.get_all(HEADER, [])
        found = HEADER_PATTERN.fullmatch(str(sent[0])) if len(sent) == 1 else None
        if found is None or len(found[1]) < MIN_TOKEN_LENGTH:
            return None
        digest = digest_of(found[1])
        return self._generation_of(digest) or self._look_again(digest)

    def accept(self, token: str) -> None:
        """Take ``token`` from now on, and no other."""
        self._change(digest_of(usable(token)))

    def _generation_of(self, digest: bytes) -> int | None:
        accepted = self._accepted
        return accepted.generation if hmac.compare_digest(digest, accepted.digest) else None

    def _look_again(self, sent: bytes) -> int | None:
        if not self._reading.acquire(blocking=False):
            return None
        try:
            generation = self._generation_of(sent)  # another thread may have changed it just now
            if generation is not None or not self._may_read(sent):
                return generation
            self._last_read = self._read()
            if self._last_read is None or not hmac.compare_digest(sent, self._last_read):
                return None
            return self._change(sent)
        finally:
            self._reading.release()

    def _may_read(self, sent: bytes) -> bool:
        """Whether the store may be asked now.

        Somebody who sends wrong tokens without a pause could use up every turn, and keep out the
        client that has the new one. So the token that was found in the store last time needs no
        turn. It costs one more read for each change of the store, and only its holder can cause it.
        """
        if self._last_read is not None and hmac.compare_digest(sent, self._last_read):
            return True
        return self._rereads.count("stored") > 0

    def _read(self) -> bytes | None:
        try:
            token = self._stored()
            if token is None:
                raise TokenError(ABSENT, "the store has none")
        except TokenError as exc:
            count = self._throttle.count(exc.reason)
            if count:
                log.warning("api.token_not_reread", reason=exc.reason, detail=exc.detail, failed_count=count)
            return None
        return digest_of(token)

    def _change(self, digest: bytes) -> int:
        with self._changing:
            old = self._accepted
            if hmac.compare_digest(digest, old.digest):
                return old.generation
            self._accepted = Accepted(digest, old.generation + 1)
        log.info(
            "api.token_changed",
            old_token_fingerprint=short_name(old.digest),
            new_token_fingerprint=short_name(digest),
        )
        return old.generation + 1
