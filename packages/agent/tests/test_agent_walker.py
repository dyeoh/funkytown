"""HorizontalWalker against the physics fake: convergence, failure modes, key safety."""

from __future__ import annotations

import pytest
from maple_agent.movement import HorizontalWalker, PositionSample, WalkResult, WalkTuning, clamp_target
from maple_agent.movement.sim import FAST, LAGGY_VM, SLOW, SimPlayer, SimProfile
from maple_core.errors import AbortedError
from maple_core.timing import AbortToken, Deadline, FakeClock

START_X = 200.0
DISTANCES = (-120.0, -40.0, -9.0, -4.0, -2.5, 0.0, 3.0, 5.0, 8.0, 15.0, 60.0, 150.0)
WARMUP_S = 0.2  # let the sim deliver its first frames
REST_S = 0.5  # after the walk, let any coast finish before checking the truth


def _setup(profile: SimProfile, seed: int = 0, x: float = START_X) -> tuple[FakeClock, SimPlayer, HorizontalWalker]:
    clock = FakeClock()
    player = SimPlayer(clock, x, profile=profile, seed=seed)
    clock.advance(WARMUP_S)
    return clock, player, HorizontalWalker(player, player, clock=clock)


def _deadline(clock: FakeClock, distance: float, profile: SimProfile) -> Deadline:
    return Deadline.after(abs(distance) / profile.speed_px_s + 3.0, clock)


@pytest.mark.parametrize("profile", [SimProfile(), FAST, SLOW, LAGGY_VM], ids=["default", "fast", "slow", "laggy"])
@pytest.mark.parametrize("distance", DISTANCES)
def test_walk_arrives_within_tolerance(profile: SimProfile, distance: float) -> None:
    for seed in range(5):
        clock, player, walker = _setup(profile, seed)
        target = START_X + distance
        outcome = walker.walk(target, deadline=_deadline(clock, distance, profile))
        clock.advance(REST_S)
        assert outcome.result is WalkResult.ARRIVED, (seed, outcome)
        # tolerance on the minimap pixel the walker saw, plus half a pixel of rounding
        assert abs(player.true_x - target) <= walker.tuning.tol_px + 0.5, (seed, outcome)
        assert not player.held


def test_already_there_does_not_press() -> None:
    _clock, player, walker = _setup(SimProfile())
    outcome = walker.walk(START_X + 1.0)
    assert outcome.result is WalkResult.ARRIVED
    assert outcome.holds == outcome.pulses == 0
    assert player.presses == 0


def test_long_walk_is_one_hold_on_a_clean_feed() -> None:
    clock, _player, walker = _setup(SimProfile())
    outcome = walker.walk(START_X + 100.0, deadline=Deadline.after(8.0, clock))
    assert outcome.result is WalkResult.ARRIVED
    assert outcome.holds == 1
    assert outcome.speed_px_s == pytest.approx(30.0, rel=0.05)
    assert outcome.coast_px is not None


def test_platform_edge_is_reported_and_keys_released() -> None:
    clock, player, walker = _setup(SimProfile(platform=(100.0, 230.0)))
    outcome = walker.walk(START_X + 80.0, deadline=Deadline.after(6.0, clock))
    assert outcome.result is WalkResult.EDGE
    assert not player.held


def test_bounds_keep_the_target_on_the_platform() -> None:
    clock, player, walker = _setup(SimProfile(platform=(100.0, 230.0)))
    outcome = walker.walk(START_X + 80.0, bounds=(100.0, 230.0), deadline=Deadline.after(6.0, clock))
    assert outcome.result is WalkResult.ARRIVED
    assert outcome.target_x == pytest.approx(230.0 - walker.tuning.tol_px)
    clock.advance(REST_S)
    assert player.true_y == pytest.approx(50.0)


def test_wall_is_stuck_not_a_hang() -> None:
    clock, player, walker = _setup(SimProfile(walls=(0.0, 205.0)))
    outcome = walker.walk(START_X + 60.0, deadline=Deadline.after(6.0, clock))
    assert outcome.result in {WalkResult.STUCK, WalkResult.GAVE_UP}
    assert outcome.elapsed_s < 3.0
    assert not player.held


def test_standing_at_a_wall_with_taps_is_stuck() -> None:
    clock, player, walker = _setup(SimProfile(walls=(0.0, START_X)))
    outcome = walker.walk(START_X + 4.0, deadline=Deadline.after(6.0, clock))
    assert outcome.result is WalkResult.STUCK
    assert outcome.pulses >= 2
    assert not player.held


def test_no_position_returns_without_pressing() -> None:
    clock = FakeClock()
    player = SimPlayer(clock, START_X)
    player.feed_alive = False
    outcome = HorizontalWalker(player, player, clock=clock).walk(START_X + 50.0)
    assert outcome.result is WalkResult.NO_POSITION
    assert outcome.error_px is None
    assert player.presses == 0


def test_feed_stall_mid_hold_releases_the_key_quickly() -> None:
    clock, player, walker = _setup(SimProfile())

    class StallAfter:
        """Feed that freezes after the walker has read a few frames."""

        def __init__(self) -> None:
            self.reads = 0

        def latest(self) -> PositionSample | None:
            self.reads += 1
            if self.reads > 60:
                player.feed_alive = False
            return player.latest()

    stalling = HorizontalWalker(StallAfter(), player, clock=clock)
    outcome = stalling.walk(START_X + 120.0, deadline=Deadline.after(3.0, clock))
    assert outcome.result is WalkResult.TIMEOUT
    assert outcome.stalls >= 1
    assert not player.held
    assert walker.tuning.max_sample_age_s < 0.2


def test_deadline_expiry_is_timeout() -> None:
    clock, player, walker = _setup(SLOW)
    outcome = walker.walk(START_X + 150.0, deadline=Deadline.after(1.0, clock))
    assert outcome.result is WalkResult.TIMEOUT
    assert not player.held


def test_abort_raises_and_releases_keys() -> None:
    clock, player, _walker = _setup(SimProfile())
    token = AbortToken()

    class FireMidWalk:
        def __init__(self) -> None:
            self.reads = 0

        def latest(self) -> PositionSample | None:
            self.reads += 1
            if self.reads == 30:
                token.fire("lie detector")
            return player.latest()

    walker = HorizontalWalker(FireMidWalk(), player, clock=clock)
    with pytest.raises(AbortedError, match="lie detector"):
        walker.walk(START_X + 100.0, abort=token)
    assert not player.held


def test_gives_up_after_the_move_budget() -> None:
    clock, player, _walker = _setup(SimProfile())
    tight = HorizontalWalker(player, player, WalkTuning(tol_px=0.1, max_moves=2), clock=clock)
    outcome = tight.walk(START_X + 30.4, deadline=Deadline.after(5.0, clock))
    assert outcome.result is WalkResult.GAVE_UP
    assert outcome.holds + outcome.pulses == 2


def test_expected_speed_is_used_before_the_hold_measures_one() -> None:
    clock, player, _walker = _setup(SimProfile())
    tuned = HorizontalWalker(player, player, WalkTuning(expected_speed_px_s=30.0), clock=clock)
    outcome = tuned.walk(START_X + 8.0)
    assert outcome.result is WalkResult.ARRIVED


def test_log_line_per_walk() -> None:
    clock, player, _walker = _setup(SimProfile())
    lines: list[str] = []
    HorizontalWalker(player, player, clock=clock, log=lines.append).walk(START_X + 20.0)
    assert len(lines) == 1
    assert lines[0].startswith("walk arrived")


@pytest.mark.parametrize(
    ("target", "bounds", "expected"),
    [
        (50.0, None, 50.0),
        (50.0, (0.0, 100.0), 50.0),
        (-5.0, (0.0, 100.0), 2.0),
        (120.0, (0.0, 100.0), 98.0),
        (10.0, (40.0, 43.0), 41.5),
    ],
)
def test_clamp_target(target: float, bounds: tuple[float, float] | None, expected: float) -> None:
    assert clamp_target(target, bounds, 2.0) == pytest.approx(expected)
