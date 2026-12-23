"""The frozen v1 agent route table.

Single source of truth for the agent's HTTP surface: the agent registers
handlers for exactly these routes, the orchestrator client is generated from
them, and ``maple_contracts.openapi`` renders them to the committed OpenAPI
snapshot that CI diffs. Changing a route here is an API change (ADR-0011).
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
from .status import DebugFilesResponse, LogsResponse, MemoryResponse, StatusResponse

Method = Literal["GET", "POST", "WS"]
Auth = Literal["token", "none"]


@dataclass(frozen=True)
class Route:
    """One endpoint: method, path, models and auth requirement."""

    method: Method
    path: str
    summary: str
    response: type[BaseModel] | None
    request: type[BaseModel] | None = None
    auth: Auth = "token"
    media_type: str = "application/json"


AGENT_API_V1: tuple[Route, ...] = (
    # --- read ----------------------------------------------------------------
    Route("GET", "/v1/health", "Liveness probe", None, auth="none"),
    Route("GET", "/v1/version", "Build and API version", VersionInfo),
    Route("GET", "/v1/status", "Current agent snapshot", StatusResponse),
    Route("GET", "/v1/logs", "Recent structured log lines (?lines=N)", LogsResponse),
    Route(
        "GET", "/v1/screenshot", "Current client-area frame (?region=x,y,w,h&quality=N)", None, media_type="image/jpeg"
    ),
    Route("GET", "/v1/minimap", "Current minimap crop", None, media_type="image/png"),
    Route("GET", "/v1/metrics", "Prometheus text metrics (loop/capture timings)", None, media_type="text/plain"),
    Route("GET", "/v1/memory", "Machine memory and the programs using most of it (?top=N)", MemoryResponse),
    Route("GET", "/v1/debug/files", "Saved screenshots, recordings and earlier logs", DebugFilesResponse),
    Route(
        "GET",
        "/v1/debug/files/{root}/{folder}/{name}",
        "One file of that listing",
        None,
        media_type="application/octet-stream",
    ),
    # --- control -------------------------------------------------------------
    Route("POST", "/v1/commands", "Queue a command; a refusal is a 200 with its reason", CommandAck, CommandEnvelope),
    Route("GET", "/v1/commands/{command_id}", "State and outcome of a command", CommandStatus),
    # --- stream --------------------------------------------------------------
    Route("WS", "/v1/events", "Event stream (EventEnvelope JSON messages)", EventEnvelope),
)

ERROR_MODEL = ErrorResponse
PATH_PARAMETERS: Mapping[str, Any] = MappingProxyType(
    {"command_id": Identifier, "root": Identifier, "folder": FileName, "name": FileName}
)
"""What each ``{parameter}`` of a path may be. A file's route has exactly three, never a free path."""
