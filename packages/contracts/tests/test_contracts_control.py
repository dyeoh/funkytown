"""The command side of the agent API: the envelope, its acknowledgement and what no command may carry."""

import json
import math
from datetime import UTC, datetime
from typing import Any

import pytest
from maple_contracts.api.v1 import (
    AGENT_API_V1,
    PATH_PARAMETERS,
    ActionRequest,
    BotCommand,
    BotRequest,
    CommandAck,
    CommandEnded,
    CommandEnvelope,
    CommandKind,
    CommandStatus,
    ConfigPatch,
    EventEnvelope,
    RecordingEnded,
    RecordRequest,
    RecordResult,
)
from maple_contracts.common import IDENTIFIER_PATTERN, BuildStamp
from maple_contracts.openapi import build_openapi
from pydantic import TypeAdapter, ValidationError

NOW = datetime(2026, 12, 23, tzinfo=UTC)
KINDS = {"bot", "action", "config", "input_selftest", "record"}


def envelope(command: object) -> dict[str, object]:
    return {"command_id": "c1", "idempotency_key": "k1", "command": command}


def test_the_command_kinds_are_exactly_these():
    # A new kind is a decision about what a machine may be told to do (ADR-0007): change this list on purpose.
    mapping = CommandEnvelope.model_json_schema()["properties"]["command"]["discriminator"]["mapping"]
    assert set(mapping) == KINDS == {kind.value for kind in CommandKind if kind is not CommandKind.UNKNOWN}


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
        {"kind": "action", "name": "x", "args": {"a b": 1}},
        {"kind": "bot", "command": "start", "new": 1},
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


ACCEPTED = {"command_id": "c", "accepted": True, "state": "queued", "expires_at": NOW}
REJECTED = {"command_id": "c", "accepted": False, "reason": "queue_full"}


@pytest.mark.parametrize("ack", [ACCEPTED, {**ACCEPTED, "duplicate": True}, REJECTED])
def test_an_acknowledgement_is_an_acceptance_or_a_rejection(ack: dict[str, object]):
    CommandAck.model_validate(ack)


@pytest.mark.parametrize(
    "ack",
    [
        {**ACCEPTED, "state": None},
        {**ACCEPTED, "expires_at": None},
        {**ACCEPTED, "reason": "queue_full"},
        {**REJECTED, "reason": None},
        {**REJECTED, "state": "queued"},
        {**REJECTED, "expires_at": NOW},
        {**REJECTED, "duplicate": True},
    ],
)
def test_an_acknowledgement_is_never_half_of_each(ack: dict[str, object]):
    with pytest.raises(ValidationError):
        CommandAck.model_validate(ack)


BASE = {
    "stream_id": "s",
    "command_id": "c",
    "idempotency_key": "k",
    "kind": "record",
    "submitted_at": NOW,
    "expires_at": NOW,
}
RAN = {"started_at": NOW, "ended_at": NOW, "duration_s": 0.0}
RESULT = {"kind": "record", "path": "debug/x"}
STATES: dict[str, dict[str, object]] = {
    "queued": {},
    "running": {"started_at": NOW},
    "finished": {**RAN, "result": RESULT},
    "failed": {**RAN, "reason": "timed_out"},
    "expired": {"ended_at": NOW},
}
FIELDS: dict[str, object] = {**RAN, "result": RESULT, "reason": "error"}


@pytest.mark.parametrize("state", STATES)
def test_a_status_has_the_fields_of_its_state_and_no_others(state: str):
    right = {**BASE, "state": state, **STATES[state]}
    CommandStatus.model_validate(right)
    for name, value in FIELDS.items():
        if name not in STATES[state]:
            with pytest.raises(ValidationError):
                CommandStatus.model_validate({**right, name: value})
        elif name != "result":  # an action has none
            with pytest.raises(ValidationError):
                CommandStatus.model_validate({**right, name: None})


def test_an_outcome_travels_as_an_event():
    status = CommandStatus.model_validate({**BASE, "state": "finished", **STATES["finished"]})
    assert isinstance(status.result, RecordResult)
    sent = EventEnvelope(stream_id="s", seq=1, event=CommandEnded(ts=NOW, command=status))
    assert EventEnvelope.model_validate_json(sent.model_dump_json()) == sent


def test_a_recordings_end_names_its_folder():
    RecordingEnded(ts=NOW, command_id="c", ok=False, detail="disk full")
    with pytest.raises(ValidationError):
        RecordingEnded(ts=NOW, command_id="c", ok=True)


@pytest.mark.parametrize("label", ["CON", "nul", "Com1", "LPT9"])
def test_a_label_is_not_a_windows_device(label: str):
    with pytest.raises(ValidationError):
        RecordRequest(label=label)
    RecordRequest(label=f"{label}x")


@pytest.mark.parametrize("path", ["_secret", "api._host", "api..host", "Api.host", "api.host."])
def test_a_setting_path_has_plain_public_parts(path: str):
    with pytest.raises(ValidationError):
        ConfigPatch(changes={path: 1})


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_no_number_of_a_request_is_infinite_or_not_a_number(bad: float):
    attempts = (
        lambda: ActionRequest(name="x", timeout_s=bad),
        lambda: RecordRequest(seconds_before=bad),
        lambda: RecordRequest(seconds_after=bad),
        lambda: ConfigPatch(changes={"a": bad}),
        lambda: CommandEnvelope(command_id="c", idempotency_key="k", command=RecordRequest(), expires_in_s=bad),
    )
    for attempt in attempts:
        with pytest.raises(ValidationError):
            attempt()


def test_the_document_names_the_answers_and_the_path_parameters():
    paths: Any = build_openapi()["paths"]
    lookup = paths["/v1/commands/{command_id}"]["get"]
    assert {"200", "401", "404", "default"} == set(lookup["responses"])
    assert lookup["parameters"][0]["schema"]["pattern"] == IDENTIFIER_PATTERN
    assert "401" not in paths["/v1/health"]["get"]["responses"]
    parameters = paths["/v1/debug/files/{root}/{folder}/{name}"]["get"]["parameters"]
    assert [parameter["name"] for parameter in parameters] == ["root", "folder", "name"]


@pytest.mark.parametrize("name", ["", ".", "..", ".env", "a/b", "a\\b", "c:x", "x\n"])
def test_a_file_name_is_one_harmless_path_segment(name: str):
    names: TypeAdapter[str] = TypeAdapter(PATH_PARAMETERS["name"])
    names.validate_python("20261209_101500123_x-1.png")
    with pytest.raises(ValidationError):
        names.validate_python(name)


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
