"""Render a route table to an OpenAPI 3.1 document.

Pure pydantic (no FastAPI) so the contracts package stays dependency-light.
CI renders ``AGENT_API_V1`` and compares it with the committed snapshot
``packages/contracts/openapi/agent-v1.json``; any difference is an API change
that must be deliberate (regenerate with ``python -m maple_contracts.openapi``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from . import __version__
from .api.v1.routes import AGENT_API_V1, ERROR_MODEL, Route

REF_PREFIX = "#/components/schemas/"
SNAPSHOT = Path(__file__).resolve().parents[2] / "openapi" / "agent-v1.json"


def _models(routes: tuple[Route, ...]) -> list[type[BaseModel]]:
    seen: dict[str, type[BaseModel]] = {ERROR_MODEL.__name__: ERROR_MODEL}
    for route in routes:
        for model in (route.request, route.response):
            if model is not None:
                seen[model.__name__] = model
    return [seen[name] for name in sorted(seen)]


def _ref(model: type[BaseModel] | None) -> dict[str, object] | None:
    if model is None:
        return None
    return {"$ref": f"{REF_PREFIX}{model.__name__}"}


def _operation(route: Route) -> dict[str, object]:
    ok: dict[str, object] = {"description": "OK"}
    ref = _ref(route.response)
    if ref is not None:
        ok["content"] = {route.media_type: {"schema": ref}}
    elif route.media_type != "application/json":
        ok["content"] = {route.media_type: {}}
    op: dict[str, object] = {
        "summary": route.summary,
        "responses": {
            "200": ok,
            "default": {"description": "Error", "content": {"application/json": {"schema": _ref(ERROR_MODEL)}}},
        },
    }
    params = [p.strip("{}") for p in route.path.split("/") if p.startswith("{")]
    if params:
        op["parameters"] = [{"name": p, "in": "path", "required": True, "schema": {"type": "string"}} for p in params]
    request = _ref(route.request)
    if request is not None:
        op["requestBody"] = {"required": True, "content": {"application/json": {"schema": request}}}
    if route.auth == "token":
        op["security"] = [{"bearer": []}]
    if route.method == "WS":
        op["x-websocket"] = True
    return op


def build_openapi(routes: tuple[Route, ...] = AGENT_API_V1, title: str = "maple agent") -> dict[str, object]:
    """Return the OpenAPI document for a route table."""
    models = _models(routes)
    _, schema = models_json_schema([(m, "serialization") for m in models], ref_template=REF_PREFIX + "{model}")
    paths: dict[str, dict[str, object]] = {}
    for route in routes:
        method = "get" if route.method == "WS" else route.method.lower()
        paths.setdefault(route.path, {})[method] = _operation(route)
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
