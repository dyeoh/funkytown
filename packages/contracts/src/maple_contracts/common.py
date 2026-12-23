"""Primitive types shared across contract families.

All on-screen geometry is in **client-area pixels** of the game window
(origin = top-left of the client rect, excluding title bar and borders).
Only the input backend converts to screen coordinates, at dispatch time, so
DPI scaling and window chrome can never shift a click (ADR-0004).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    GetJsonSchemaHandler,
    StringConstraints,
    model_validator,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

IDENTIFIER_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9_-]*$"
IDENTIFIER_MAX_LENGTH = 64

NonNegInt = Annotated[int, Field(ge=0)]
PositiveInt = Annotated[int, Field(gt=0)]
NonNegFloat = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Percent = Annotated[int, Field(ge=0, le=100)]
FileName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$", min_length=1, max_length=255)]
"""One segment of a served file's route: no slash, and never ``.`` or ``..``."""
Identifier = Annotated[
    str, StringConstraints(pattern=IDENTIFIER_PATTERN, min_length=1, max_length=IDENTIFIER_MAX_LENGTH)
]
"""A plain name: no dot, slash, space or quote, so it can hold neither a path nor a command line."""


class Contract(BaseModel):
    """Base for every wire model: immutable, and strict about unknown fields, as a request must be."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Report(Contract):
    """Base for what an agent sends: responses and events.

    A reader ignores fields it does not know, so an agent may add some without breaking an
    older UI or orchestrator (ADR-0011).
    """

    model_config = ConfigDict(extra="ignore")


class OpenEnum(StrEnum):
    """An enum in a response or an event that may grow: a value a reader does not know reads as ``UNKNOWN``.

    Each subclass has an ``UNKNOWN`` member. An agent never sends it. The API document lists
    the values under ``x-extensible-enum``, so that generated clients stay open too.
    """

    @classmethod
    def _missing_(cls, value: object) -> Self | None:
        return cls.__members__.get("UNKNOWN") if isinstance(value, str) else None

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler) -> JsonSchemaValue:
        """The schema as a plain string that names today's values."""
        schema = handler.resolve_ref_schema(handler(core_schema))
        schema["x-extensible-enum"] = [value for value in schema.pop("enum") if value != "unknown"]
        return schema


class ClientPoint(Contract):
    """A point in client-area pixels. Closed: it is part of requests too and will not grow."""

    x: int
    y: int


class ClientBox(Contract):
    """An axis-aligned box in client-area pixels; ``x2``/``y2`` are exclusive. Closed, as ``ClientPoint``."""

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


class BuildStamp(Report):
    """What the deploy tool wrote about this installation (``build_stamp.json``, ADR-0011)."""

    version: str
    commit: str
    branch: str | None = None
    dirty: bool = False  # built from a checkout with uncommitted changes
    built_at: AwareDatetime | None = None
    deployed_at: AwareDatetime | None = None
    lock_sha256: str | None = None
    manifest_sha256: str | None = None  # the bundle's manifest; None before bundles exist (R6)
    files: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()
    wheels: tuple[str, ...] = ()
    restored: str | None = None  # the earlier deploy whose files this one put back


class VersionInfo(Report):
    """Build/version identity reported by every service."""

    package: str
    version: str
    git_sha: str | None = None
    api_version: str = "v1"
    started_at: AwareDatetime | None = None
    build: BuildStamp | None = None  # None for a checkout that was not deployed


class ErrorResponse(Report):
    """Body of every non-2xx response."""

    code: str
    message: str
    detail: dict[str, object] | None = None
