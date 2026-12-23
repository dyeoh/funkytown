"""The command side of the agent API: the envelope, its acknowledgement and what no command may carry."""

import json
from datetime import UTC, datetime
from typing import Any, get_args

import pytest
from maple_contracts.api.v1 import (
    AGENT_API_V1,
    ActionRequest,
    BotCommand,
    BotRequest,
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandKind,
    CommandState,
    CommandStatus,
    ConfigPatch,
    EventEnvelope,
    RecordRequest,
    RecordResult,
    RejectReason,
)
from maple_contracts.common import IDENTIFIER_PATTERN, BuildStamp
from maple_contracts.openapi import build_openapi
from pydantic import ValidationError

NOW = datetime(2026, 12, 23, tzinfo=UTC)
KINDS = {"bot", "action", "config", "input_selftest", "record"}


def envelope(command: object) -> dict[str, object]:
    return {"command_id": "c1", "idempotency_key": "k1", "command": command}


def test_the_command_kinds_are_exactly_these():
    # A new kind is a decision about what a machine may be told to do (ADR-0007): change this list on purpose.
    mapping = CommandEnvelope.model_json_schema()["properties"]["command"]["discriminator"]["mapping"]
    assert set(mapping) == KINDS == set(get_args(CommandKind))


@pytest.mark.parametrize(
    "command",
    [
        {"kind": "shell", "command": "dir"},
        {"kind": "bot", "command": "format"},
        {"command": "start"},
        {"kind": "action", "name": "../run"},
        {"kind": "action", "name": "go to town"},
        {"kind": "action", "name": "x\n"},
        {"kind": "action", "name": "x", "timeout_s": 0},
        {"kind": "record", "label": "..\\..\\startup"},
        {"kind": "record", "path": "C:/x"},
        {"kind": "config", "changes": {}},
        {"kind": "config", "changes": {"api.bind_host": ["a"]}},
        {"kind": "config", "changes": {"../x": 1}},
    ],
)
def test_an_unknown_or_malformed_command_is_no_envelope(command: dict[str, object]):
    with pytest.raises(ValidationError):
        CommandEnvelope.model_validate(envelope(command))


@pytest.mark.parametrize("missing", ["command_id", "idempotency_key", "command"])
def test_an_envelope_needs_its_id_its_key_and_its_command(missing: str):
    body = envelope({"kind": "bot", "command": "start"})
    del body[missing]
    with pytest.raises(ValidationError):
        CommandEnvelope.model_validate(body)


def test_every_command_round_trips_through_json():
    commands = (
        BotRequest(command=BotCommand.RELOAD),
        ActionRequest(name="change_channel", args={"channel": 3}),
        ConfigPatch(changes={"a.b": True, "a.c": 1.5, "a.d": None, "a.e": "x"}),
        RecordRequest(label="stuck"),
    )
    for command in commands:
        sent = CommandEnvelope(command_id="c", idempotency_key="k", command=command)
        assert CommandEnvelope.model_validate_json(sent.model_dump_json()) == sent


def free_strings(node: Any, definitions: dict[str, Any], where: str = "") -> list[str]:
    """Where in a JSON schema a string is neither a fixed choice nor an identifier, or anything at all is allowed."""
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        return free_strings(definitions[name], definitions, name)
    found: list[str] = []
    for option in [*node.get("anyOf", []), *node.get("oneOf", [])]:
        found += free_strings(option, definitions, where)
    for name, field in node.get("properties", {}).items():
        found += free_strings(field, definitions, f"{where}.{name}")
    chosen = {"enum", "const"} & node.keys() or node.get("pattern") == IDENTIFIER_PATTERN
    open_object = node.get("type") == "object" and "properties" not in node  # a mapping: any names, any values
    if open_object or (node.get("type") == "string" and not chosen):
        found.append(where)
    return found


def test_free_values_reach_the_agent_only_where_it_checks_them_itself():
    schema = CommandEnvelope.model_json_schema()
    # an action's own arguments (its registered model) and settings (the agent's list of changeable ones)
    assert sorted(set(free_strings(schema, schema["$defs"]))) == ["ActionRequest.args", "ConfigPatch.changes"]


def test_an_acknowledgement_has_a_state_or_a_reason():
    CommandAck(command_id="c", accepted=True, state=CommandState.QUEUED)
    CommandAck(command_id="c", accepted=False, reason=RejectReason.QUEUE_FULL)
    for wrong in (
        {"accepted": True},
        {"accepted": False},
        {"accepted": True, "state": "queued", "reason": "queue_full"},
        {"accepted": False, "state": "queued", "reason": "queue_full"},
    ):
        with pytest.raises(ValidationError):
            CommandAck.model_validate({"command_id": "c", **wrong})


def test_an_outcome_travels_as_an_event():
    status = CommandStatus(
        command_id="c",
        kind="record",
        state=CommandState.FINISHED,
        result=RecordResult(path="debug/x"),
        submitted_at=NOW,
    )
    sent = EventEnvelope(stream_id="s", seq=1, event=CommandEnded(ts=NOW, command=status))
    assert EventEnvelope.model_validate_json(sent.model_dump_json()) == sent


def test_every_change_goes_through_the_one_command_route():
    assert [route.path for route in AGENT_API_V1 if route.method == "POST"] == ["/v1/commands"]
    assert {route.method for route in AGENT_API_V1} == {"GET", "POST", "WS"}


def test_a_request_field_with_a_default_is_optional_in_the_document():
    schemas: Any = build_openapi()["components"]
    assert schemas["schemas"]["CommandEnvelope"]["required"] == ["command_id", "idempotency_key", "command"]
    assert "timeout_s" not in schemas["schemas"]["ActionRequest"]["required"]


def test_the_deploy_tools_stamp_is_read_as_it_is_written():
    # the fields of Repair-GuestOffline.ps1 (Write-BuildStamp), with .NET's seven decimals
    written = {
        "version": "1.37.0",
        "commit": "7e2df198",
        "branch": "develop",
        "dirty": False,
        "deployed_at": "2026-12-22T07:55:01.1234567Z",
        "lock_sha256": "0" * 64,
        "files": ["src/modules/notifier.py"],
        "folders": [],
        "wheels": ["maple_solver-0.1.0-py3-none-any.whl"],
        "restored": "",
    }
    stamp = BuildStamp.model_validate_json(json.dumps(written))
    assert stamp.wheels == ("maple_solver-0.1.0-py3-none-any.whl",)
    assert stamp.deployed_at is not None
