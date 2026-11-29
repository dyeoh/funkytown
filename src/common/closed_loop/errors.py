# Vendored from packages/core/src/maple_core/errors.py (monorepo port/movement@5859f0f).
# Do not edit here: change it in the monorepo and re-copy.
"""Shared exception hierarchy.

Catch ``MapleError`` at component boundaries; never catch bare ``Exception``
inside the hot loop without re-raising or reporting (CONTRIBUTING.md).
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
