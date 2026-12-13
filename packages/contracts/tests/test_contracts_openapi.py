"""The v1 agent API is frozen: the rendered OpenAPI must match the committed snapshot.

If this fails because you changed a route or model on purpose, regenerate
with ``uv run python -m maple_contracts.openapi`` and review the diff: once an
agent serves v1, only additive changes are allowed (ADR-0011).
"""

import json

from maple_contracts.api.v1 import AGENT_API_V1
from maple_contracts.openapi import SNAPSHOT, build_openapi, render


def test_snapshot_matches_route_table():
    assert SNAPSHOT.exists(), "run: uv run python -m maple_contracts.openapi"
    assert SNAPSHOT.read_text(encoding="utf-8") == render()


def test_every_route_is_documented_with_resolvable_refs():
    doc = build_openapi()
    schemas = doc["components"]["schemas"]  # type: ignore[index]
    text = json.dumps(doc)
    for ref in {part.split('"')[0] for part in text.split("#/components/schemas/")[1:]}:
        assert ref in schemas, f"dangling $ref {ref}"
    for route in AGENT_API_V1:
        assert route.path in doc["paths"]  # type: ignore[operator]


def test_only_health_is_unauthenticated():
    open_routes = [r.path for r in AGENT_API_V1 if r.auth == "none"]
    assert open_routes == ["/v1/health"]
