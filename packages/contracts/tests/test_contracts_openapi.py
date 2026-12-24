"""The v1 agent API is frozen: the rendered OpenAPI must match the committed snapshot.

If this fails because you changed a route or model on purpose, regenerate
with ``uv run python -m maple_contracts.openapi`` and review the diff: once an
agent serves v1, only additive changes are allowed (ADR-0011).
"""

import json
from typing import Any

import pytest
from maple_contracts.api.v1 import AGENT_API_V1, PROBLEMS, ScreenshotQuery
from maple_contracts.common import ClientBox, Contract
from maple_contracts.openapi import SNAPSHOT, build_openapi, query_parameters, render
from pydantic import ValidationError


def operation(path: str, method: str = "get") -> Any:
    paths: Any = build_openapi()["paths"]
    return paths[path][method]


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


def test_the_event_stream_is_a_get_of_server_sent_events_and_says_how_an_event_is_framed():
    events = operation("/v1/events")
    assert "x-websocket" not in events
    ok = events["responses"]["200"]
    assert ok["content"]["text/event-stream"]["x-event-data"] == {"$ref": "#/components/schemas/EventEnvelope"}
    for word in ("`id`", "`event`", "`data`", "no replay", "Last-Event-ID", "stream_id"):
        assert word in ok["description"]


def test_query_parameters_are_documented_with_their_bounds():
    def documented(path: str) -> dict[str, Any]:
        return {p["name"]: p["schema"] for p in operation(path)["parameters"] if p["in"] == "query"}

    lines, top = documented("/v1/logs")["lines"], documented("/v1/memory")["top"]
    assert (lines["minimum"], lines["maximum"], lines["default"]) == (1, 2000, 100)
    assert (top["minimum"], top["maximum"], top["default"]) == (1, 50, 15)
    screenshot = documented("/v1/screenshot")
    assert (screenshot["quality"]["minimum"], screenshot["quality"]["maximum"]) == (1, 100)
    assert screenshot["region"]["type"] == "string"
    assert "default" not in screenshot["region"]  # left out, not null


def test_every_answer_of_a_route_is_documented():
    for route in AGENT_API_V1:
        responses = operation(route.path, route.method.lower())["responses"]
        assert set(responses) == {"200", "default", *(str(status) for status in route.errors)}
        assert set(route.errors) <= set(PROBLEMS)
        assert ("401" in responses) == (route.auth == "token")
        assert ("413" in responses) == (route.method == "POST")


def test_the_codes_of_the_problems_differ():
    assert len({problem.code for problem in PROBLEMS.values()}) == len(PROBLEMS)


def test_queries_are_strict():
    for route in AGENT_API_V1:
        if route.query is not None:
            assert issubclass(route.query, Contract)
            with pytest.raises(ValidationError):
                route.query.model_validate_strings({"no_such": "1"})


def test_a_region_is_a_box_in_the_client_area():
    assert ScreenshotQuery().box is None
    assert ScreenshotQuery(region="10,20,30,40").box == ClientBox(x1=10, y1=20, x2=40, y2=60)


@pytest.mark.parametrize(
    "region", ["", "1,2,3", "1,2,3,4,5", "-1,0,5,5", "0,0,0,5", "0,0,5,0", "a,b,c,d", "1,2,3,999999"]
)
def test_a_region_that_is_no_box_is_refused(region: str):
    with pytest.raises(ValidationError):
        ScreenshotQuery(region=region)


def test_the_largest_region_is_a_box_and_a_larger_one_is_refused():
    assert ScreenshotQuery(region="99999,99999,99999,99999").box == ClientBox(x1=99999, y1=99999, x2=199998, y2=199998)
    with pytest.raises(ValidationError):
        ScreenshotQuery(region="0,0,100000,1")


def test_an_optional_parameter_keeps_a_default_that_is_not_null():
    class Query(Contract):
        kept: int | None = 5
        left_out: int | None = None

    parameters: Any = {parameter["name"]: parameter["schema"] for parameter in query_parameters(Query)}
    assert parameters["kept"]["default"] == 5
    assert parameters["kept"]["type"] == "integer"
    assert "default" not in parameters["left_out"]


def test_every_200_with_a_body_has_a_schema():
    for route in AGENT_API_V1:
        ok = operation(route.path, route.method.lower())["responses"]["200"]
        assert all(content["schema"] for content in ok.get("content", {}).values())
    metrics = operation("/v1/metrics")["responses"]["200"]["content"]
    assert list(metrics) == ["text/plain; version=0.0.4; charset=utf-8"]


def test_the_503_says_what_is_missing_and_not_only_that_too_many_ask():
    described = operation("/v1/screenshot")["responses"]["503"]["description"]
    assert described.startswith("There is no frame, or")
    assert "connections" not in PROBLEMS[503].meaning
    assert "route" in PROBLEMS[404].meaning
