"""The walker on a Hyper-V VM client (HYPERV_HAYATO): late input, late frames, attack locks.

These reproduce what the first walker did live on Maple2 (2026-11-29): "arrived"
while an input was still queued, then drift; taps that "moved nothing" doubled
into overshoots; attack animations read as stuck.
"""

from __future__ import annotations

import statistics

import pytest
from maple_agent.movement import HorizontalWalker, WalkModel, WalkResult, WalkTuning
from maple_agent.movement.sim import HYPERV_HAYATO, SimPlayer, SimProfile
from maple_core.timing import Deadline, FakeClock

MINIMAP_W = 237.0
TOL_PX = 0.006 * MINIMAP_W  # the legacy adapter's tolerance
START_X = 120.0
WARMUP_S = 0.7  # longer than the sim's idle-before-a-walk, so attack locks can happen
REST_S = 0.6  # after "arrived", let anything still queued land
DISTANCES = (-60.0, -25.0, -12.0, -6.0, -3.5, -2.2, 2.4, 3.6, 7.0, 14.0, 30.0, 70.0)
SEEDS = range(8)


def _session(seed: int, profile: SimProfile = HYPERV_HAYATO) -> tuple[FakeClock, SimPlayer, WalkModel]:
    clock = FakeClock()
    player = SimPlayer(clock, START_X, profile=profile, seed=seed)
    clock.advance(WARMUP_S)
    return clock, player, WalkModel()


def _walk(clock: FakeClock, player: SimPlayer, model: WalkModel, target: float):
    walker = HorizontalWalker(player, player, WalkTuning(tol_px=TOL_PX), clock=clock, model=model)
    return walker.walk(target, deadline=Deadline.after(6.0, clock))


def test_arrived_means_the_player_stays_there() -> None:
    """No drift after "arrived": every queued input had landed before the walker judged."""
    drifted, outcomes = [], []
    for seed in SEEDS:
        clock, player, model = _session(seed)
        for distance in DISTANCES:
            target = player.latest().x + distance  # type: ignore[union-attr]
            outcome = _walk(clock, player, model, target)
            clock.advance(REST_S)
            outcomes.append(outcome.result)
            if outcome.result is WalkResult.ARRIVED:
                drifted.append(abs(player.true_x - target) > TOL_PX + 0.5)
    assert outcomes.count(WalkResult.ARRIVED) / len(outcomes) >= 0.95, outcomes
    assert not any(drifted)


def test_moves_stay_few() -> None:
    """Smooth: a long walk is one hold plus at most one tap; a short one at most three taps."""
    long_moves, short_pulses = [], []
    for seed in SEEDS:
        clock, player, model = _session(seed)
        for distance in DISTANCES:
            target = player.latest().x + distance  # type: ignore[union-attr]
            outcome = _walk(clock, player, model, target)
            clock.advance(REST_S)
            if abs(distance) >= 15:
                long_moves.append(outcome.holds + outcome.pulses)
            else:
                short_pulses.append(outcome.pulses)
    assert statistics.median(long_moves) <= 2
    # the rest start inside a simulated attack lock, where the first taps cannot move
    assert sum(p <= 3 for p in short_pulses) / len(short_pulses) >= 0.9


def test_reaction_time_is_learned_on_holds() -> None:
    clock, player, model = _session(1, SimProfile(input_latency_s=0.2, frame_interval_s=1 / 30))
    for distance in (40.0, -40.0, 40.0, -40.0, 40.0):
        _walk(clock, player, model, player.latest().x + distance)  # type: ignore[union-attr]
        clock.advance(REST_S)
    assert 0.18 <= model.reaction_s <= 0.30  # 0.2 s latency + up to a pixel's travel


def test_an_attack_animation_at_the_start_is_not_stuck() -> None:
    locked = SimProfile(speed_px_s=20.0, anim_lock_prob=1.0, anim_lock_s=0.4)
    clock, player, model = _session(2, locked)
    outcome = _walk(clock, player, model, START_X + 30.0)
    assert outcome.result is WalkResult.ARRIVED, outcome


def test_a_hold_is_capped_when_the_feed_lies_still() -> None:
    """A position that never changes (frozen marker) cannot hold the key for the whole deadline."""
    clock, player, model = _session(3, SimProfile(speed_px_s=20.0))

    class Frozen:
        def latest(self):
            sample = player.latest()
            return None if sample is None else type(sample)(START_X, sample.y, sample.seq, sample.captured_at)

    walker = HorizontalWalker(Frozen(), player, WalkTuning(tol_px=TOL_PX, stuck_s=10.0), clock=clock, model=model)
    started = clock.now()
    outcome = walker.walk(START_X + 12.0, deadline=Deadline.after(6.0, clock))
    assert outcome.result is WalkResult.STUCK
    assert clock.now() - started < 2.0  # 12 px at the 12 px/s floor + reaction + margin
    assert not player.held


@pytest.mark.parametrize("seed", [0, 1])
def test_tap_jitter_is_deterministic_for_a_seeded_walker(seed: int) -> None:
    def run() -> float:
        clock, player, model = _session(seed, SimProfile(speed_px_s=20.0))
        return _walk(clock, player, model, START_X + 3.0).elapsed_s

    assert run() == run()


def test_a_noisy_speed_cannot_drag_stop_s_out_of_range() -> None:
    """A 2-frame speed (one pixel of rounding) or a negative estimate never drives stop_s to the floor."""
    walker = HorizontalWalker(None, None, clock=FakeClock(), model=WalkModel(stop_s=0.15))  # type: ignore[arg-type]
    from maple_agent.movement.types import PositionSample
    from maple_agent.movement.walker import _Run  # noqa: PLC2701 (seeds one run's state; no public path reaches it)
    from maple_core.timing import NEVER

    s = PositionSample(100.0, 50.0, 1, 0.0)
    run = _Run(110.0, s, s, Deadline.after(1.0, FakeClock()), NEVER, 0.0)
    run.track.extend([s, s])  # only 2 frames: not learned
    run.coast, run.speed, run.release_age_s = 1.0, 40.0, 0.08
    walker._learn_stop(run)
    assert walker.model.stop_s == 0.15
    run.track.append(s)  # 3 frames: learned, but the negative observation is clamped first
    walker._learn_stop(run)
    assert walker.model.stop_s == pytest.approx(0.15 + 0.2 * (0.02 - 0.15))  # one EMA step toward the floor
