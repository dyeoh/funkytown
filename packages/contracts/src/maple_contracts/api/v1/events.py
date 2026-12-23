"""Events published on the agent's bus and streamed on ``/v1/events``.

The same classes are used in-process (event bus) and on the wire
(WebSocket JSON, discriminated by ``type``), so producers and consumers can
never drift apart.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from ...common import ClientBox, ClientPoint, Contract, Identifier
from .control import CommandStatus
from .status import BotState


class EventBase(Contract):
    """Fields every event carries."""

    ts: datetime


class StateChanged(EventBase):
    """The FSM moved between states."""

    type: Literal["state_changed"] = "state_changed"
    previous: BotState
    current: BotState
    trigger: str


class PlayerMoved(EventBase):
    """The player's minimap position changed."""

    type: Literal["player_moved"] = "player_moved"
    position: ClientPoint
    map_name: str | None = None


class RuneDetected(EventBase):
    """A rune appeared on the minimap."""

    type: Literal["rune_detected"] = "rune_detected"
    position: ClientPoint


class LieDetectorDetected(EventBase):
    """A lie detector window appeared; the agent preempts everything else."""

    type: Literal["lie_detector_detected"] = "lie_detector_detected"
    variant: str  # see solver.v1.LieDetectorVariant
    window: ClientBox | None = None


class AlertSeverity(StrEnum):
    """How loudly to escalate an alert."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"  # siren + SMS


class Alert(EventBase):
    """Something a human should know about (CRITICAL = siren + SMS)."""

    type: Literal["alert"] = "alert"
    severity: AlertSeverity
    code: str
    message: str


class FrameStats(EventBase):
    """Periodic capture performance sample."""

    type: Literal["frame_stats"] = "frame_stats"
    backend: str
    fps: float
    p95_latency_ms: float
    dropped: int = 0


class CommandEnded(EventBase):
    """A command reached its end: finished, failed or expired. Published once per accepted command."""

    type: Literal["command_ended"] = "command_ended"
    command: CommandStatus


class SnapshotChanged(EventBase):
    """Fields of ``StatusResponse`` changed that no other event reports; read ``/v1/status`` for the values.

    Not named here: the state (``StateChanged``), the player (``PlayerMoved``), the capture
    numbers (``FrameStats``), and ``routine_step`` and ``watchers_idle_s``, which never rest.
    """

    type: Literal["snapshot_changed"] = "snapshot_changed"
    changed: tuple[str, ...]


Event = Annotated[
    StateChanged
    | PlayerMoved
    | RuneDetected
    | LieDetectorDetected
    | Alert
    | FrameStats
    | CommandEnded
    | SnapshotChanged,
    Field(discriminator="type"),
]


class EventEnvelope(Contract):
    """Wire wrapper used on ``/v1/events``.

    ``seq`` grows by one with every event of the agent, whoever listens. A listener that
    sees it jump has lost the events between, and reads ``/v1/status`` again. Numbers are
    comparable only within one ``stream_id``, which is new each time the agent starts.
    """

    stream_id: Identifier
    seq: Annotated[int, Field(ge=1)]
    event: Event
