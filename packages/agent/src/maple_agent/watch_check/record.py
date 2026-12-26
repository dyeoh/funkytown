"""What the check notes at every look, and the figures made of it."""

from __future__ import annotations

import math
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
from .guard import said_state
from .legacy import FARMING, LegacyStatus
from .served import plain_word

P5 = 0.05
PROGRAMS = 8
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
            "windows": len(self.p50),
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
    models_missing: set[str] = field(default_factory=set[str])  # at any time
    watchers: set[str] = field(default_factory=set[str])
    input_backends: set[str] = field(default_factory=set[str])
    input_refused: float | None = None
    turns: Series = field(default_factory=Series)
    passes: Series = field(default_factory=Series)
    death_gaps: Series = field(default_factory=Series)
    looks: dict[str, Series] = field(default_factory=dict[str, Series])
    refused_samples: int = 0  # figures that were no number
    image_threads: float | None = None
    priority: str | None = None  # the agent's, as Windows says it
    use: Use | None = None
    processor_share: float | None = None  # of one core, over the agent's whole life
    free_mb_before: int | None = None
    programs_before: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    free_mb: list[int] = field(default_factory=list[int])
    programs: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    positions: list[tuple[float, float, float, float]] = field(default_factory=list[tuple[float, float, float, float]])
    unanswered: Counter[str] = field(default_factory=Counter[str])

    def add_legacy(self, status: LegacyStatus) -> None:
        """A look at the legacy bot."""
        self.legacy_states[said_state(status)] += 1
        if status.watchers_idle_s is not None:
            self.legacy_watchers_idle_s.append(status.watchers_idle_s)

    def add_agent(self, status: StatusResponse, at: datetime) -> None:
        """A look at the agent's status."""
        self.agent_states[status.state.value] += 1
        self.input_backends.add(status.input.backend.value)
        self.models_missing.update(status.models_missing)
        if status.watchers_idle_s is not None:
            self.watchers_idle_s.append(status.watchers_idle_s)
        window = status.capture
        if window.window_s and _figures(window) not in map(_figures, self.agent_windows[-1:]):
            self.agent_windows.append(window)
        off_before = self.watchers_off[-1][1] if self.watchers_off else ()
        if status.watchers_off != off_before:
            self.watchers_off.append((at, status.watchers_off))

    def add_metrics(self, metrics: Metrics) -> None:
        """A reading of the agent's figures. What was bad once stays bad, whatever a later reading says."""
        self.refused_samples += metrics.refused
        self.watchers.update(metrics.watchers())
        refused = metrics.get("input_refused_total")
        if refused is not None:
            self.input_refused = max(refused, self.input_refused or 0.0)
        self.image_threads = metrics.get("image_threads")
        self.turns.add(metrics, "bot_turn")
        self.passes.add(metrics, "watch_pass")
        self.death_gaps.add(metrics, "watcher_gap", "death")
        for watcher in metrics.watchers():
            self.looks.setdefault(watcher, Series()).add(metrics, "watcher_look", watcher)

    def add_positions(self, legacy: LegacyStatus | None, agent: StatusResponse | None) -> None:
        """Where the two say the player is, when both know."""
        if legacy is None or agent is None or legacy.player_pos is None or agent.player is None or not legacy.farming:
            return
        pair = (*legacy.player_pos, float(agent.player.x), float(agent.player.y))
        if all(map(math.isfinite, pair)):
            self.positions.append(pair)

    def add_machine(self, reading: MemoryResponse) -> None:
        """The machine's memory, and who has it whenever it is at its lowest."""
        if reading.memory is None:
            return
        if not self.free_mb or reading.memory.free_mb < min(self.free_mb):
            self.programs = programs_json(reading)
        self.free_mb.append(reading.memory.free_mb)

    def note_programs_before(self, reading: MemoryResponse) -> None:
        """The machine's memory before there was an agent."""
        self.programs_before = programs_json(reading)
        self.free_mb_before = None if reading.memory is None else reading.memory.free_mb

    def note_use(self, use: Use | None, lasted_s: float) -> None:
        """What the agent has taken in all, read while it was still there."""
        self.use = use or self.use
        if self.use is not None and lasted_s > 0:
            self.processor_share = round(self.use.processor_s / lasted_s, 3)

    @property
    def farming_share(self) -> float:
        """How much of the time the legacy bot farmed."""
        looks = self.legacy_states.total()
        return self.legacy_states[FARMING] / looks if looks else 0.0

    @property
    def sent_nothing(self) -> bool:
        """True when every status named the backend that cannot send."""
        return self.input_backends == {InputBackendName.NONE.value}

    def agent_json(self) -> dict[str, object]:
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
            "watchers": sorted(self.watchers),
            "watchers_off": [{"from": time_text(at), "off": list(names)} for at, names in self.watchers_off],
            "watchers_idle_s_highest": max(self.watchers_idle_s, default=None),
            "models_missing": sorted(self.models_missing),
            "input_backends": sorted(self.input_backends),
            "input_refused": self.input_refused,
            "memory_highest_mb": None if self.use is None else round(self.use.peak_private_mb),
            "processor_share_of_one_core": self.processor_share,
            "priority": self.priority,
            "image_threads": self.image_threads,
            "refused_samples": self.refused_samples,
        }

    def machine_json(self) -> dict[str, object]:
        """The machine's part of the summary."""
        return {
            "memory_free_before_mb": self.free_mb_before,
            "programs_before": self.programs_before,
            "memory_lowest_free_mb": min(self.free_mb, default=None),
            "programs_then": self.programs,
        }


def programs_json(reading: MemoryResponse) -> list[dict[str, object]]:
    """The biggest programs, by plain names only."""
    return [{**program.model_dump(), "name": plain_word(program.name)} for program in reading.processes[:PROGRAMS]]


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
    if not np.ptp(table[:, 0]) or not np.ptp(table[:, 2]):  # a player that never moved fits everything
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
