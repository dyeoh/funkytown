"""What the check notes at every look, and the figures made of it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from maple_contracts.api.v1 import CaptureInfo, InputBackendName, MemoryResponse, StatusResponse
from maple_vision.capture.stats import P50, P95, percentile

from .agent_page import Metrics
from .child import Use
from .compare import time_text
from .legacy import FARMING, LegacyStatus

P5 = 0.05
MIN_PAIRS = 20  # positions to compare; fewer say nothing
KEPT_CLOSE = 3.0  # times the median distance: what is farther was read while the character moved


@dataclass
class Series:
    """The finished windows of one of the agent's figures: its median, its 95th percentile and its longest."""

    p50: list[float] = field(default_factory=list[float])
    p95: list[float] = field(default_factory=list[float])
    longest: list[float] = field(default_factory=list[float])

    def add(self, metrics: Metrics, name: str, watcher: str = "") -> None:
        """One reading. All zeros is a window that has not ended yet."""
        p50, p95, longest = (metrics.get(f"{name}_{part}_ms", watcher) for part in ("p50", "p95", "longest"))
        if longest and p50 is not None and p95 is not None:
            self.p50.append(p50)
            self.p95.append(p95)
            self.longest.append(longest)

    def as_json(self) -> dict[str, float] | None:
        """The usual window, the worst one and the longest of all, in ms; None when there was none."""
        if not self.p50:
            return None
        return {
            "p50_ms": percentile(self.p50, P50),
            "p95_ms": percentile(self.p95, P50),
            "p95_ms_worst_window": max(self.p95),
            "longest_ms": max(self.longest),
        }


@dataclass
class Record:
    """Everything noted while the agent ran."""

    legacy_states: Counter[str] = field(default_factory=Counter[str])
    legacy_status_rates: list[float] = field(default_factory=list[float])
    legacy_watchers_idle_s: list[float] = field(default_factory=list[float])
    agent_windows: list[CaptureInfo] = field(default_factory=list[CaptureInfo])
    agent_states: Counter[str] = field(default_factory=Counter[str])
    watchers_idle_s: list[float] = field(default_factory=list[float])
    watchers_off: list[tuple[datetime, tuple[str, ...]]] = field(default_factory=list[tuple[datetime, tuple[str, ...]]])
    models_missing: tuple[str, ...] = ()
    watchers: tuple[str, ...] = ()
    input_backends: set[str] = field(default_factory=set[str])
    input_refused: float | None = None
    turns: Series = field(default_factory=Series)
    passes: Series = field(default_factory=Series)
    death_gaps: Series = field(default_factory=Series)
    looks: dict[str, Series] = field(default_factory=dict[str, Series])
    use: Use | None = None
    free_mb: list[int] = field(default_factory=list[int])
    programs: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    positions: list[tuple[float, float, float, float]] = field(default_factory=list[tuple[float, float, float, float]])
    unanswered: Counter[str] = field(default_factory=Counter[str])

    def add_legacy(self, status: LegacyStatus) -> None:
        """A look at the legacy bot."""
        self.legacy_states[status.state] += 1
        if status.watchers_idle_s is not None:
            self.legacy_watchers_idle_s.append(status.watchers_idle_s)

    def add_agent(self, status: StatusResponse, at: datetime) -> None:
        """A look at the agent's status."""
        self.agent_states[status.state.value] += 1
        self.input_backends.add(status.input.backend.value)
        self.models_missing = status.models_missing
        if status.watchers_idle_s is not None:
            self.watchers_idle_s.append(status.watchers_idle_s)
        window = status.capture
        if window.window_s and _figures(window) not in map(_figures, self.agent_windows[-1:]):
            self.agent_windows.append(window)
        off_before = self.watchers_off[-1][1] if self.watchers_off else ()
        if status.watchers_off != off_before:
            self.watchers_off.append((at, status.watchers_off))

    def add_metrics(self, metrics: Metrics) -> None:
        """A reading of the agent's figures."""
        self.watchers = metrics.watchers()
        self.input_refused = metrics.get("input_refused_total")
        self.turns.add(metrics, "bot_turn")
        self.passes.add(metrics, "watch_pass")
        self.death_gaps.add(metrics, "watcher_gap", "death")
        for watcher in self.watchers:
            self.looks.setdefault(watcher, Series()).add(metrics, "watcher_look", watcher)

    def add_positions(self, legacy: LegacyStatus | None, agent: StatusResponse | None) -> None:
        """Where the two say the player is, when both know."""
        if legacy is None or agent is None or legacy.player_pos is None or agent.player is None or not legacy.farming:
            return
        self.positions.append((*legacy.player_pos, float(agent.player.x), float(agent.player.y)))

    def add_machine(self, reading: MemoryResponse) -> None:
        """The machine's memory, and who has it whenever it is at its lowest."""
        if reading.memory is None:
            return
        if not self.free_mb or reading.memory.free_mb < min(self.free_mb):
            self.programs = [program.model_dump() for program in reading.processes[:8]]
        self.free_mb.append(reading.memory.free_mb)

    @property
    def farming_share(self) -> float:
        """How much of the time the legacy bot farmed."""
        looks = self.legacy_states.total()
        return self.legacy_states[FARMING] / looks if looks else 0.0

    @property
    def sent_nothing(self) -> bool:
        """True when every status named the backend that cannot send."""
        return self.input_backends == {InputBackendName.NONE.value}

    def agent_json(self, processor_share: float | None) -> dict[str, object]:
        """The agent's part of the summary."""
        rates = [window.fps for window in self.agent_windows]
        ages = Series(
            [window.p50_latency_ms for window in self.agent_windows],
            [window.p95_latency_ms for window in self.agent_windows],
            [window.p95_latency_ms for window in self.agent_windows],
        ).as_json()
        if ages is not None:
            del ages["longest_ms"]  # the status has no such figure
        return {
            "capture_rate": rates_json(rates),
            "frame_age": ages,
            "states": dict(self.agent_states),
            "bot_loop_turn": self.turns.as_json(),
            "watch_pass": self.passes.as_json(),
            "between_two_looks_of_death": self.death_gaps.as_json(),
            "looks": {watcher: series.as_json() for watcher, series in sorted(self.looks.items())},
            "watchers": list(self.watchers),
            "watchers_off": [{"from": time_text(at), "off": list(names)} for at, names in self.watchers_off],
            "watchers_idle_s_highest": max(self.watchers_idle_s, default=None),
            "models_missing": list(self.models_missing),
            "input_backends": sorted(self.input_backends),
            "input_refused": self.input_refused,
            "memory_highest_mb": None if self.use is None else round(self.use.peak_private_mb),
            "processor_share_of_one_core": processor_share,
        }

    def machine_json(self) -> dict[str, object]:
        """The machine's part of the summary."""
        return {"memory_lowest_free_mb": min(self.free_mb, default=None), "programs_then": self.programs}


def _figures(window: CaptureInfo) -> tuple[float, ...]:
    return window.fps, window.p50_latency_ms, window.p95_latency_ms, window.window_s


def rates_json(rates: Sequence[float]) -> dict[str, float] | None:
    """Images a second over finished minutes; None when there was none."""
    if not rates:
        return None
    values = list(rates)
    return {
        "minutes": len(values),
        "median": percentile(values, P50),
        "p5": percentile(values, P5),
        "lowest": min(values),
    }


def position_agreement(positions: Sequence[tuple[float, float, float, float]]) -> dict[str, float] | None:
    """How far the agent's player is from legacy's, in minimap pixels; None when there is too little to say.

    Legacy gives a share of the minimap and the agent client pixels. The two are read one after the
    other, and what turns one into the other is fitted, once more without what lies far off.
    """
    if len(positions) < MIN_PAIRS:
        return None
    table = np.asarray(positions, dtype=np.float64)
    if not np.ptp(table[:, 0]):  # a player that never moved fits everything
        return None
    kept = np.ones(len(table), dtype=bool)
    distances = np.zeros(len(table))
    for _ in range(2):
        parts: list[np.ndarray] = []
        for axis in (0, 1):
            known = np.column_stack((table[:, axis], np.ones(len(table))))
            line = np.linalg.lstsq(known[kept], table[kept, axis + 2], rcond=None)[0]
            parts.append(known @ line - table[:, axis + 2])
        distances = np.hypot(*parts)
        kept = distances <= max(1.0, KEPT_CLOSE * float(np.median(distances)))
    values = [float(value) for value in distances]
    return {
        "pairs": len(values),
        "median_px": round(percentile(values, P50), 2),
        "p95_px": round(percentile(values, P95), 2),
    }
