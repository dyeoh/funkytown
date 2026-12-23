"""The newest status snapshot: written by the bot thread, read by any other.

Publishing replaces one reference, which is atomic, and a snapshot is never changed after
it is built. So there is no lock, and a reader cannot make the bot thread wait. This holds
for one writer only: ``ControlSurface`` refuses a second one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from maple_contracts.api.v1 import AgentStatus, CaptureInfo, StatusResponse

# Fields that other events report (StateChanged, PlayerMoved, FrameStats), that never rest
# (routine_step, watchers_idle_s), or that cannot change while the agent runs (version).
# routine_length is compared: it changes only when another routine is loaded.
UNREPORTED = frozenset({"state", "state_since", "player", "capture", "routine_step", "watchers_idle_s", "version"})
COMPARED = tuple(name for name in AgentStatus.model_fields if name not in UNREPORTED)


@dataclass(frozen=True, slots=True)
class Published:
    """One published status, with its place in the event stream."""

    status: AgentStatus
    event_seq: int
    published_at: datetime

    def response(self, stream_id: str) -> StatusResponse:
        """The snapshot as the contract shows it. Built by the reader, so the bot thread does not pay for it."""
        return StatusResponse(
            **dict(self.status), stream_id=stream_id, event_seq=self.event_seq, published_at=self.published_at
        )


class SnapshotSlot:
    """Holds the newest snapshot. One writer, any number of readers."""

    def __init__(self) -> None:
        self._latest: Published | None = None

    def latest(self) -> Published | None:
        """The newest snapshot, or None before the first."""
        return self._latest

    def replace(self, new: Published) -> tuple[str, ...]:
        """Publish ``new``; returns the changed fields that no other event reports (all of them the first time)."""
        old, self._latest = self._latest, new
        if old is None:
            return (*COMPARED, "capture")
        return changed_fields(old.status, new.status)


def changed_fields(old: AgentStatus, new: AgentStatus) -> tuple[str, ...]:
    """Names of the fields that differ, leaving out those in ``UNREPORTED``."""
    changed = [name for name in COMPARED if _differs(getattr(old, name), getattr(new, name))]
    if _capture_source(old.capture) != _capture_source(new.capture):
        changed.append("capture")
    return tuple(changed)


def _differs(old: object, new: object) -> bool:
    return old is not new and old != new


def _capture_source(capture: CaptureInfo) -> tuple[object, ...]:
    """The part of the capture that is not a measurement (those come with ``FrameStats``)."""
    return capture.ready, capture.backend, capture.client_size
