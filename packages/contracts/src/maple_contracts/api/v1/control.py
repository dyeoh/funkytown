"""Write-side models: the command envelope, the typed commands, their acknowledgement and outcome.

Every change to a running agent is one ``CommandEnvelope`` sent to ``POST /v1/commands``
(ADR-0007). It is acknowledged at once, queued to the bot thread, and its outcome is read
from ``GET /v1/commands/{command_id}`` or from the ``command_ended`` event. No command
carries a shell command, a file path, code or a secret.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from ...common import Contract, Identifier

SettingPath = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$", max_length=128)]
SettingValue = (
    bool | int | Annotated[float, Field(allow_inf_nan=False)] | Annotated[str, StringConstraints(max_length=256)] | None
)


# --- the commands ---------------------------------------------------------------------


class BotCommand(StrEnum):
    """What ``BotRequest`` asks of the bot as a whole."""

    START = "start"
    STOP = "stop"
    PAUSE = "pause"
    RESUME = "resume"
    RELOAD = "reload"  # re-read routine/command book/resources
    RESTART = "restart"  # restart the agent process


class BotRequest(Contract):
    """Start, stop, pause, resume, reload or restart."""

    kind: Literal["bot"] = "bot"
    command: BotCommand


class ActionRequest(Contract):
    """Run a named action the agent has registered.

    Examples: ``swap_character``, ``change_channel``, ``go_to_town``,
    ``open_cash_shop``. Arguments are validated by the action itself.
    """

    kind: Literal["action"] = "action"
    name: Identifier
    args: Annotated[dict[str, object], Field(max_length=32)] = {}
    timeout_s: Annotated[float, Field(gt=0, le=600)] = 120.0


class ConfigPatch(Contract):
    """Change settings by dotted path, for the settings the agent allows to be changed this way.

    Never a secret: those are entered on the machine itself (ADR-0006).
    """

    kind: Literal["config"] = "config"
    changes: Annotated[dict[SettingPath, SettingValue], Field(min_length=1, max_length=64)]
    persist: bool = True


class InputSelfTestRequest(Contract):
    """Run the input device auto-detection again. It moves the cursor, so it is the bot thread's to run."""

    kind: Literal["input_selftest"] = "input_selftest"


class RecordRequest(Contract):
    """Dump the recorder's ring buffer to a frame folder, and optionally keep recording."""

    kind: Literal["record"] = "record"
    seconds_before: Annotated[float, Field(ge=0, le=60)] = 20.0
    seconds_after: Annotated[float, Field(ge=0, le=300)] = 0.0
    label: Identifier | None = None


Command = Annotated[
    BotRequest | ActionRequest | ConfigPatch | InputSelfTestRequest | RecordRequest,
    Field(discriminator="kind"),
]
CommandKind = Literal["bot", "action", "config", "input_selftest", "record"]


class CommandEnvelope(Contract):
    """``POST /v1/commands``: one command, with the sender's names for it.

    ``command_id`` names this command; the sender makes it, so it can match events and look
    the command up even when the acknowledgement was lost. ``idempotency_key`` names what the
    sender wants done: a retry repeats the key (with the same or a new id) and gets the first
    command back. A UUID is a good value for both.
    """

    command_id: Identifier
    idempotency_key: Identifier
    command: Command
    expires_in_s: Annotated[float, Field(gt=0, le=600)] = 60.0  # not started by then: it never runs


# --- the acknowledgement ----------------------------------------------------------------


class CommandState(StrEnum):
    """Life of an accepted command: queued, then running, then one of the three ends.

    A queued command that waits too long goes straight to ``EXPIRED``.
    """

    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    EXPIRED = "expired"


class RejectReason(StrEnum):
    """Why a command was not accepted."""

    QUEUE_FULL = "queue_full"
    UNKNOWN_COMMAND = "unknown_command"  # this agent has no such action, or does not take this kind
    INVALID_ARGUMENTS = "invalid_arguments"
    ID_IN_USE = "id_in_use"  # the id belongs to a command with another idempotency key
    KEY_REUSED = "key_reused"  # the idempotency key belongs to a different command


class CommandAck(Contract):
    """The answer to an envelope: accepted and queued, or rejected with a reason and forgotten."""

    command_id: Identifier  # for a repeated idempotency key: the first command's id
    accepted: bool
    duplicate: bool = False  # the key was known: nothing new was queued
    state: CommandState | None = None  # None when rejected
    reason: RejectReason | None = None  # None when accepted
    detail: str | None = None

    @model_validator(mode="after")
    def _state_or_reason(self) -> CommandAck:
        if self.accepted != (self.state is not None) or self.accepted != (self.reason is None):
            raise ValueError("an accepted command has a state, a rejected one a reason")
        return self


# --- the outcome --------------------------------------------------------------------------


class FailureReason(StrEnum):
    """Why a command that was started did not finish."""

    FAILED = "failed"  # its handler gave up; ``detail`` says why
    TIMED_OUT = "timed_out"
    PREEMPTED = "preempted"  # something critical, such as a lie detector, took the bot thread
    ERROR = "error"  # an unexpected error; the log has it


class InputSelfTestResult(Contract):
    """Outcome of ``InputSelfTestRequest``."""

    kind: Literal["input_selftest"] = "input_selftest"
    backend: str
    keyboard_id: int | None = None
    keyboard_hwid: str | None = None
    mouse_id: int | None = None
    mouse_hwid: str | None = None
    ok: bool
    detail: str | None = None


class RecordResult(Contract):
    """Outcome of ``RecordRequest``: the recorder has taken it over.

    The bot thread does not wait for the recording. Its folder is listed by
    ``/v1/debug/files`` once it is complete.
    """

    kind: Literal["record"] = "record"
    path: str  # ``<root>/<folder>``, as ``/v1/debug/files`` names it
    frames: int | None = None  # None while it is still being written
    seconds: float | None = None


CommandResult = Annotated[InputSelfTestResult | RecordResult, Field(discriminator="kind")]


class CommandStatus(Contract):
    """``GET /v1/commands/{command_id}``: where a command is in its life, kept for a while after its end."""

    command_id: Identifier
    kind: CommandKind
    name: str | None = None  # the action's name or the bot command
    state: CommandState
    reason: FailureReason | None = None  # set when ``FAILED``
    detail: str | None = None
    result: CommandResult | None = None
    submitted_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_s: float | None = None  # from start to end
