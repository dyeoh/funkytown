"""The frozen v1 agent route table.

Single source of truth for the agent's HTTP surface: the agent registers
handlers for exactly these routes, the orchestrator client is generated from
them, and ``maple_contracts.openapi`` renders them to the committed OpenAPI
snapshot that CI diffs. Changing a route here is an API change (ADR-0011).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from ...common import ErrorResponse, VersionInfo
from .control import (
    ActionRequest,
    ActionResult,
    CommandAccepted,
    ConfigPatch,
    InputSelfTestResult,
    RecordRequest,
    RecordResult,
)
from .events import EventEnvelope
from .status import LogsResponse, StatusResponse

Method = Literal["GET", "POST", "PATCH", "WS"]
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
    # --- control -------------------------------------------------------------
    Route("POST", "/v1/bot/{command}", "Start/stop/pause/resume/reload/restart", CommandAccepted),
    Route("POST", "/v1/actions/{name}", "Run a registered action", CommandAccepted, ActionRequest),
    Route("GET", "/v1/actions/{command_id}", "Result of a queued action", ActionResult),
    Route("PATCH", "/v1/config", "Validated runtime settings change", CommandAccepted, ConfigPatch),
    Route("POST", "/v1/input/selftest", "Re-run input device auto-detection", InputSelfTestResult),
    Route(
        "POST", "/v1/debug/record", "Dump the frame/input/event recorder to a frame folder", RecordResult, RecordRequest
    ),
    # --- stream --------------------------------------------------------------
    Route("WS", "/v1/events", "Event stream (EventEnvelope JSON messages)", EventEnvelope),
)

ERROR_MODEL = ErrorResponse
