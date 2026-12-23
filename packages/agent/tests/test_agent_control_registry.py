"""What may be registered as a command, and what is refused before it is queued."""

from collections.abc import Callable
from enum import Enum, StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import pytest
from maple_agent.control import (
    Action,
    CommandContext,
    CommandHandler,
    CommandRefusedError,
    CommandRegistry,
    Done,
    RegistrationError,
)
from maple_contracts.api.v1 import (
    ActionRequest,
    BotCommand,
    BotRequest,
    ConfigPatch,
    InputSelfTestRequest,
    RecordRequest,
    RejectReason,
)
from maple_contracts.common import Contract, Identifier, OpenEnum
from maple_core.timing import NEVER, Deadline
from pydantic import BeforeValidator, ConfigDict, Field, WithJsonSchema

CONTEXT = CommandContext("c", Deadline.after(1.0), NEVER)


class Side(StrEnum):
    LEFT = "left"
    RIGHT = "right"


class ChannelArguments(Contract):
    channel: Annotated[int, Field(ge=1, le=40)]
    side: Side = Side.LEFT
    town: Identifier | None = None
    mode: Literal["fast", "slow"] = "fast"
    wait_s: Annotated[float, Field(ge=0, le=60)] = 0.0
    force: bool = False


class Open(OpenEnum):
    A = "a"
    UNKNOWN = "unknown"


class Tree(Contract):
    left: "Tree | None" = None


class Renamed(Contract):
    channel: Annotated[int, Field(ge=1, le=40, alias="x" * 100)]


class NoArguments(Contract):
    pass


def ignore(_arguments: Any, _context: CommandContext) -> None:
    return None


def test_an_action_runs_with_its_validated_arguments():
    seen: list[ChannelArguments] = []

    def change(arguments: ChannelArguments, _context: CommandContext) -> Done:
        seen.append(arguments)
        return Done(detail="there")

    registry = CommandRegistry(actions=[Action("change_channel", ChannelArguments, change)])
    prepared = registry.prepare(ActionRequest(name="change_channel", args={"channel": 7}, timeout_s=9))
    assert (prepared.run(CONTEXT), prepared.timeout_s) == (Done(detail="there"), 9)
    assert seen == [ChannelArguments(channel=7)]
    assert registry.actions == ("change_channel",)


def model(annotation: Any) -> type[Contract]:
    return type("Arguments", (Contract,), {"__annotations__": {"value": annotation}, "__module__": __name__})


@pytest.mark.parametrize(
    "annotation",
    [
        str,
        Annotated[str, Field(max_length=20)],
        Annotated[str, Field(pattern=r"^.*$", max_length=64)],
        str | None,
        Path,
        bytes,
        object,
        Any,
        dict[str, int],
        list[str],
        list[int],
        Callable[[], None],
        ChannelArguments,
        int,
        float,
        Annotated[int, Field(ge=0)],
        Annotated[float, Field(ge=0, le=float("inf"))],
        Annotated[int, Field(ge=0, le=9, strict=False)],
        Annotated[str, WithJsonSchema({"type": "boolean"})],
        Annotated[bool, WithJsonSchema({"type": "boolean"})],
        Annotated[bool, BeforeValidator(bool)],
        Annotated[Identifier, Field(max_length=500)],
        Annotated[str, Field(json_schema_extra={"enum": ["a"]})],
        Literal[b"x"],
        Enum("Empty", {"HERE": Path()}),
        Open,
        "NoSuchType",
        Union[int, str],  # noqa: UP007 (the old spelling is read too)
    ],
)
def test_an_argument_that_could_hold_a_command_line_a_path_or_code_cannot_be_registered(annotation: Any):
    with pytest.raises(RegistrationError):
        CommandRegistry(actions=[Action("x", model(annotation), ignore)])


@pytest.mark.parametrize(
    "arguments", [Tree, Renamed, int, None, type("Long", (Contract,), {"__annotations__": {"x" * 65: bool}})]
)
def test_whatever_is_wrong_with_a_model_is_a_registration_error(arguments: Any):
    with pytest.raises(RegistrationError):
        CommandRegistry(actions=[Action("x", arguments, ignore)])


def test_an_action_must_refuse_arguments_it_does_not_know():
    class Loose(Contract):
        model_config = ConfigDict(extra="allow")

    with pytest.raises(RegistrationError, match="refuses unknown"):
        CommandRegistry(actions=[Action("x", Loose, ignore)])


@pytest.mark.parametrize("name", ["", "../x", "rm -rf", "a.b", "x" * 65])
def test_an_action_name_is_an_identifier(name: str):
    with pytest.raises(RegistrationError):
        CommandRegistry(actions=[Action(name, NoArguments, ignore)])


def test_two_of_the_same_cannot_be_registered():
    action = Action("x", NoArguments, ignore)
    with pytest.raises(RegistrationError):
        CommandRegistry(actions=[action, action])
    handler = CommandHandler(BotRequest, ignore)
    with pytest.raises(RegistrationError):
        CommandRegistry(handlers=[handler, handler])


@pytest.mark.parametrize("kind", [ActionRequest, NoArguments])
def test_only_the_contracts_own_kinds_take_a_handler(kind: type[Contract]):
    with pytest.raises(RegistrationError):
        CommandRegistry(handlers=[CommandHandler(kind, ignore)])


def refusal(registry: CommandRegistry, command: Any) -> tuple[RejectReason, str]:
    with pytest.raises(CommandRefusedError) as caught:
        registry.prepare(command)
    return caught.value.reason, str(caught.value)


@pytest.mark.parametrize(
    "command",
    [BotRequest(command=BotCommand.START), ConfigPatch(changes={"a": 1}), InputSelfTestRequest(), RecordRequest()],
)
def test_an_agent_takes_no_kind_it_has_no_handler_for(command: Any):
    assert refusal(CommandRegistry(), command)[0] is RejectReason.UNSUPPORTED_KIND


def test_an_action_nobody_registered_is_unknown():
    assert refusal(CommandRegistry(), ActionRequest(name="nothing"))[0] is RejectReason.UNKNOWN_ACTION


CHANNELS = CommandRegistry(actions=[Action("x", ChannelArguments, ignore)])


@pytest.mark.parametrize(
    "arguments",
    [
        {"channel": "7"},
        {"channel": True},
        {"channel": 7.0},
        {"channel": 41},
        {"channel": 7, "force": 1},
        {"channel": 7, "wait_s": float("nan")},
        {"channel": 7, "wait_s": float("inf")},
        {"channel": 7, "side": "up"},
        {"channel": 7, "extra": 1},
        {"channel": object()},
        {},
    ],
)
def test_arguments_are_read_strictly(arguments: dict[str, object]):
    assert refusal(CHANNELS, ActionRequest(name="x", args=arguments))[0] is RejectReason.INVALID_ARGUMENTS


def test_bad_arguments_are_refused_without_repeating_them():
    detail = refusal(CHANNELS, ActionRequest(name="x", args={"channel": "hunter2", "town": "C:/x"}))[1]
    assert "channel" in detail
    assert "town" in detail
    assert "hunter2" not in detail


def test_a_long_list_of_problems_is_cut():
    detail = refusal(CHANNELS, ActionRequest(name="x", args={f"n{n}" + "x" * 60: 1 for n in range(32)}))[1]
    assert detail.endswith("and 28 more")
    assert len(detail) < 700


def test_two_commands_are_the_same_when_what_was_checked_is():
    def fingerprint(**args: object) -> str:
        return CHANNELS.prepare(ActionRequest(name="x", args=args)).fingerprint

    assert fingerprint(channel=1) == fingerprint(mode="fast", channel=1)  # a default, spelled out
    assert fingerprint(channel=1, wait_s=2) == fingerprint(channel=1, wait_s=2.0)
    assert fingerprint(channel=1) != fingerprint(channel=2)


def settings_registry() -> CommandRegistry:
    kinds = {"solver.names": bool, "solver.tries": Annotated[int, Field(ge=1, le=5)], "map": Identifier | None}
    seen: list[ConfigPatch] = []

    def change(patch: ConfigPatch, _context: CommandContext) -> Done:
        seen.append(patch)
        return Done(detail=patch.model_dump_json())

    return CommandRegistry(handlers=[CommandHandler(ConfigPatch, change)], settings=kinds)


def test_settings_on_the_list_can_be_changed_to_values_of_their_type():
    changes: Any = {"solver.tries": 2, "solver.names": False, "map": None}
    prepared = settings_registry().prepare(ConfigPatch(changes=changes))
    changes["solver.tries"] = 500  # the caller's own dict: the command has its own
    done = prepared.run(CONTEXT)
    assert done == Done(
        detail='{"kind":"config","changes":{"map":null,"solver.names":false,"solver.tries":2},"persist":true}'
    )


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"solver.names": False, "api.bind_host": "0.0.0.0"}, RejectReason.SETTING_NOT_CHANGEABLE),
        ({"solver.names": "false"}, RejectReason.INVALID_ARGUMENTS),
        ({"solver.names": 0}, RejectReason.INVALID_ARGUMENTS),
        ({"solver.tries": 6}, RejectReason.INVALID_ARGUMENTS),
        ({"solver.tries": True}, RejectReason.INVALID_ARGUMENTS),
        ({"map": "C:/x"}, RejectReason.INVALID_ARGUMENTS),
    ],
)
def test_a_setting_off_the_list_or_a_value_of_another_type_is_refused(changes: Any, reason: RejectReason):
    assert refusal(settings_registry(), ConfigPatch(changes=changes))[0] is reason


def test_true_and_one_are_different_values():
    either = CommandRegistry(
        handlers=[CommandHandler(ConfigPatch, ignore)], settings={"a": bool | Annotated[int, Field(ge=0, le=1)]}
    )
    prints = {either.prepare(ConfigPatch(changes={"a": value})).fingerprint for value in (True, 1)}
    assert len(prints) == 2


@pytest.mark.parametrize("annotation", [str, Path, list[bool], int, Any, Annotated[str, Field(max_length=9)], "x"])
def test_a_setting_that_could_hold_free_text_cannot_be_registered(annotation: Any):
    with pytest.raises(RegistrationError):
        CommandRegistry(settings={"a.b": annotation})


@pytest.mark.parametrize("path", ["", "../x", "a._b", "A.b"])
def test_a_setting_has_a_proper_path(path: str):
    with pytest.raises(RegistrationError):
        CommandRegistry(settings={path: bool})


def test_a_check_of_a_handler_or_an_action_can_refuse():
    def check(_command: Any) -> None:
        raise CommandRefusedError("not now")

    registry = CommandRegistry(
        handlers=[CommandHandler(BotRequest, ignore, check)], actions=[Action("x", NoArguments, ignore, check)]
    )
    for command in (BotRequest(command=BotCommand.START), ActionRequest(name="x")):
        with pytest.raises(CommandRefusedError, match="not now") as caught:
            registry.prepare(command).check()
        assert caught.value.reason is RejectReason.REFUSED
