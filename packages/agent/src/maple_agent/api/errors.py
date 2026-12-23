"""Every answer that is not a 200."""

from __future__ import annotations

from collections.abc import Iterable

from maple_contracts.api.v1 import PROBLEMS
from maple_contracts.common import ErrorResponse
from maple_core.errors import MapleError
from pydantic import ValidationError

PROBLEMS_SHOWN = 5
PROBLEM_MAX_LENGTH = 200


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


def invalid(exc: ValidationError) -> ApiError:
    """The 422 for a request a contract model refused, without the values that were sent."""
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    shown = [f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in errors[:PROBLEMS_SHOWN]]
    if len(errors) > PROBLEMS_SHOWN:
        shown.append(f"and {len(errors) - PROBLEMS_SHOWN} more")
    return ApiError(422, shown)
