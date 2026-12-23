"""The newest status snapshot: written by the bot thread, read by any other.

Publishing replaces one reference, which is atomic, and a snapshot is never changed after
it is built. So there is no lock, and a reader cannot make the bot thread wait.
"""

from __future__ import annotations

from maple_contracts.api.v1 import CaptureInfo, StatusResponse

# Fields another event reports (StateChanged, PlayerMoved, FrameStats) or that change all the time.
UNREPORTED = frozenset({"state", "state_since", "player", "capture", "routine_step", "watchers_idle_s"})
COMPARED = tuple(name for name in StatusResponse.model_fields if name not in UNREPORTED)


class SnapshotSlot:
    """Holds the newest snapshot."""

    def __init__(self) -> None:
        self._latest: StatusResponse | None = None

    def latest(self) -> StatusResponse | None:
        """The newest snapshot, or None before the first."""
        return self._latest

    def replace(self, snapshot: StatusResponse) -> tuple[str, ...]:
        """Publish ``snapshot``; returns the changed fields that no other event reports."""
        previous, self._latest = self._latest, snapshot
        if previous is None:
            return ()
        return changed_fields(previous, snapshot)


def changed_fields(old: StatusResponse, new: StatusResponse) -> tuple[str, ...]:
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
