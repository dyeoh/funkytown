"""Events published on the agent's bus and streamed on ``/v1/events``.

The same classes are used in-process (event bus) and on the wire
(server-sent events with JSON data, discriminated by ``type``), so producers
and consumers can never drift apart.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, field_validator, model_validator

from ...common import ClientBox, ClientPoint, Identifier, NonNegFloat, NonNegInt, OpenEnum, Report
from .control import CommandStatus
from .status import BotState


class EventBase(Report):
    """Fields every event carries."""

    ts: AwareDatetime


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


class SeenEvent(EventBase):
    """Something was seen on the screen. ``ts`` is when, and the event comes once for each appearance.

    The event may come later than ``ts``, and after the thing is gone: what the bot thread could not
    tell at once it tells when it can. ``frame_seq`` and ``score`` were added while v1 was not frozen
    (R6, 2026-12-25). An older reader ignores them, as it ignores every unknown field of a ``Report``.
    """

    frame_seq: NonNegInt | None = None  # the number of the newest captured frame then; None when there was none
    score: NonNegFloat | None = None  # how well it matched, as its detector gives it


class RuneDetected(SeenEvent):
    """A rune appeared on the minimap."""

    type: Literal["rune_detected"] = "rune_detected"
    position: ClientPoint


class LieDetectorDetected(SeenEvent):
    """A lie detector window appeared; the agent preempts everything else, unless it only watches."""

    type: Literal["lie_detector_detected"] = "lie_detector_detected"
    variant: str  # see solver.v1.LieDetectorVariant
    window: ClientBox | None = None


class AlertSeverity(OpenEnum):
    """How loudly to escalate an alert. A reader treats ``UNKNOWN`` as a warning at least."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"  # siren + SMS
    UNKNOWN = "unknown"


class Alert(SeenEvent):
    """Something a human should know about (CRITICAL = siren + SMS). The frame and the score only if it was seen."""

    type: Literal["alert"] = "alert"
    severity: AlertSeverity
    code: str
    message: str


class FrameStats(EventBase):
    """Periodic capture performance sample."""

    type: Literal["frame_stats"] = "frame_stats"
    backend: str
    fps: NonNegFloat
    p95_latency_ms: NonNegFloat
    dropped: NonNegInt = 0


class CommandEnded(EventBase):
    """A command reached its end: finished, failed or expired. Published once per accepted command."""

    type: Literal["command_ended"] = "command_ended"
    command: CommandStatus


class RecordingEnded(EventBase):
    """The recording a ``record`` command started is complete, or could not be made.

    The command itself ends when the recorder has taken it over. The recorder publishes this.
    """

    type: Literal["recording_ended"] = "recording_ended"
    command_id: Identifier
    ok: bool
    path: str | None = None  # ``<root>/<folder>``, as ``/v1/debug/files`` names it
    frames: NonNegInt = 0
    seconds: NonNegFloat = 0.0
    detail: str | None = None  # why it failed

    @model_validator(mode="after")
    def _path_when_ok(self) -> RecordingEnded:
        if self.ok and self.path is None:
            raise ValueError("a finished recording has a path")
        return self


class SnapshotChanged(EventBase):
    """Fields of ``StatusResponse`` changed that no other event reports; read ``/v1/status`` for the values.

    It is published after the snapshot it speaks of. The agent's first snapshot names them all.

    Not named here: the state (``StateChanged``), the player (``PlayerMoved``), the capture
    numbers (``FrameStats``), and ``routine_step`` and ``watchers_idle_s``, which never rest.
    """

    type: Literal["snapshot_changed"] = "snapshot_changed"
    changed: Annotated[tuple[str, ...], Field(min_length=1)]


KnownEvent = Annotated[
    StateChanged
    | PlayerMoved
    | RuneDetected
    | LieDetectorDetected
    | Alert
    | FrameStats
    | CommandEnded
    | RecordingEnded
    | SnapshotChanged,
    Field(discriminator="type"),
]
EVENT_TYPES: tuple[type[EventBase], ...] = (
    StateChanged,
    PlayerMoved,
    RuneDetected,
    LieDetectorDetected,
    Alert,
    FrameStats,
    CommandEnded,
    RecordingEnded,
    SnapshotChanged,
)
"""The members of ``KnownEvent``: what an agent streams."""


class UnknownEvent(Report):
    """An event of a newer agent, as an older reader sees it. An agent never sends one."""

    type: str
    ts: AwareDatetime | None = None

    @field_validator("type")
    @classmethod
    def _not_a_known_type(cls, value: str) -> str:
        if value in {event.model_fields["type"].default for event in EVENT_TYPES}:
            raise ValueError(f"{value!r} is a known event with wrong fields")
        return value


Event = Annotated[KnownEvent | UnknownEvent, Field(union_mode="left_to_right")]


class EventEnvelope(Report):
    """Wire wrapper used on ``/v1/events``, a stream of server-sent events (``text/event-stream``).

    Each one is sent as ``id`` (its ``seq``), ``event`` (the event's ``type``) and ``data``
    (this envelope as JSON on one line). Lines that start with a colon are comments: the agent
    sends one when nothing has happened for a while, so that both sides notice a dead connection.

    There is no replay, and a ``Last-Event-ID`` is ignored. The agent begins to listen just before
    it sends the 200, so every event after the 200 is in the stream, and one from just before it
    may be. So a client opens the stream first and reads ``/v1/status`` second: events up to its
    ``event_seq`` are in it already.

    A client keeps its sending side open while it reads: the agent takes a half-closed connection
    for a client that has left, and ends the stream. A browser's ``EventSource`` cannot read this
    stream: it cannot send the token, and the agent refuses requests with an ``Origin``.

    ``seq`` grows by one with every event of the agent, whoever listens, and numbers are
    comparable only within one ``stream_id``, which is new each time the agent starts. A
    listener that sees ``seq`` jump has lost the events between. What they told about the
    state is in ``/v1/status``. For the rest it asks: ``/v1/commands/{command_id}`` for each
    command it still waits for, and ``/v1/logs`` for alerts, lie detectors and recordings.
    """

    stream_id: Identifier
    seq: Annotated[int, Field(ge=1)]
    event: Event
