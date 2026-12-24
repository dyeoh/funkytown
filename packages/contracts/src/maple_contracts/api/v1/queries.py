"""Query parameters: what may follow the ``?`` of a route, typed and bounded.

They are requests, so they are strict: a parameter a route does not declare, one given twice
or a value out of its bounds is a 422, never a guess.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints, field_validator

from ...common import ClientBox, Contract, Percent

REGION_PATTERN = r"^[0-9]{1,5},[0-9]{1,5},[0-9]{1,5},[0-9]{1,5}$"


class LogsQuery(Contract):
    """``GET /v1/logs``."""

    lines: Annotated[int, Field(ge=1, le=2000, description="How many of the newest log records")] = 100


class MemoryQuery(Contract):
    """``GET /v1/memory``."""

    top: Annotated[int, Field(ge=1, le=50, description="How many programs, those using most memory first")] = 15


class ScreenshotQuery(Contract):
    """``GET /v1/screenshot``."""

    region: Annotated[
        str | None,
        StringConstraints(pattern=REGION_PATTERN),
        Field(
            description="x,y,w,h in client-area pixels: only this part. What lies outside the frame is cut off;"
            " a region wholly outside it is a 422"
        ),
    ] = None
    quality: Annotated[Percent, Field(ge=1, description="JPEG quality")] = 80

    @field_validator("region")
    @classmethod
    def _is_a_box(cls, value: str | None) -> str | None:
        if value is not None:
            _box(value)  # whatever a ``ClientBox`` refuses is refused here, not when it is used
        return value

    @property
    def box(self) -> ClientBox | None:
        """``region`` as a box; None for the whole frame."""
        return None if self.region is None else _box(self.region)


def _box(region: str) -> ClientBox:
    x, y, width, height = (int(number) for number in region.split(","))
    if not (width and height):
        raise ValueError("a region has a width and a height above 0")
    return ClientBox(x1=x, y1=y, x2=x + width, y2=y + height)
