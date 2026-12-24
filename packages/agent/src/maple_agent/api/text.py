"""Text and values from elsewhere, made fit for JSON."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

MAX_DEPTH = 8


def sendable(text: str) -> str:
    """``text`` without the lone surrogates a Windows file name can hold: one would spoil a whole page."""
    return text if text.isascii() else text.encode("utf-8", "replace").decode("utf-8")


def sendable_value(value: Any, depth: int = MAX_DEPTH) -> Any:
    """``value`` as JSON can carry it, inside lists and mappings too; anything else, and what is too deep, as text."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping) and depth:
        pairs = cast("Mapping[Any, Any]", value).items()
        return {sendable(str(key)): sendable_value(item, depth - 1) for key, item in pairs}
    if isinstance(value, (list, tuple)) and depth:
        return [sendable_value(item, depth - 1) for item in cast("list[Any]", value)]
    return sendable(str(cast("object", value)))
