"""Every answer that is not a 200."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, cast

from maple_contracts.api.v1 import PROBLEMS
from maple_contracts.common import ErrorResponse
from maple_core.errors import MapleError
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

PROBLEMS_SHOWN = 5
PROBLEM_MAX_LENGTH = 200
UNNAMED = "(a name we do not know)"


class ApiError(MapleError):
    """A request that is refused with ``status``. The caller is told ``problems``, so they hold nothing private."""

    def __init__(self, status: int, problems: Iterable[str] = (), allow: str | None = None) -> None:
        super().__init__(f"{status} {PROBLEMS[status].code}")
        self.status = status
        self.allow = allow  # the method a 405 names
        self._problems = [problem[:PROBLEM_MAX_LENGTH] for problem in problems]

    def body(self) -> bytes:
        """The ``ErrorResponse`` as JSON."""
        problem = PROBLEMS[self.status]
        detail: dict[str, object] | None = {"problems": self._problems} if self._problems else None
        return ErrorResponse(code=problem.code, message=problem.meaning, detail=detail).model_dump_json().encode()


def invalid(exc: ValidationError, known: frozenset[str]) -> ApiError:
    """The 422 for a request a contract model refused, without anything that was sent.

    That goes for names too: somebody may have put a secret where a field's name belongs. So a
    place is named only as far as its parts are ``known`` names of the model.
    """
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    shown = [f"{_place(error['loc'], known)}{_meaning(error)}" for error in errors[:PROBLEMS_SHOWN]]
    if len(errors) > PROBLEMS_SHOWN:
        shown.append(f"and {len(errors) - PROBLEMS_SHOWN} more")
    return ApiError(422, shown)


def known_names(model: type[BaseModel]) -> frozenset[str]:
    """The names of the model's fields and of its kinds, inner models included."""
    return frozenset(_names(model.model_json_schema()))


def _names(schema: Any) -> Iterable[str]:
    if isinstance(schema, list):
        for item in cast("list[Any]", schema):
            yield from _names(item)
    if isinstance(schema, dict):
        found = cast("dict[str, Any]", schema)
        yield from found.get("properties", {})
        yield from (value for key, value in found.items() if key == "const" and isinstance(value, str))
        for item in found.values():
            yield from _names(item)


def _place(location: tuple[int | str, ...], known: frozenset[str]) -> str:
    parts = [str(part) if isinstance(part, int) or part in known else UNNAMED for part in location]
    return f"{'.'.join(parts)}: " if parts else ""


def _meaning(error: ErrorDetails) -> str:
    """What is wrong. One of pydantic's messages quotes what was sent."""
    return "not a kind we know" if error["type"] == "union_tag_invalid" else error["msg"]
