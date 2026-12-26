"""Read-side models: bot state, status snapshot, logs, memory, debug files."""

from __future__ import annotations

from pydantic import AwareDatetime

from ...common import (
    ClientBox,
    ClientPoint,
    Identifier,
    NonNegFloat,
    NonNegInt,
    OpenEnum,
    Percent,
    PositiveInt,
    Report,
    VersionInfo,
)


class BotState(OpenEnum):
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
    UNKNOWN = "unknown"


class CaptureBackendName(OpenEnum):
    """Where frames come from."""

    WGC = "wgc"
    REPLAY = "replay"
    FAKE = "fake"
    NONE = "none"
    UNKNOWN = "unknown"


class InputBackendName(OpenEnum):
    """What sends keys and the mouse."""

    INTERCEPTION = "interception"
    SENDINPUT = "sendinput"
    RECORDING = "recording"
    NONE = "none"
    UNKNOWN = "unknown"


class LogLevel(OpenEnum):
    """Level of a log record. Open, because a library may log at a level of its own."""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class CaptureInfo(Report):
    """Which capture backend is running and how it is performing (ADR-0004)."""

    backend: CaptureBackendName
    client_size: tuple[PositiveInt, PositiveInt] | None = None
    ready: bool = False  # frames are arriving and the minimap is calibrated
    fps: NonNegFloat = 0.0
    p50_latency_ms: NonNegFloat = 0.0  # age of a frame when it is published
    p95_latency_ms: NonNegFloat = 0.0
    window_s: NonNegFloat = 0.0  # length of the finished window the numbers are from; 0 before the first
    positions_per_s: NonNegFloat = 0.0  # player positions found on the minimap
    unwritten: NonNegInt = 0  # torn: images dropped because the game had not finished writing them
    overrun: NonNegInt = 0  # images replaced before the worker took them


class InputInfo(Report):
    """Which input backend is active and which devices were detected."""

    backend: InputBackendName
    keyboard_id: NonNegInt | None = None
    mouse_id: NonNegInt | None = None
    self_test_ok: bool | None = None


class AgentStatus(Report):
    """What the bot thread says about itself: ``StatusResponse`` without what the control surface adds."""

    state: BotState
    state_since: AwareDatetime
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
    watchers_idle_s: NonNegFloat | None = None
    """Since any watcher last looked; None before the first look. It is about the watcher thread: the watcher of a
    lost game looks without a frame too, so the figure stays small while the capture gives none (``capture.ready``)."""
    watchers_off: tuple[str, ...] = ()
    """The watchers that should look and cannot: a picture or model is missing or wrong, their looks keep failing,
    or the watcher thread has died (then all of them). Added in R6; an older reader ignores it."""
    models_missing: tuple[str, ...] = ()
    """Models that are missing or are not the pinned ones, and without which the agent goes on: the watcher that
    would use one looks without it, and is not in ``watchers_off``. Added in R6; an older reader ignores it."""
    version: VersionInfo


class StatusResponse(AgentStatus):
    """``GET /v1/status``: one snapshot of the agent, and where it stands in the event stream.

    Everything the event ``event_seq`` and those before it reported is already in the
    snapshot; later events may be. A ``published_at`` that stays the same means the bot loop
    has stopped publishing, and another ``stream_id`` means the agent has started again.
    """

    stream_id: Identifier
    event_seq: NonNegInt  # 0 before the first event
    published_at: AwareDatetime


class LogLine(Report):
    """One structured log record from the agent's ring buffer."""

    ts: AwareDatetime
    level: LogLevel
    event: str
    logger: str
    fields: dict[str, object] = {}


class LogsResponse(Report):
    """``GET /v1/logs``: newest-last log records."""

    lines: list[LogLine]


class MachineMemory(Report):
    """Memory of the machine the agent runs on."""

    total_mb: NonNegInt
    free_mb: NonNegInt
    used_percent: Percent
    commit_mb: NonNegInt  # promised to programs; above ``total_mb`` the page file is in use
    commit_limit_mb: NonNegInt


class ProcessMemory(Report):
    """All processes of one program name together."""

    name: str
    processes: NonNegInt
    working_set_mb: NonNegInt
    private_mb: NonNegInt


class MemoryResponse(Report):
    """``GET /v1/memory``: the machine's memory and the programs holding most of it, biggest first."""

    memory: MachineMemory | None  # None where it cannot be read
    processes: list[ProcessMemory]


class DebugFilesResponse(Report):
    """``GET /v1/debug/files``: file names by ``<root>/<folder>``, the first two parts of a file's own route.

    At most 5000 folders and files together. A file that is left out is still served by its name.
    """

    folders: dict[str, list[str]]
    truncated: bool = False  # there are more than the listing shows
