"""Primitive types shared across contract families.

All on-screen geometry is in **client-area pixels** of the game window
(origin = top-left of the client rect, excluding title bar and borders).
Only the input backend converts to screen coordinates, at dispatch time, so
DPI scaling and window chrome can never shift a click (ADR-0004).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

IDENTIFIER_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9_-]*$"
IDENTIFIER_MAX_LENGTH = 64

NonNegInt = Annotated[int, Field(ge=0)]
Identifier = Annotated[
    str, StringConstraints(pattern=IDENTIFIER_PATTERN, min_length=1, max_length=IDENTIFIER_MAX_LENGTH)
]
"""A plain name: no dot, slash, space or quote, so it can hold neither a path nor a command line."""


class Contract(BaseModel):
    """Base for every wire model: immutable and strict about unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ClientPoint(Contract):
    """A point in client-area pixels."""

    x: int
    y: int


class ClientBox(Contract):
    """An axis-aligned box in client-area pixels; ``x2``/``y2`` are exclusive."""

    x1: NonNegInt
    y1: NonNegInt
    x2: NonNegInt
    y2: NonNegInt

    @model_validator(mode="after")
    def _ordered(self) -> ClientBox:
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("box must have positive width and height")
        return self

    @property
    def width(self) -> int:
        """``x2 - x1``."""
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        """``y2 - y1``."""
        return self.y2 - self.y1

    @property
    def centre(self) -> ClientPoint:
        """Integer centre point (the default click target)."""
        return ClientPoint(x=(self.x1 + self.x2) // 2, y=(self.y1 + self.y2) // 2)


class BuildStamp(Contract):
    """What the deploy tool wrote about this installation (``build_stamp.json``, ADR-0011)."""

    version: str
    commit: str
    branch: str | None = None
    dirty: bool = False  # built from a checkout with uncommitted changes
    built_at: datetime | None = None
    deployed_at: datetime | None = None
    lock_sha256: str | None = None
    manifest_sha256: str | None = None  # the bundle's manifest; None before bundles exist (R6)
    files: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()
    wheels: tuple[str, ...] = ()
    restored: str | None = None  # the earlier deploy whose files this one put back


class VersionInfo(Contract):
    """Build/version identity reported by every service."""

    package: str
    version: str
    git_sha: str | None = None
    api_version: str = "v1"
    started_at: datetime | None = None
    build: BuildStamp | None = None  # None for a checkout that was not deployed


class ErrorResponse(Contract):
    """Body of every non-2xx response."""

    code: str
    message: str
    detail: dict[str, object] | None = None
