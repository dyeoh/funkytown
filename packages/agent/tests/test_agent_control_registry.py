"""What may be registered as a command, and what is refused before it is queued."""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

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
from maple_contracts.common import Contract, Identifier
from maple_core.timing import NEVER, Deadline
from pydantic import ConfigDict, Field

CONTEXT = CommandContext("c", Deadline.after(1.0), NEVER)


class Side(StrEnum):
    LEFT = "left"
    RIGHT = "right"


class ChannelArguments(Contract):
    channel: Annotated[int, Field(ge=1, le=40)]
    side: Side = Side.LEFT
    town: Identifier | None = None
    mode: Literal["fast", "slow"] = "fast"
    wait_s: float = 0.0
    force: bool = False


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
    ],
)
def test_an_argument_that_could_hold_a_command_line_a_path_or_code_cannot_be_registered(annotation: Any):
    with pytest.raises(RegistrationError):
        CommandRegistry(actions=[Action("x", model(annotation), ignore)])


def test_an_action_must_refuse_arguments_it_does_not_know():
    class Loose(Contract):
        model_config = ConfigDict(extra="allow")

    with pytest.raises(RegistrationError, match="unknown arguments"):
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
    [
        ActionRequest(name="nothing"),
        BotRequest(command=BotCommand.START),
        ConfigPatch(changes={"a": 1}),
        InputSelfTestRequest(),
        RecordRequest(),
    ],
)
def test_an_agent_takes_nothing_it_has_no_handler_for(command: Any):
    assert refusal(CommandRegistry(), command)[0] is RejectReason.UNKNOWN_COMMAND


def test_bad_arguments_are_refused_without_repeating_them():
    registry = CommandRegistry(actions=[Action("x", ChannelArguments, ignore)])
    reason, detail = refusal(registry, ActionRequest(name="x", args={"channel": "hunter2", "town": "C:/x"}))
    assert reason is RejectReason.INVALID_ARGUMENTS
    assert "channel" in detail
    assert "town" in detail
    assert "hunter2" not in detail


def test_only_settings_on_the_agents_list_can_be_changed():
    handler = CommandHandler(ConfigPatch, ignore)
    registry = CommandRegistry(handlers=[handler], changeable_settings=frozenset({"solver.names"}))
    assert registry.prepare(ConfigPatch(changes={"solver.names": False})).run(CONTEXT) is None
    reason, detail = refusal(registry, ConfigPatch(changes={"solver.names": False, "api.bind_host": "0.0.0.0"}))
    assert (reason, detail) == (RejectReason.INVALID_ARGUMENTS, "not changeable by command: api.bind_host")


def test_a_handlers_own_check_can_refuse():
    def check(request: BotRequest) -> None:
        if request.command is BotCommand.RESTART:
            raise CommandRefusedError("not now")

    registry = CommandRegistry(handlers=[CommandHandler(BotRequest, ignore, check)])
    registry.prepare(BotRequest(command=BotCommand.START))
    assert refusal(registry, BotRequest(command=BotCommand.RESTART))[1] == "not now"
