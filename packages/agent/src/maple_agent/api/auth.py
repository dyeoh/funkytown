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

    While there is traffic it looks into the store again (``stored``): at most once in ``reread_s``,
    on one thread, and the others go on without waiting. A holder of the current token makes it take
    whatever other usable token is stored; anybody else only the very token they have sent. From then
    on the old one is refused. A look that finds nothing usable changes nothing.
    """

    def __init__(
        self, token: str, stored: Callable[[], str | None], throttle: Throttle, clock: Clock, reread_s: float
    ) -> None:
        self._accepted = Accepted(digest_of(usable(token)), 1)
        self._stored = stored
        self._throttle = throttle  # for the log lines
        self._clock = clock
        self._reread_s = reread_s
        self._reading = threading.Lock()  # only ever tried, never waited for
        self._changing = threading.Lock()  # for every change of ``_accepted`` and of what follows
        self._looks = 1  # into the store, by anybody; the token given here was just read
        self._looked_at = clock.now()
        self._last_read: bytes | None = self._accepted.digest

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
        self._look_when_due(digest)
        accepted = self._accepted
        return accepted.generation if hmac.compare_digest(digest, accepted.digest) else None

    def still_admits(self, generation: int) -> bool:
        """Whether whoever was admitted under ``generation`` still is. A stream asks each time it wakes."""
        accepted = self._accepted
        if accepted.generation != generation:
            return False
        self._look_when_due(accepted.digest)
        return self._accepted.generation == generation

    def accept(self, token: str) -> None:
        """Take ``token``, which was just read from the store, from now on, and no other."""
        digest = digest_of(usable(token))
        with self._changing:
            self._note_look(digest)
            self._take(digest)

    def _look_when_due(self, sent: bytes) -> None:
        if not self._due(sent) or not self._reading.acquire(blocking=False):
            return
        try:
            if self._due(sent):  # and no other thread has looked since
                looks = self._looks
                self._settle(self._read(), sent, looks)
        finally:
            self._reading.release()

    def _due(self, sent: bytes) -> bool:
        """Whether somebody who sends this may make us look now.

        Wrong tokens without a pause could use up every turn, and so keep the new one out or the old
        one in. So when the last look found another token than the accepted one, the holder of either
        needs no turn. That is one look more for each change of the store, and only they can cause it.
        """
        if self._clock.now() - self._looked_at >= self._reread_s:
            return True
        found, accepted = self._last_read, self._accepted.digest
        if found is None or hmac.compare_digest(found, accepted):
            return False
        return hmac.compare_digest(sent, found) or hmac.compare_digest(sent, accepted)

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

    def _settle(self, found: bytes | None, sent: bytes, looks: int) -> None:
        """Act on what a look found, unless ``accept`` was given something newer while it was read."""
        with self._changing:
            if self._looks != looks:
                return
            self._note_look(found)
            by_holder = hmac.compare_digest(sent, self._accepted.digest)
            if found is not None and (by_holder or hmac.compare_digest(sent, found)):
                self._take(found)

    def _note_look(self, found: bytes | None) -> None:
        self._looks += 1
        self._looked_at = self._clock.now()
        self._last_read = found

    def _take(self, digest: bytes) -> None:
        """With ``_changing`` held, so that the log has the changes in their order. No request waits for that lock."""
        old = self._accepted
        if hmac.compare_digest(digest, old.digest):
            return
        self._accepted = Accepted(digest, old.generation + 1)
        log.info(
            "api.token_changed",
            old_token_fingerprint=short_name(old.digest),
            new_token_fingerprint=short_name(digest),
        )
