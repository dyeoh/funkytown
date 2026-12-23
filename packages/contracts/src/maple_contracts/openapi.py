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
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, TypeAdapter
from pydantic.json_schema import models_json_schema

from . import __version__
from .api.v1.routes import AGENT_API_V1, ERROR_MODEL, PATH_PARAMETERS, Route

REF_PREFIX = "#/components/schemas/"
Refs = Mapping[type[BaseModel], dict[str, Any]]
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
    return {"description": description, "content": {"application/json": {"schema": refs[ERROR_MODEL]}}}


def _path_parameter(name: str) -> dict[str, object]:
    schema = TypeAdapter[str](PATH_PARAMETERS[name]).json_schema()
    return {"name": name, "in": "path", "required": True, "schema": schema}


def _operation(route: Route, refs: Refs) -> dict[str, object]:
    ok: dict[str, object] = {"description": "OK"}
    if route.response is not None:
        ok["content"] = {route.media_type: {"schema": refs[route.response]}}
    elif route.media_type != "application/json":
        ok["content"] = {route.media_type: {}}
    params = [p.strip("{}") for p in route.path.split("/") if p.startswith("{")]
    responses: dict[str, object] = {"200": ok, "default": _error("Error", refs)}
    if route.auth == "token":
        responses["401"] = _error("No valid token", refs)
    if params:
        responses["404"] = _error("No such command or file", refs)
    op: dict[str, object] = {"summary": route.summary, "responses": responses}
    if params:
        op["parameters"] = [_path_parameter(name) for name in params]
    if route.request is not None:
        op["requestBody"] = {"required": True, "content": {"application/json": {"schema": refs[route.request]}}}
    if route.auth == "token":
        op["security"] = [{"bearer": []}]
    if route.method == "WS":
        op["x-websocket"] = True
    return op


def build_openapi(routes: tuple[Route, ...] = AGENT_API_V1, title: str = "maple agent") -> dict[str, object]:
    """Return the OpenAPI document for a route table."""
    models = _models(routes)
    by_mode, schema = models_json_schema(models, ref_template=REF_PREFIX + "{model}")
    refs = {model: by_mode[model, mode] for model, mode in models}
    paths: dict[str, dict[str, object]] = {}
    for route in routes:
        method = "get" if route.method == "WS" else route.method.lower()
        paths.setdefault(route.path, {})[method] = _operation(route, refs)
    return {
        "openapi": "3.1.0",
        "info": {"title": title, "version": f"v1 (maple-contracts {__version__})"},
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
