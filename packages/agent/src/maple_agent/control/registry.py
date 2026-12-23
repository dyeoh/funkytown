"""What the agent can be told to do: a fixed set of typed handlers, named actions and settings.

A ``CommandRegistry`` is complete when it is built and cannot change afterwards, so any
thread may read it. ``prepare`` runs on the submitting thread: it refuses what is unknown
or invalid before anything is queued, and what it returns shares nothing that can change
with what the caller sent.

An action's arguments and a setting's value have plain types only (``plain``), so neither
can carry a shell command, a file path or code (ADR-0007). What a handler then does with a
harmless name is for review.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from maple_contracts.api.v1 import (
    ActionRequest,
    BotRequest,
    Command,
    CommandKind,
    CommandResult,
    ConfigPatch,
    InputSelfTestRequest,
    RecordRequest,
    RejectReason,
)
from maple_contracts.common import IDENTIFIER_MAX_LENGTH, Contract
from maple_core.errors import MapleError
from maple_core.timing import AbortToken, Deadline
from pydantic import TypeAdapter, ValidationError

from .plain import PLAIN_RULE, is_plain, model_problem, strict_json

DEFAULT_TIMEOUT_S = 120.0  # for the kinds that carry no timeout of their own
HANDLED_KINDS = (BotRequest, ConfigPatch, InputSelfTestRequest, RecordRequest)
PROBLEMS_SHOWN = 5

C = TypeVar("C", bound=Contract)


class RegistrationError(MapleError):
    """A handler, an action or a setting that may not be registered. A programming error, raised at start."""


class CommandRefusedError(MapleError):
    """A command that is not accepted: raised before it is queued, by the registry or by a ``check``."""

    def __init__(self, detail: str, reason: RejectReason = RejectReason.REFUSED) -> None:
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
    """A named action. ``run`` and ``check`` get its validated ``arguments``, as a ``CommandHandler``'s do."""

    name: str
    arguments: type[C]
    run: Callable[[C, CommandContext], Done | None]
    check: Callable[[C], None] | None = None


@dataclass(frozen=True, slots=True)
class Prepared:
    """A valid command, ready for the bot thread."""

    kind: CommandKind
    name: str | None  # the action's name or the bot command
    fingerprint: str  # equal for two commands that ask for the same, after validation and defaults
    run: Run
    check: Callable[[], None]
    timeout_s: float = DEFAULT_TIMEOUT_S


class CommandRegistry:
    """The handlers, actions and changeable settings of one agent, fixed when it is built.

    ``settings`` gives each setting that may be changed by a command its plain type, such as
    ``{"solver.names": bool}``. A setting that names a file, a program or an address does
    not belong there.
    """

    def __init__(
        self,
        handlers: Iterable[CommandHandler[Any]] = (),
        actions: Iterable[Action[Any]] = (),
        settings: Mapping[str, Any] | None = None,
    ) -> None:
        self._handlers: dict[type[Contract], CommandHandler[Any]] = {}
        self._actions: dict[str, Action[Any]] = {}
        self._settings: dict[str, TypeAdapter[Any]] = {}
        for handler in handlers:
            self._add_handler(handler)
        for action in actions:
            self._add_action(action)
        for path, annotation in (settings or {}).items():
            self._add_setting(path, annotation)

    @property
    def actions(self) -> tuple[str, ...]:
        """Names of the registered actions, sorted."""
        return tuple(sorted(self._actions))

    def prepare(self, command: Command) -> Prepared:
        """``command`` validated and bound to its handler, or ``CommandRefusedError``. Safe on any thread."""
        if isinstance(command, ActionRequest):
            return self._prepare_action(command)
        handler = self._handlers.get(type(command))
        if handler is None:
            raise CommandRefusedError(f"this agent takes no {command.kind!r} command", RejectReason.UNSUPPORTED_KIND)
        valid = self._valid_patch(command) if isinstance(command, ConfigPatch) else command
        return Prepared(
            kind=CommandKind(command.kind),
            name=command.command.value if isinstance(command, BotRequest) else None,
            fingerprint=valid.model_dump_json(),
            run=lambda context: handler.run(valid, context),
            check=lambda: handler.check(valid) if handler.check is not None else None,
        )

    def _prepare_action(self, request: ActionRequest) -> Prepared:
        action = self._actions.get(request.name)
        if action is None:
            raise CommandRefusedError(f"no action named {request.name!r}", RejectReason.UNKNOWN_ACTION)
        try:
            arguments = action.arguments.model_validate_json(strict_json(request.args), strict=True)
        except ValidationError as exc:
            raise CommandRefusedError(_problems(exc), RejectReason.INVALID_ARGUMENTS) from exc
        except ValueError as exc:
            raise CommandRefusedError(str(exc), RejectReason.INVALID_ARGUMENTS) from exc
        return Prepared(
            kind=CommandKind.ACTION,
            name=action.name,
            fingerprint=f"{action.name} {request.timeout_s} {arguments.model_dump_json()}",
            run=lambda context: action.run(arguments, context),
            check=lambda: action.check(arguments) if action.check is not None else None,
            timeout_s=request.timeout_s,
        )

    def _valid_patch(self, patch: ConfigPatch) -> ConfigPatch:
        """A patch of its own, with every value checked against its setting's type, in path order."""
        sent = dict(patch.changes)
        fixed = sorted(sent.keys() - self._settings.keys())
        if fixed:
            detail = f"not changeable by command: {', '.join(fixed)}"
            raise CommandRefusedError(detail, RejectReason.SETTING_NOT_CHANGEABLE)
        return ConfigPatch(
            changes={path: self._setting_value(path, sent[path]) for path in sorted(sent)}, persist=patch.persist
        )

    def _setting_value(self, path: str, value: object) -> Any:
        try:
            return self._settings[path].validate_json(strict_json(value), strict=True)
        except ValidationError as exc:
            raise CommandRefusedError(f"{path}: {_problems(exc)}", RejectReason.INVALID_ARGUMENTS) from exc
        except ValueError as exc:
            raise CommandRefusedError(f"{path}: {exc}", RejectReason.INVALID_ARGUMENTS) from exc

    def _add_handler(self, handler: CommandHandler[Any]) -> None:
        if handler.command not in HANDLED_KINDS:
            raise RegistrationError(f"{handler.command!r} is not a command kind that takes a handler")
        if handler.command in self._handlers:
            raise RegistrationError(f"two handlers for {handler.command.__name__}")
        self._handlers[handler.command] = handler

    def _add_action(self, action: Action[Any]) -> None:
        try:
            ActionRequest(name=action.name)
            problem = model_problem(action.arguments)
        except Exception as exc:
            raise RegistrationError(f"action {action.name!r} cannot be checked: {exc}") from exc
        if problem is not None:
            raise RegistrationError(f"action {action.name!r}: {problem}")
        if action.name in self._actions:
            raise RegistrationError(f"two actions named {action.name!r}")
        self._actions[action.name] = action

    def _add_setting(self, path: str, annotation: Any) -> None:
        try:
            ConfigPatch(changes={path: None})
            plain = is_plain(annotation)
            adapter = TypeAdapter[Any](annotation) if plain else None
        except Exception as exc:
            raise RegistrationError(f"setting {path!r} cannot be checked: {exc}") from exc
        if adapter is None:
            raise RegistrationError(f"setting {path!r} must be {PLAIN_RULE}")
        self._settings[path] = adapter


def _problems(exc: ValidationError) -> str:
    """What is wrong with the values, without repeating them."""
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    shown = [f"{_where(error['loc'])}{error['msg']}" for error in errors[:PROBLEMS_SHOWN]]
    if len(errors) > PROBLEMS_SHOWN:
        shown.append(f"and {len(errors) - PROBLEMS_SHOWN} more")
    return "; ".join(shown)


def _where(location: tuple[int | str, ...]) -> str:
    path = ".".join(str(part)[:IDENTIFIER_MAX_LENGTH] for part in location)
    return f"{path}: " if path else ""
