"""Parity: the new closed-loop walker vs the legacy MicroWalker on the same simulated player.

Both walkers drive one ``SimPlayer`` (input latency, accel/coast, late and dropped
frames, whole-pixel minimap) through the same profiles, distances and seeds. The
legacy side runs as Adjust drives it at ``legacy-baseline``: ``MicroWalker.walk``
repeated (up to ``Adjust.max_steps``) until the error is inside Adjust's dead band,
reading ``config.player_pos`` and pressing keys through ``vkeys``; those module
globals are redirected to the sim and a fake clock.

Legacy's opt-in ``src/common/closed_loop`` trial is switched off on purpose: it is a
vendored copy of this same walker (off by default), so the baseline that matters is
``MicroWalker``, which is what the fleet runs. The ``ledge`` profile puts both ends of
the walk within a few px of a platform edge: overshooting there means falling, which
counts as not arrived. ``laggy`` adds frame jitter and a turnaround delay.

Gate (docs/port-backlog.md, P5 movement): the new walker arrives at least as often,
with a final error no worse than legacy, and never leaves a key held.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from maple_agent.movement import HorizontalWalker, WalkTuning
from maple_agent.movement.sim import FAST, HYPERV_HAYATO, LAGGY_VM, SLOW, SimPlayer, SimProfile
from maple_core.timing import Deadline, FakeClock
from src.common import movement as legacy_movement
from src.routine.components import Adjust

MINIMAP_W = 238.0  # px; legacy PIXEL_QUANTUM is ~1/238
START_X = 120.0
DISTANCES = (-90.0, -40.0, -12.0, -5.0, -2.5, 3.0, 6.0, 15.0, 45.0, 95.0)
SEEDS = range(4)
PLATFORM = (START_X - 95.0, START_X + 98.0)  # the longest walks end 3-5 px from the edge
PROFILES = {
    "default": SimProfile(),
    "fast": FAST,
    "slow": SLOW,
    "laggy": LAGGY_VM,
    "ledge": SimProfile(speed_px_s=40.0, platform=PLATFORM),
    "vm": HYPERV_HAYATO,  # Maple2 as measured live: late input and frames, attack locks
}
FELL_PX = 3.0  # y gain that means the player dropped off the platform
WARMUP_S = 0.2
REST_S = 0.5
ARRIVED_PX = 2.0  # "arrived": final true position within 2 minimap px of the target
LEGACY_DEAD_BAND = Adjust._DEAD_BAND
LEGACY_MAX_STEPS = 8  # Adjust default
LEGACY_TOL_PX = 0.006 * MINIMAP_W  # the tolerance the legacy adapter gives the walker (LEGACY_TOL_REL)


@dataclass(frozen=True)
class Result:
    error_px: float
    fell: bool
    keys_left_held: bool


class _LegacyConfig:
    """Stands in for ``src.common.config`` inside ``src.common.movement``: player_pos from the sim."""

    def __init__(self, player: SimPlayer) -> None:
        self._player = player

    @property
    def player_pos(self) -> tuple[float, float]:
        sample = self._player.latest()
        if sample is None:
            return (START_X / MINIMAP_W, 0.3)
        return (sample.x / MINIMAP_W, sample.y / MINIMAP_W)


def _legacy_walk(monkeypatch: pytest.MonkeyPatch, profile: SimProfile, seed: int, distance: float) -> Result:
    clock = FakeClock()
    player = SimPlayer(clock, START_X, profile=profile, seed=seed)
    clock.advance(WARMUP_S)
    monkeypatch.setattr(legacy_movement, "config", _LegacyConfig(player))
    monkeypatch.setattr(legacy_movement, "key_down", player.press)
    monkeypatch.setattr(legacy_movement, "key_up", player.release)
    fake_time = SimpleNamespace(sleep=clock.advance, perf_counter=clock.now, time=clock.now)
    monkeypatch.setattr(legacy_movement, "time", fake_time)
    monkeypatch.setattr(legacy_movement.closed_loop, "enabled", lambda: False)
    monkeypatch.setattr(legacy_movement, "_shared_calibrated_decel", None)

    target_rel = (START_X + distance) / MINIMAP_W
    walker = legacy_movement.MicroWalker()
    for _ in range(LEGACY_MAX_STEPS):
        error_rel = target_rel - _LegacyConfig(player).player_pos[0]
        if abs(error_rel) < LEGACY_DEAD_BAND:
            break
        walker.walk("right" if error_rel > 0 else "left", target_rel)
        walker.release_direction()
    walker.reset()
    clock.advance(REST_S)
    return _result(player, START_X + distance)


def _new_walk(profile: SimProfile, seed: int, distance: float) -> Result:
    clock = FakeClock()
    player = SimPlayer(clock, START_X, profile=profile, seed=seed)
    clock.advance(WARMUP_S)
    walker = HorizontalWalker(player, player, WalkTuning(tol_px=LEGACY_TOL_PX), clock=clock)
    walker.walk(START_X + distance, deadline=Deadline.after(abs(distance) / profile.speed_px_s + 3.0, clock))
    clock.advance(REST_S)
    return _result(player, START_X + distance)


def _result(player: SimPlayer, target: float) -> Result:
    fell = player.true_y - SimPlayer.START_Y > FELL_PX
    return Result(abs(player.true_x - target), fell, bool(player.held))


def _summary(results: list[Result]) -> tuple[float, float, float]:
    errors = [r.error_px for r in results]
    arrived = sum(r.error_px <= ARRIVED_PX and not r.fell for r in results) / len(results)
    return arrived, statistics.mean(errors), max(errors)


@pytest.mark.parametrize("name", list(PROFILES))
def test_new_walker_matches_or_beats_legacy(
    monkeypatch: pytest.MonkeyPatch, record_property: pytest.RecordProperty, name: str
) -> None:
    profile = PROFILES[name]
    legacy, new = [], []
    for distance in DISTANCES:
        for seed in SEEDS:
            with monkeypatch.context() as patch:
                legacy.append(_legacy_walk(patch, profile, seed, distance))
            new.append(_new_walk(profile, seed, distance))

    old_arrived, old_mean, old_max = _summary(legacy)
    new_arrived, new_mean, new_max = _summary(new)
    report = (
        f"{name}: legacy arrived {old_arrived:.0%} mean {old_mean:.2f}px max {old_max:.1f}px | "
        f"new arrived {new_arrived:.0%} mean {new_mean:.2f}px max {new_max:.1f}px"
    )
    record_property("parity", report)  # in the junit report; also the assertion message

    assert not any(r.keys_left_held for r in new), report
    assert new_arrived >= old_arrived, report
    assert new_mean <= old_mean + 0.25, report
