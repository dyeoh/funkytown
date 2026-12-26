"""The agent's status as the snapshot shows it, made on the bot thread from what the agent really is."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from maple_contracts.api.v1 import AgentStatus, BotState, CaptureBackendName, CaptureInfo, InputInfo
from maple_contracts.common import VersionInfo
from maple_core.fsm import StateMachine
from maple_vision.capture.stats import CaptureSnapshot

from .world import Seen, WorldModel

IDLE_DIGITS = 1


def capture_info(seen: Seen) -> CaptureInfo:
    """The capture as one look saw it, with the figures of its last finished window; zeros before the first."""
    figures = seen.capture or CaptureSnapshot(seen.backend, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0)
    return CaptureInfo(
        backend=CaptureBackendName(seen.backend),
        client_size=None if seen.window is None else (seen.window.width, seen.window.height),
        ready=seen.ready,
        fps=figures.images_per_s,
        p50_latency_ms=max(0.0, figures.age_ms_p50),
        p95_latency_ms=max(0.0, figures.age_ms_p95),
        window_s=figures.window_s,
        positions_per_s=0.0 if seen.minimap is None else seen.minimap.samples_per_s,
        unwritten=figures.unwritten,
        overrun=figures.overrun,
    )


class WatchersReport(Protocol):
    """What the status says of the watchers. Read on the bot thread, and never waits for them."""

    @property
    def off(self) -> tuple[str, ...]:
        """Those that should look and cannot."""
        ...

    @property
    def models_missing(self) -> tuple[str, ...]:
        """The models they do without."""
        ...

    def idle_s(self) -> float | None:
        """Seconds since any of them last looked; None before the first look."""
        ...


class StatusReport:
    """Says cheaply whether the status has changed, and builds it when it has."""

    def __init__(
        self,
        fsm: StateMachine[BotState],
        world: WorldModel,
        input_info: InputInfo,
        version: VersionInfo,
        utc_now: Callable[[], datetime],
        watchers: WatchersReport,
    ) -> None:
        self._fsm = fsm
        self._world = world
        self._input = input_info
        self._version = version
        self._watchers = watchers
        self._state_since = utc_now()

    def state_changed(self, at: datetime) -> None:
        """The state machine has just moved."""
        self._state_since = at

    def facts(self) -> tuple[object, ...]:
        """Everything in the status that can change. Two that are equal make the same status.

        But for ``watchers_idle_s``: it never rests, and is as old as the snapshot, a second at most.
        """
        watchers = self._watchers
        return self._fsm.state, self._state_since, self._world.seen, watchers.off, watchers.models_missing

    def build(self) -> AgentStatus:
        """The status as of the last look."""
        seen, idle_s = self._world.seen, self._watchers.idle_s()
        return AgentStatus(
            state=self._fsm.state,
            state_since=self._state_since,
            player=seen.player,
            window=seen.window,
            capture=capture_info(seen),
            input=self._input,
            watchers_idle_s=None if idle_s is None else round(idle_s, IDLE_DIGITS),
            watchers_off=self._watchers.off,
            models_missing=self._watchers.models_missing,
            version=self._version,
        )
