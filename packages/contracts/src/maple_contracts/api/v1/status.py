"""Read-side models: bot state, status snapshot, logs."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from ...common import ClientBox, ClientPoint, Contract, VersionInfo


class BotState(StrEnum):
    """Agent lifecycle states.

    Ported 1:1 from legacy ``src/common/bot_state.py`` (values are the wire
    names, stable across versions) plus ``LIE_DETECTOR``, ``PAUSED`` and
    ``ERROR`` for the new runtime. Transitions are defined by the agent's FSM
    table, not here.
    """

    CLIENT_CLOSED = "client_closed"
    CLIENT_PATCHING = "client_patching"
    LAUNCHING = "launching"
    CLIENT_LAUNCHED = "client_launched"
    LOGIN = "login"
    LOGIN_CHANNEL_SELECT = "login_channel_select"
    LOGIN_CHARACTER_SELECT = "login_character_select"
    IDLE = "idle"
    ENABLED = "enabled"
    ARDENT = "ardent"
    IN_CASH_SHOP = "in_cash_shop"
    REVIVING = "reviving"
    CHANGING_CHANNELS = "changing_channels"
    LIE_DETECTOR = "lie_detector"
    PAUSED = "paused"
    ERROR = "error"


class CaptureInfo(Contract):
    """Which capture backend the prober selected and how it is performing."""

    backend: Literal["wgc", "dxgi", "gdi", "fake", "none"]
    client_size: tuple[int, int] | None = None
    fps: float = 0.0
    p95_latency_ms: float = 0.0


class InputInfo(Contract):
    """Which input backend is active and which devices were detected."""

    backend: Literal["interception", "sendinput", "recording", "none"]
    keyboard_id: int | None = None
    mouse_id: int | None = None
    self_test_ok: bool | None = None


class StatusResponse(Contract):
    """``GET /v1/status``: one snapshot of the agent."""

    state: BotState
    state_since: datetime
    preset: str | None = None
    routine: str | None = None
    map_name: str | None = None
    player: ClientPoint | None = None
    window: ClientBox | None = None
    capture: CaptureInfo
    input: InputInfo
    daily_limit_reached: bool = False
    server_online: bool | None = None
    version: VersionInfo


class LogLine(Contract):
    """One structured log record from the agent's ring buffer."""

    ts: datetime
    level: Literal["debug", "info", "warning", "error", "critical"]
    event: str
    logger: str
    fields: dict[str, object] = {}


class LogsResponse(Contract):
    """``GET /v1/logs``: newest-last log records."""

    lines: list[LogLine]
