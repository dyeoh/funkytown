"""An older reader and a newer agent: additions to responses and events must not break today's models (ADR-0011)."""

from datetime import UTC, datetime
from typing import Any, get_args

import pytest
from maple_contracts.api.v1 import (
    AGENT_API_V1,
    EVENT_TYPES,
    BotState,
    CommandAck,
    CommandEnded,
    CommandState,
    CommandStatus,
    EventEnvelope,
    FailureReason,
    KnownEvent,
    LogsResponse,
    RejectReason,
    RuneDetected,
    StatusResponse,
    UnknownEvent,
    UnknownResult,
)
from maple_contracts.common import ClientBox, ClientPoint, Contract, OpenEnum, Report
from maple_contracts.openapi import build_openapi
from pydantic import BaseModel, ValidationError

NOW = "2026-12-24T01:00:00Z"
STATUS: dict[str, Any] = {
    "stream_id": "s",
    "event_seq": 4,
    "published_at": NOW,
    "state": "enabled",
    "state_since": NOW,
    "capture": {"backend": "wgc"},
    "input": {"backend": "interception"},
    "version": {"package": "maple-agent", "version": "2"},
}
COMMAND: dict[str, Any] = {
    "stream_id": "s",
    "command_id": "c",
    "idempotency_key": "k",
    "kind": "action",
    "state": "queued",
    "submitted_at": NOW,
    "expires_at": NOW,
}


def test_a_newer_status_is_read():
    newer = {
        **STATUS,
        "state": "trading",
        "mood": "good",
        "capture": {"backend": "dxgi", "gpu": 1},
        "input": {"backend": "hid"},
        "version": {**STATUS["version"], "channel": "beta", "build": {"version": "2", "commit": "a", "signed": True}},
    }
    status = StatusResponse.model_validate(newer)
    assert status.state is BotState.UNKNOWN
    assert (status.capture.backend, status.input.backend) == ("unknown", "unknown")
    assert status.version.build is not None


def test_a_newer_commands_life_is_read():
    cancelled = CommandStatus.model_validate({**COMMAND, "kind": "trade", "state": "cancelled", "reason": "asked"})
    assert (cancelled.kind, cancelled.state, cancelled.reason) == ("unknown", CommandState.UNKNOWN, "unknown")
    ran = {"state": "finished", "started_at": NOW, "ended_at": NOW, "duration_s": 1}
    traded = CommandStatus.model_validate({**COMMAND, **ran, "result": {"kind": "trade", "mesos": 5}})
    assert traded.result == UnknownResult(kind="trade")
    failed = CommandStatus.model_validate({**COMMAND, **ran, "state": "failed", "reason": "too_shy"})
    assert failed.reason is FailureReason.UNKNOWN
    ack = CommandAck.model_validate({"command_id": "c", "accepted": False, "reason": "too_shy", "retry_in_s": 5})
    assert ack.reason is RejectReason.UNKNOWN


def test_an_event_of_an_unknown_type_keeps_its_number():
    newer = {"stream_id": "s", "seq": 9, "shard": 2, "event": {"type": "trade_offered", "ts": NOW, "mesos": 5}}
    envelope = EventEnvelope.model_validate(newer)
    assert envelope.seq == 9
    assert envelope.event == UnknownEvent(type="trade_offered", ts=datetime(2026, 12, 24, 1, tzinfo=UTC))


def test_a_known_event_grows_but_may_not_be_broken():
    rune = {"type": "rune_detected", "ts": NOW, "position": {"x": 1, "y": 2}, "colour": "blue"}
    assert isinstance(EventEnvelope.model_validate({"stream_id": "s", "seq": 1, "event": rune}).event, RuneDetected)
    del rune["position"]
    with pytest.raises(ValidationError):  # not passed off as an event nobody knows
        EventEnvelope.model_validate({"stream_id": "s", "seq": 1, "event": rune})
    with pytest.raises(ValidationError):
        CommandStatus.model_validate({**COMMAND, "result": {"kind": "record"}})


def test_a_log_level_of_a_library_does_not_lose_the_log():
    line = {"ts": NOW, "level": "level 15", "event": "x", "logger": "lib"}
    assert LogsResponse.model_validate({"lines": [line]}).lines[0].level == "unknown"


def test_the_event_types_are_the_members_of_the_union():
    assert set(EVENT_TYPES) == set(get_args(get_args(KnownEvent)[0]))
    assert CommandEnded in EVENT_TYPES


def nested(model: type[BaseModel], found: set[Any]) -> set[Any]:
    """Every model and enum a model's fields lead to, itself included."""
    waiting: list[Any] = [model]
    while waiting:
        item = waiting.pop()
        if isinstance(item, type) and issubclass(item, BaseModel) and item not in found:
            waiting.extend(field.annotation for field in item.model_fields.values())
        if isinstance(item, type):
            found.add(item)
        waiting.extend(get_args(item))
    return found


def test_everything_an_agent_sends_is_open_and_everything_it_takes_is_strict():
    sent: set[Any] = set()
    taken: set[Any] = set()
    for route in AGENT_API_V1:
        if route.response is not None:
            nested(route.response, sent)
        if route.request is not None:
            nested(route.request, taken)
    models = {item for item in sent if issubclass(item, BaseModel)} - {ClientBox, ClientPoint}
    assert all(issubclass(item, Report) and item.model_config["extra"] == "ignore" for item in models)
    enums = {item for item in sent if issubclass(item, str) and item is not str}
    assert len(enums) == 9
    assert all(issubclass(item, OpenEnum) and item("never heard of it") is item["UNKNOWN"] for item in enums)
    asked = {item for item in taken if issubclass(item, BaseModel)}
    assert all(issubclass(item, Contract) and item.model_config["extra"] == "forbid" for item in asked)
    assert not any(issubclass(item, OpenEnum) for item in taken)


def test_the_document_tells_generated_clients_which_enums_are_open():
    schemas: Any = build_openapi()["components"]
    state = schemas["schemas"]["BotState"]
    assert "enum" not in state
    assert "enabled" in state["x-extensible-enum"]
    assert "unknown" not in state["x-extensible-enum"]
    assert "start" in schemas["schemas"]["BotCommand"]["enum"]
    assert "additionalProperties" not in schemas["schemas"]["StatusResponse"]
    assert schemas["schemas"]["CommandEnvelope"]["additionalProperties"] is False


@pytest.mark.parametrize(
    "wrong",
    [
        {"published_at": "2026-12-24T01:00:00"},  # no time zone
        {"state_since": datetime(2026, 12, 24)},  # noqa: DTZ001 (naive on purpose)
        {"event_seq": -1},
        {"watchers_idle_s": float("nan")},
        {"capture": {"backend": "wgc", "fps": float("inf")}},
        {"capture": {"backend": "wgc", "p95_latency_ms": -1}},
        {"capture": {"backend": "wgc", "client_size": (0, 768)}},
    ],
)
def test_a_naive_time_or_an_impossible_number_is_no_status(wrong: dict[str, Any]):
    with pytest.raises(ValidationError):
        StatusResponse.model_validate({**STATUS, **wrong})
