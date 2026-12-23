"""Render a route table to an OpenAPI 3.1 document.

Pure pydantic (no FastAPI) so the contracts package stays dependency-light.
CI renders ``AGENT_API_V1`` and compares it with the committed snapshot
``packages/contracts/openapi/agent-v1.json``; any difference is an API change
that must be deliberate (regenerate with ``python -m maple_contracts.openapi``).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from http import HTTPStatus
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, TypeAdapter
from pydantic.json_schema import models_json_schema

from . import __version__
from .api.v1.routes import AGENT_API_V1, ERROR_MODEL, EVENT_STREAM, JSON, PATH_PARAMETERS, PROBLEMS, Route

REF_PREFIX = "#/components/schemas/"
Refs = Mapping[type[BaseModel], dict[str, Any]]
API_DESCRIPTION = (
    "One request a connection. An unknown path is a 404 and another method of a known path a 405, both with an"
    " ErrorResponse; without a valid token either is a 401. `Host` is the address and port the agent listens on,"
    " or a name its settings allow."
    " A query parameter that is not declared is a 422. Nothing in a path is percent-decoded."
)
STREAM_DESCRIPTION = (
    "Server-sent events until either side closes: `id` is the event's `seq`, `event` its `type`, `data` the"
    " EventEnvelope (`x-event-data`) as JSON on one line. A line that starts with a colon is a comment, sent when"
    " nothing has happened for a while. A client keeps its sending side open: a half-closed connection ends the"
    " stream. `EventSource` cannot send the token. There is no replay and `Last-Event-ID` is ignored:"
    " when `id` jumps, or `stream_id` changes, read `/v1/status`, look up the commands still waited for,"
    " and read `/v1/logs`."
)
SNAPSHOT = Path(__file__).resolve().parents[2] / "openapi" / "agent-v1.json"


def _models(routes: tuple[Route, ...]) -> list[tuple[type[BaseModel], Literal["validation", "serialization"]]]:
    """Every model of the table: requests as they are read, responses as they are written.

    The two differ in one thing: a field with a default is optional in a request and
    always there in a response.
    """
    requests = {route.request.__name__: route.request for route in routes if route.request is not None}
    responses = {route.response.__name__: route.response for route in routes if route.response is not None}
    responses[ERROR_MODEL.__name__] = ERROR_MODEL
    both = requests.keys() & responses.keys()
    if both:
        raise ValueError(f"a model is a request and a response: {sorted(both)}")
    return [
        *((requests[name], "validation") for name in sorted(requests)),
        *((responses[name], "serialization") for name in sorted(responses)),
    ]


def _error(description: str, refs: Refs) -> dict[str, object]:
    return {"description": description, "content": {JSON: {"schema": refs[ERROR_MODEL]}}}


def _described(status: int, route: Route) -> str:
    meaning = PROBLEMS[status].meaning
    if status == HTTPStatus.SERVICE_UNAVAILABLE and route.unavailable:
        return f"{route.unavailable}, or the agent is too busy. {meaning}"
    return meaning


def _success(route: Route, refs: Refs) -> dict[str, object]:
    if route.media_type == EVENT_STREAM and route.response is not None:
        # OpenAPI 3.1 has no word for the items of a stream (3.2 has ``itemSchema``)
        stream = {"schema": {"type": "string"}, "x-event-data": refs[route.response]}
        return {"description": STREAM_DESCRIPTION, "content": {route.media_type: stream}}
    if route.response is not None:
        return {"description": "OK", "content": {route.media_type: {"schema": refs[route.response]}}}
    if route.media_type != JSON:
        binary = {} if route.media_type.startswith("text/") else {"format": "binary"}
        return {"description": "OK", "content": {route.media_type: {"schema": {"type": "string", **binary}}}}
    return {"description": "OK, without a body"}


def query_parameters(query: type[BaseModel]) -> list[dict[str, object]]:
    """A query model as the document's parameters."""
    schema = query.model_json_schema()
    required = schema.get("required", [])
    return [
        {"name": name, "in": "query", "required": name in required, "schema": _without_null(value)}
        for name, value in schema["properties"].items()
    ]


def _without_null(schema: dict[str, Any]) -> dict[str, Any]:
    """An optional parameter is left out, never null: a query has no such value."""
    options = [option for option in schema.get("anyOf", []) if option != {"type": "null"}]
    if len(options) != 1:
        return schema
    kept = {key: value for key, value in schema.items() if key != "anyOf"}
    if kept.get("default", ...) is None:
        del kept["default"]
    return {**kept, **options[0]}


def _path_parameter(name: str) -> dict[str, object]:
    schema = TypeAdapter[str](PATH_PARAMETERS[name]).json_schema()
    return {"name": name, "in": "path", "required": True, "schema": schema}


def _operation(route: Route, refs: Refs) -> dict[str, object]:
    responses: dict[str, object] = {"200": _success(route, refs), "default": _error("Error", refs)}
    responses.update({str(status): _error(_described(status, route), refs) for status in route.errors})
    op: dict[str, object] = {"summary": route.summary, "responses": responses}
    params = [_path_parameter(name) for name in route.parameters]
    if route.query is not None:
        params += query_parameters(route.query)
    if params:
        op["parameters"] = params
    if route.request is not None:
        op["requestBody"] = {"required": True, "content": {JSON: {"schema": refs[route.request]}}}
    if route.auth == "token":
        op["security"] = [{"bearer": []}]
    return op


def build_openapi(routes: tuple[Route, ...] = AGENT_API_V1, title: str = "maple agent") -> dict[str, object]:
    """Return the OpenAPI document for a route table."""
    models = _models(routes)
    by_mode, schema = models_json_schema(models, ref_template=REF_PREFIX + "{model}")
    refs = {model: by_mode[model, mode] for model, mode in models}
    paths: dict[str, dict[str, object]] = {}
    for route in routes:
        paths.setdefault(route.path, {})[route.method.lower()] = _operation(route, refs)
    return {
        "openapi": "3.1.0",
        "info": {
            "title": title,
            "version": f"v1 (maple-contracts {__version__})",
            "description": API_DESCRIPTION,
        },
        "paths": paths,
        "components": {
            "schemas": schema.get("$defs", {}),
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
        },
    }


def render(routes: tuple[Route, ...] = AGENT_API_V1) -> str:
    """Stable JSON text (sorted keys, trailing newline) for snapshot diffs."""
    return json.dumps(build_openapi(routes), indent=2, sort_keys=True) + "\n"


def main() -> int:
    """Write the snapshot (``--check`` only compares and returns 1 on drift)."""
    text = render()
    if "--check" in sys.argv:
        current = SNAPSHOT.read_text(encoding="utf-8") if SNAPSHOT.exists() else ""
        return 0 if current == text else 1
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    with SNAPSHOT.open("w", encoding="utf-8", newline="\n") as handle:  # LF on every OS (.gitattributes)
        handle.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
