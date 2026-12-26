"""Why a check ends early."""

from __future__ import annotations

from maple_core.errors import MapleError


class CheckAbortedError(MapleError):
    """The check cannot begin, or must end now.

    The text is served without a password: the check's own words, and nothing out of another error.
    ``details`` go into the full log only.
    """

    def __init__(self, reason: str, details: str = "") -> None:
        super().__init__(reason)
        self.details = details
