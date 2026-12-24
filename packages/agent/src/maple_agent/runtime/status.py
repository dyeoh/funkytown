"""The agent's status as the snapshot shows it, made on the bot thread from what the agent really is."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from maple_contracts.api.v1 import AgentStatus, BotState, CaptureBackendName, CaptureInfo, InputInfo
from maple_contracts.common import VersionInfo
from maple_core.fsm import StateMachine
from maple_vision.capture.service import CaptureService
from maple_vision.capture.stats import CaptureSnapshot
from maple_vision.minimap.tracker import MinimapTracker

from .world import WorldModel


def capture_info(capture: CaptureService, tracker: MinimapTracker, *, ready: bool) -> CaptureInfo:
    """The capture's figures, those of its last finished window; zeros before the first."""
    geometry, minimap = capture.geometry, tracker.snapshot
    window = capture.snapshot or CaptureSnapshot(capture.backend_name, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0)
    return CaptureInfo(
        backend=CaptureBackendName(capture.backend_name),
        client_size=None if geometry is None else (geometry.width, geometry.height),
        ready=ready,
        fps=window.images_per_s,
        p50_latency_ms=max(0.0, window.age_ms_p50),
        p95_latency_ms=max(0.0, window.age_ms_p95),
        window_s=window.window_s,
        positions_per_s=minimap.samples_per_s if minimap is not None else 0.0,
        unwritten=window.unwritten,
        overrun=window.overrun,
    )


class StatusReport:
    """Says cheaply whether the status has changed, and builds it when it has."""

    def __init__(
        self,
        fsm: StateMachine[BotState],
        world: WorldModel,
        vision: tuple[CaptureService, MinimapTracker],
        fixed: tuple[InputInfo, VersionInfo],
        utc_now: Callable[[], datetime],
    ) -> None:
        self._fsm = fsm
        self._world = world
        self._capture, self._tracker = vision
        self._input, self._version = fixed
        self._state_since = utc_now()

    def state_changed(self, at: datetime) -> None:
        """The state machine has just moved."""
        self._state_since = at

    def facts(self) -> tuple[object, ...]:
        """Everything in the status that can change. Two that are equal make the same status."""
        world = self._world
        return (
            self._fsm.state,
            self._state_since,
            world.player,
            world.window,
            world.ready,
            self._capture.backend_name,
            self._capture.snapshot,
            self._tracker.snapshot,
        )

    def build(self) -> AgentStatus:
        """The status now."""
        world = self._world
        return AgentStatus(
            state=self._fsm.state,
            state_since=self._state_since,
            player=world.player,
            window=world.window,
            capture=capture_info(self._capture, self._tracker, ready=world.ready),
            input=self._input,
            version=self._version,
        )
