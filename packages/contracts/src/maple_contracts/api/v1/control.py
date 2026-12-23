"""Write-side models: the command envelope, the typed commands, their acknowledgement and outcome.

Every change to a running agent is one ``CommandEnvelope`` sent to ``POST /v1/commands``
(ADR-0007). It is acknowledged at once, queued to the bot thread, and its outcome is read
from ``GET /v1/commands/{command_id}`` or from the ``command_ended`` event. No command
carries a shell command, a file path, code or a secret.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints, field_validator, model_validator

from ...common import Contract, Identifier, NonNegFloat, NonNegInt, OpenEnum, Report

SettingPath = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9][a-z0-9_]*)*$", max_length=128)]
SettingValue = (
    bool | int | Annotated[float, Field(allow_inf_nan=False)] | Annotated[str, StringConstraints(max_length=256)] | None
)

DEVICE_NAMES = frozenset({"con", "prn", "aux", "nul", *(f"{port}{n}" for port in ("com", "lpt") for n in range(10))})
"""Names Windows keeps for devices: no file or folder can have one."""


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
    args: Annotated[dict[Identifier, object], Field(max_length=32)] = {}
    timeout_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 120.0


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
    seconds_before: Annotated[float, Field(ge=0, le=60, allow_inf_nan=False)] = 20.0
    seconds_after: Annotated[float, Field(ge=0, le=300, allow_inf_nan=False)] = 0.0
    label: Identifier | None = None  # becomes part of the folder's name

    @field_validator("label")
    @classmethod
    def _not_a_device(cls, value: str | None) -> str | None:
        if value is not None and value.lower() in DEVICE_NAMES:
            raise ValueError("a Windows device name")  # not which: an error may be sent or logged
        return value


Command = Annotated[
    BotRequest | ActionRequest | ConfigPatch | InputSelfTestRequest | RecordRequest,
    Field(discriminator="kind"),
]


class CommandKind(OpenEnum):
    """The kinds of ``Command``, as a ``CommandStatus`` names them."""

    BOT = "bot"
    ACTION = "action"
    CONFIG = "config"
    INPUT_SELFTEST = "input_selftest"
    RECORD = "record"
    UNKNOWN = "unknown"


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
    expires_in_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = (
        60.0  # not started by then: it never runs
    )


# --- the acknowledgement ----------------------------------------------------------------


class CommandState(OpenEnum):
    """Life of an accepted command: queued, then running, then one of the three ends.

    A queued command that waits too long goes straight to ``EXPIRED``.
    """

    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


class RejectReason(OpenEnum):
    """Why a command was not accepted."""

    QUEUE_FULL = "queue_full"
    UNSUPPORTED_KIND = "unsupported_kind"  # this agent does not take this kind of command
    UNKNOWN_ACTION = "unknown_action"
    INVALID_ARGUMENTS = "invalid_arguments"  # an action's argument or a setting's value
    SETTING_NOT_CHANGEABLE = "setting_not_changeable"
    REFUSED = "refused"  # valid, but its handler will not take it now; ``detail`` says why
    ID_IN_USE = "id_in_use"  # the id belongs to a command with another idempotency key
    KEY_REUSED = "key_reused"  # the idempotency key belongs to a different command
    AGENT_STOPPING = "agent_stopping"
    UNKNOWN = "unknown"


class CommandAck(Report):
    """The answer to an envelope: accepted and queued, or rejected with a reason and forgotten.

    For a repeated idempotency key it is the first command's: its id, its state now and its
    expiry, with ``duplicate`` set.
    """

    command_id: Identifier
    accepted: bool
    duplicate: bool = False  # the key was known: nothing new was queued
    state: CommandState | None = None  # None when rejected
    expires_at: AwareDatetime | None = None  # None when rejected
    reason: RejectReason | None = None  # None when accepted
    detail: str | None = None

    @model_validator(mode="after")
    def _accepted_or_rejected(self) -> CommandAck:
        filled = (self.state is not None, self.expires_at is not None, self.reason is None)
        if filled != (self.accepted,) * len(filled):
            raise ValueError("an accepted command has a state and an expiry, a rejected one only a reason")
        if self.duplicate and not self.accepted:
            raise ValueError("a rejected command is no duplicate")
        return self


# --- the outcome --------------------------------------------------------------------------


class FailureReason(OpenEnum):
    """Why a command that was started did not finish."""

    FAILED = "failed"  # its handler gave up; ``detail`` says why
    TIMED_OUT = "timed_out"
    PREEMPTED = "preempted"  # something critical, such as a lie detector, took the bot thread
    AGENT_STOPPING = "agent_stopping"  # the process ended while it ran, as a restart does
    ERROR = "error"  # an unexpected error; the log has it
    UNKNOWN = "unknown"


class InputSelfTestResult(Report):
    """Outcome of ``InputSelfTestRequest``."""

    kind: Literal["input_selftest"] = "input_selftest"
    backend: str
    keyboard_id: NonNegInt | None = None
    keyboard_hwid: str | None = None
    mouse_id: NonNegInt | None = None
    mouse_hwid: str | None = None
    ok: bool
    detail: str | None = None


class RecordResult(Report):
    """Outcome of ``RecordRequest``: the recorder has taken it over.

    The bot thread does not wait for the recording. Its end is a ``recording_ended`` event
    with this command's id, and its folder is listed by ``/v1/debug/files`` once complete.
    """

    kind: Literal["record"] = "record"
    path: str  # ``<root>/<folder>``, as ``/v1/debug/files`` will name it


class UnknownResult(Report):
    """A result of a newer agent, as an older reader sees it. An agent never sends one."""

    kind: str

    @field_validator("kind")
    @classmethod
    def _not_a_known_kind(cls, value: str) -> str:
        if value in {result.model_fields["kind"].default for result in (InputSelfTestResult, RecordResult)}:
            raise ValueError(f"{value!r} is a known result with wrong fields")
        return value


KnownResult = Annotated[InputSelfTestResult | RecordResult, Field(discriminator="kind")]
CommandResult = Annotated[KnownResult | UnknownResult, Field(union_mode="left_to_right")]


class CommandStatus(Report):
    """``GET /v1/commands/{command_id}``: where a command is in its life, kept for a while after its end."""

    stream_id: Identifier  # the agent run it belongs to: a new run knows no earlier command
    command_id: Identifier
    idempotency_key: Identifier
    kind: CommandKind
    name: str | None = None  # the action's name or the bot command
    state: CommandState
    reason: FailureReason | None = None  # why it ``FAILED``
    detail: str | None = None
    result: CommandResult | None = None  # only when ``FINISHED``
    submitted_at: AwareDatetime
    expires_at: AwareDatetime  # not started by then: it never runs
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None  # of an expired command: when it was due
    duration_s: NonNegFloat | None = None  # from start to end

    @model_validator(mode="after")
    def _fields_fit_the_state(self) -> CommandStatus:
        if self.state is CommandState.UNKNOWN:
            return self  # a newer agent's state: nothing is known about its fields
        started = self.state in {CommandState.RUNNING, CommandState.FINISHED, CommandState.FAILED}
        ran = self.state in {CommandState.FINISHED, CommandState.FAILED}
        expected = {
            "started_at": started,
            "ended_at": ran or self.state is CommandState.EXPIRED,
            "duration_s": ran,
            "reason": self.state is CommandState.FAILED,
        }
        wrong = [name for name, filled in expected.items() if (getattr(self, name) is not None) != filled]
        if self.result is not None and self.state is not CommandState.FINISHED:
            wrong.append("result")
        if wrong:
            raise ValueError(f"{', '.join(wrong)}: not as a {self.state.value} command has them")
        return self
