"""What the agent can be told to do: a fixed set of typed handlers and named actions.

A ``CommandRegistry`` is complete when it is built and cannot change afterwards, so any
thread may read it. ``prepare`` runs on the submitting thread: it refuses what is unknown
or invalid before anything is queued.

Nothing that could carry a shell command, a file path or code can be registered: an
action's arguments are numbers, booleans, fixed choices and ``Identifier`` names, and that
is checked against the JSON schema of its argument model (ADR-0007).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar, cast

from maple_contracts.api.v1 import (
    ActionRequest,
    BotRequest,
    Command,
    CommandResult,
    ConfigPatch,
    InputSelfTestRequest,
    RecordRequest,
    RejectReason,
)
from maple_contracts.common import IDENTIFIER_MAX_LENGTH, IDENTIFIER_PATTERN, Contract
from maple_core.errors import MapleError
from maple_core.timing import AbortToken, Deadline
from pydantic import ValidationError
from pydantic.errors import PydanticInvalidForJsonSchema

DEFAULT_TIMEOUT_S = 120.0  # for the kinds that carry no timeout of their own
HANDLED_KINDS = (BotRequest, ConfigPatch, InputSelfTestRequest, RecordRequest)
PLAIN_TYPES = frozenset({"boolean", "integer", "number", "null"})

C = TypeVar("C", bound=Contract)


class RegistrationError(MapleError):
    """A handler or an action that may not be registered. A programming error, raised at start."""


class CommandRefusedError(MapleError):
    """A command that is not accepted: raised before it is queued, by the registry or a handler's check."""

    def __init__(self, detail: str, reason: RejectReason = RejectReason.INVALID_ARGUMENTS) -> None:
        super().__init__(detail)
        self.reason = reason


class CommandFailedError(MapleError):
    """Raised by a handler that gives up; the message becomes the command's ``detail``."""


@dataclass(frozen=True, slots=True)
class CommandContext:
    """What a running handler must respect: its deadline and the bot thread's abort token."""

    command_id: str
    deadline: Deadline
    abort: AbortToken


@dataclass(frozen=True, slots=True)
class Done:
    """What a handler may say about its success."""

    detail: str | None = None
    result: CommandResult | None = None


Run = Callable[[CommandContext], Done | None]


@dataclass(frozen=True, slots=True)
class CommandHandler(Generic[C]):
    """Runs one kind of command. ``run`` is called on the bot thread, ``check`` on the submitting one.

    ``check`` raises ``CommandRefusedError``; it must be quick and must not touch bot state.
    """

    command: type[C]
    run: Callable[[C, CommandContext], Done | None]
    check: Callable[[C], None] | None = None


@dataclass(frozen=True, slots=True)
class Action(Generic[C]):
    """A named action: ``run`` is called on the bot thread with its validated ``arguments``."""

    name: str
    arguments: type[C]
    run: Callable[[C, CommandContext], Done | None]


@dataclass(frozen=True, slots=True)
class Prepared:
    """A command that passed every check, ready for the bot thread."""

    run: Run
    timeout_s: float = DEFAULT_TIMEOUT_S


class CommandRegistry:
    """The handlers and actions of one agent, fixed when it is built."""

    def __init__(
        self,
        handlers: Iterable[CommandHandler[Any]] = (),
        actions: Iterable[Action[Any]] = (),
        changeable_settings: frozenset[str] = frozenset(),
    ) -> None:
        self._handlers: dict[type[Contract], CommandHandler[Any]] = {}
        self._actions: dict[str, Action[Any]] = {}
        self._changeable = changeable_settings
        for handler in handlers:
            self._add_handler(handler)
        for action in actions:
            self._add_action(action)

    @property
    def actions(self) -> tuple[str, ...]:
        """Names of the registered actions, sorted."""
        return tuple(sorted(self._actions))

    def prepare(self, command: Command) -> Prepared:
        """``command`` with its handler, or ``CommandRefusedError``. Safe on any thread."""
        if isinstance(command, ActionRequest):
            return self._prepare_action(command)
        handler = self._handlers.get(type(command))
        if handler is None:
            raise CommandRefusedError(f"this agent takes no {command.kind!r} command", RejectReason.UNKNOWN_COMMAND)
        if isinstance(command, ConfigPatch):
            self._check_settings(command)
        if handler.check is not None:
            handler.check(command)
        return Prepared(lambda context: handler.run(command, context))

    def _prepare_action(self, request: ActionRequest) -> Prepared:
        action = self._actions.get(request.name)
        if action is None:
            raise CommandRefusedError(f"no action named {request.name!r}", RejectReason.UNKNOWN_COMMAND)
        try:
            arguments = action.arguments.model_validate(request.args)
        except ValidationError as exc:
            raise CommandRefusedError(_problems(exc)) from exc
        return Prepared(lambda context: action.run(arguments, context), request.timeout_s)

    def _check_settings(self, patch: ConfigPatch) -> None:
        fixed = sorted(patch.changes.keys() - self._changeable)
        if fixed:
            raise CommandRefusedError(f"not changeable by command: {', '.join(fixed)}")

    def _add_handler(self, handler: CommandHandler[Any]) -> None:
        if handler.command not in HANDLED_KINDS:
            raise RegistrationError(f"{handler.command.__name__} is not a command kind that takes a handler")
        if handler.command in self._handlers:
            raise RegistrationError(f"two handlers for {handler.command.__name__}")
        self._handlers[handler.command] = handler

    def _add_action(self, action: Action[Any]) -> None:
        try:
            ActionRequest(name=action.name)
        except ValidationError as exc:
            raise RegistrationError(f"{action.name!r} cannot be an action's name") from exc
        if action.name in self._actions:
            raise RegistrationError(f"two actions named {action.name!r}")
        problem = argument_problem(action.arguments)
        if problem is not None:
            raise RegistrationError(f"action {action.name!r}: {problem}")
        self._actions[action.name] = action


def argument_problem(model: type[Contract]) -> str | None:
    """Why ``model`` may not describe an action's arguments, or None when it may."""
    try:
        schema = model.model_json_schema()
    except PydanticInvalidForJsonSchema:
        return "an argument cannot be written as JSON"
    if schema.get("additionalProperties") is not False:
        return "unknown arguments must be refused (extra='forbid')"
    definitions = cast("Mapping[str, Mapping[str, Any]]", schema.get("$defs", {}))
    fields = cast("Mapping[str, Mapping[str, Any]]", schema.get("properties", {}))
    for name, field in fields.items():
        if not _is_plain(field, definitions):
            return f"argument {name!r} must be a number, a boolean, a fixed choice or an Identifier"
    return None


def _is_plain(node: Mapping[str, Any], definitions: Mapping[str, Mapping[str, Any]]) -> bool:
    """True when the values ``node`` describes cannot hold free text, a path or a structure."""
    if "$ref" in node:
        return _is_plain(definitions[str(node["$ref"]).rsplit("/", 1)[-1]], definitions)
    if "anyOf" in node:
        return all(_is_plain(option, definitions) for option in node["anyOf"])
    if "enum" in node or "const" in node or node.get("type") in PLAIN_TYPES:
        return True
    return node.get("pattern") == IDENTIFIER_PATTERN and node.get("maxLength", 0) == IDENTIFIER_MAX_LENGTH


def _problems(exc: ValidationError) -> str:
    """What is wrong with the arguments, without repeating the values that were sent."""
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    return "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in errors)
