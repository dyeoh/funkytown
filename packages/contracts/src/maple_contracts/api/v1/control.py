"""Write-side models: commands, actions, config patches, debug recording.

Every mutation of a running agent goes through these. The agent turns them
into ``ControlCommand``s on the BotThread queue; nothing mutates settings
in place from the API thread (ADR-0002).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import Field

from ...common import Contract


class BotCommand(StrEnum):
    """``POST /v1/bot/{command}``."""

    START = "start"
    STOP = "stop"
    PAUSE = "pause"
    RESUME = "resume"
    RELOAD = "reload"  # re-read routine/command book/resources
    RESTART = "restart"  # restart the agent process


class CommandAccepted(Contract):
    """Commands are queued, not executed inline; poll status or watch events."""

    command_id: str
    accepted: bool = True
    detail: str | None = None


class ActionRequest(Contract):
    """``POST /v1/actions/{name}``: run a named, registered agent action.

    Examples: ``swap_character``, ``change_channel``, ``go_to_town``,
    ``open_cash_shop``. Arguments are validated by the action itself.
    """

    args: dict[str, object] = {}
    timeout_s: Annotated[float, Field(gt=0, le=600)] = 120.0


class ActionResult(Contract):
    """Outcome of a completed action (also published as an event)."""

    command_id: str
    name: str
    ok: bool
    detail: str | None = None
    duration_s: float | None = None


class ConfigPatch(Contract):
    """``PATCH /v1/config``: dotted-path updates, validated against AgentSettings.

    Secrets are never sent in clear: a value of the form ``{"secret_ref": ...}``
    stores a reference, and ``PUT /v1/secrets/{name}`` (local only) sets them.
    """

    changes: dict[str, object]
    persist: bool = True


class RecordRequest(Contract):
    """``POST /v1/debug/record``: dump the recorder ring buffer (and optionally keep recording)."""

    seconds_before: Annotated[float, Field(ge=0, le=60)] = 20.0
    seconds_after: Annotated[float, Field(ge=0, le=300)] = 0.0
    label: str | None = None


class RecordResult(Contract):
    """Where the recording (a frame folder) was written."""

    path: str
    frames: int
    seconds: float


class InputSelfTestResult(Contract):
    """``POST /v1/input/selftest``: re-run Interception device auto-detection."""

    backend: str
    keyboard_id: int | None = None
    keyboard_hwid: str | None = None
    mouse_id: int | None = None
    mouse_hwid: str | None = None
    ok: bool
    detail: str | None = None
