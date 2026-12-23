"""Read-side models: bot state, status snapshot, logs, memory, debug files."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from ...common import ClientBox, ClientPoint, Contract, NonNegInt, VersionInfo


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
    """Which capture backend is running and how it is performing (ADR-0004)."""

    backend: Literal["wgc", "replay", "fake", "none"]
    client_size: tuple[int, int] | None = None
    ready: bool = False  # frames are arriving and the minimap is calibrated
    fps: float = 0.0
    p50_latency_ms: float = 0.0  # age of a frame when it is published
    p95_latency_ms: float = 0.0
    window_s: float = 0.0  # length of the finished window the numbers are from; 0 before the first
    positions_per_s: float = 0.0  # player positions found on the minimap
    unwritten: int = 0  # torn: images dropped because the game had not finished writing them
    overrun: int = 0  # images replaced before the worker took them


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
    routine_step: NonNegInt | None = None  # index of the step being run
    routine_length: NonNegInt | None = None
    map_name: str | None = None
    player: ClientPoint | None = None
    window: ClientBox | None = None
    capture: CaptureInfo
    input: InputInfo
    daily_limit_reached: bool = False
    server_online: bool | None = None
    watchers_idle_s: float | None = None  # since the watchdogs last looked; None before the first look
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


class MachineMemory(Contract):
    """Memory of the machine the agent runs on."""

    total_mb: NonNegInt
    free_mb: NonNegInt
    used_percent: NonNegInt
    commit_mb: NonNegInt  # promised to programs; above ``total_mb`` the page file is in use
    commit_limit_mb: NonNegInt


class ProcessMemory(Contract):
    """All processes of one program name together."""

    name: str
    processes: NonNegInt
    working_set_mb: NonNegInt
    private_mb: NonNegInt


class MemoryResponse(Contract):
    """``GET /v1/memory``: the machine's memory and the programs holding most of it, biggest first."""

    memory: MachineMemory | None  # None where it cannot be read
    processes: list[ProcessMemory]


class DebugFilesResponse(Contract):
    """``GET /v1/debug/files``: file names by ``<root>/<folder>``, the first two parts of a file's own route."""

    folders: dict[str, list[str]]
