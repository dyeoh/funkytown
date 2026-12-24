"""The frozen v1 agent route table.

Single source of truth for the agent's HTTP surface: the agent registers
handlers for exactly these routes, the orchestrator client is generated from
them, and ``maple_contracts.openapi`` renders them to the committed OpenAPI
snapshot that CI diffs. Changing a route here is an API change (ADR-0011).

What a caller gets is part of the table too. A 200 has the route's own body. Every other
answer has an ``ErrorResponse`` with the ``code`` of ``PROBLEMS``; ``Route.errors`` says
which of them a route can give.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel

from ...common import ErrorResponse, FileName, Identifier, VersionInfo
from .control import CommandAck, CommandEnvelope, CommandStatus
from .events import EventEnvelope
from .queries import LogsQuery, MemoryQuery, ScreenshotQuery
from .status import DebugFilesResponse, LogsResponse, MemoryResponse, StatusResponse

Method = Literal["GET", "POST"]
Auth = Literal["token", "none"]
JSON = "application/json"
METRICS = "text/plain; version=0.0.4; charset=utf-8"  # the type Prometheus asks for
EVENT_STREAM = "text/event-stream"


@dataclass(frozen=True, slots=True)
class Problem:
    """One kind of answer that is not a 200: the ``code`` in its body, and what it means."""

    code: str
    meaning: str


PROBLEMS: Mapping[int, Problem] = MappingProxyType(
    {
        400: Problem("bad_request", "Not an HTTP/1.0 or 1.1 request the agent can read, or a body where none belongs"),
        401: Problem("unauthorized", "No valid token. Nothing more is said, whatever was asked for"),
        403: Problem(
            "forbidden",
            "The request has an `Origin` or a `Sec-Fetch-Site`: it comes from a browser, and no page may use this API",
        ),
        404: Problem("not_found", "No such route, command or file"),
        405: Problem("method_not_allowed", "The path takes another method, which `Allow` names"),
        413: Problem("body_too_large", "The body is larger than any valid envelope"),
        415: Problem("unsupported_media_type", "The body needs `Content-Type: application/json`"),
        417: Problem("expectation_failed", "`Expect` can only be `100-continue`, with a body, on HTTP/1.1"),
        421: Problem("misdirected_request", "`Host` is no address or name this agent answers to"),
        422: Problem("invalid_request", "A query parameter or the body is not valid; `detail.problems` says why"),
        431: Problem("head_too_large", "The request line and the headers together are too large"),
        500: Problem("internal_error", "The agent failed to answer; its log says why"),
        503: Problem("unavailable", "Not available now; `detail.problems` says why. Try again later"),
    }
)
ALWAYS_POSSIBLE = (400, 403, 417, 421, 422, 431, 500, 503)


@dataclass(frozen=True)
class Route:
    """One endpoint: method, path, models and auth requirement."""

    method: Method
    path: str
    summary: str
    response: type[BaseModel] | None
    request: type[BaseModel] | None = None
    query: type[BaseModel] | None = None
    auth: Auth = "token"
    media_type: str = JSON
    unavailable: str | None = None  # when it answers 503, besides an agent that is too busy

    @property
    def parameters(self) -> tuple[str, ...]:
        """Names of the path's ``{parameters}``, in order."""
        return tuple(part.strip("{}") for part in self.path.split("/") if part.startswith("{"))

    @property
    def errors(self) -> tuple[int, ...]:
        """The statuses other than 200 it can answer with."""
        posts = self.request is not None
        own = {401: self.auth == "token", 404: bool(self.parameters), 413: posts, 415: posts}
        return tuple(sorted((*ALWAYS_POSSIBLE, *(status for status, possible in own.items() if possible))))


AGENT_API_V1: tuple[Route, ...] = (
    # --- read ----------------------------------------------------------------
    Route("GET", "/v1/health", "Liveness probe", None, auth="none"),
    Route("GET", "/v1/version", "Build and API version", VersionInfo),
    Route(
        "GET", "/v1/status", "Current agent snapshot", StatusResponse, unavailable="The bot has not published one yet"
    ),
    Route("GET", "/v1/logs", "Recent structured log lines", LogsResponse, query=LogsQuery),
    Route(
        "GET",
        "/v1/screenshot",
        "Current client-area frame",
        None,
        query=ScreenshotQuery,
        media_type="image/jpeg",
        unavailable="There is no frame",
    ),
    Route(
        "GET", "/v1/minimap", "Current minimap crop", None, media_type="image/png", unavailable="There is no minimap"
    ),
    Route("GET", "/v1/metrics", "Prometheus text metrics (loop/capture timings)", None, media_type=METRICS),
    Route("GET", "/v1/memory", "Machine memory and the programs using most of it", MemoryResponse, query=MemoryQuery),
    Route("GET", "/v1/debug/files", "Saved screenshots, recordings and earlier logs", DebugFilesResponse),
    Route(
        "GET",
        "/v1/debug/files/{root}/{folder}/{name}",
        "One file of that listing, cut off when it takes over ten minutes to send",
        None,
        media_type="application/octet-stream",
    ),
    # --- control -------------------------------------------------------------
    Route("POST", "/v1/commands", "Queue a command; a refusal is a 200 with its reason", CommandAck, CommandEnvelope),
    Route("GET", "/v1/commands/{command_id}", "State and outcome of a command", CommandStatus),
    # --- stream --------------------------------------------------------------
    Route(
        "GET",
        "/v1/events",
        "Event stream (server-sent events)",
        EventEnvelope,
        media_type=EVENT_STREAM,
        unavailable="Too many listeners",
    ),
)

ERROR_MODEL = ErrorResponse
PATH_PARAMETERS: Mapping[str, Any] = MappingProxyType(
    {"command_id": Identifier, "root": Identifier, "folder": FileName, "name": FileName}
)
"""What each ``{parameter}`` of a path may be. A file's route has exactly three, never a free path.

No character these allow needs percent-encoding, and none is decoded: a path with a ``%`` is a 404.
"""
