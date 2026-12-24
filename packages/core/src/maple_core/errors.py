"""Shared exception hierarchy.

Catch ``MapleError`` at component boundaries; never catch bare ``Exception``
inside the hot loop without re-raising or reporting (README.md, coding standards).
"""

from __future__ import annotations


class MapleError(Exception):
    """Base class for every maple-specific error."""


class AbortedError(MapleError):
    """A wait or step was cancelled through an ``AbortToken``."""

    def __init__(self, reason: str = "aborted") -> None:
        super().__init__(reason)
        self.reason = reason


class WaitTimeoutError(MapleError):
    """A ``Deadline`` expired before the awaited condition became true."""


class IllegalTransitionError(MapleError):
    """The FSM has no transition for (state, trigger) or its guard refused."""


class SettingsError(MapleError):
    """Settings failed to load or validate."""


class SecretUnavailableError(MapleError):
    """A ``SecretRef`` could not be resolved by any configured store."""


class SecretNotStoredError(SecretUnavailableError):
    """A secret was not written. ``kind`` says why, and holds no text of a store."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"the secret was not stored: {kind}")
        self.kind = kind


def error_kind(exc: BaseException) -> str:
    """The error's type, with its number when it has one: what can be said of an error whose text may be private."""
    for name in ("errno", "winerror"):  # the second is all that pywin32's errors have
        number = getattr(exc, name, None)
        if isinstance(number, int):
            return f"{type(exc).__name__} {number}"
    return type(exc).__name__
