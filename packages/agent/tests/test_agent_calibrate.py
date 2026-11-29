"""measure_walk recovers the sim's speed and gives a stop_s the walker can use."""

from __future__ import annotations

import pytest
from maple_agent.movement import HorizontalWalker, PositionSample, WalkResult, WalkTuning
from maple_agent.movement.calibrate import CalibrationError, measure_walk
from maple_agent.movement.sim import SLOW, SimPlayer, SimProfile
from maple_core.timing import Deadline, FakeClock


def _player(profile: SimProfile) -> tuple[FakeClock, SimPlayer]:
    clock = FakeClock()
    player = SimPlayer(clock, 200.0, profile=profile)
    clock.advance(0.2)
    return clock, player


@pytest.mark.parametrize("direction", [1, -1])
def test_measures_speed_and_stop(direction: int) -> None:
    clock, player = _player(SimProfile())
    m = measure_walk(player, player, direction, clock=clock)
    assert m.speed_px_s == pytest.approx(30.0 * direction, rel=0.1)
    assert 0.0 < m.stop_s < 0.2
    assert not player.held


def test_measured_stop_s_tunes_a_walker() -> None:
    clock, player = _player(SLOW)
    m = measure_walk(player, player, 1, clock=clock)
    walker = HorizontalWalker(player, player, WalkTuning(stop_s=m.stop_s), clock=clock)
    outcome = walker.walk(150.0, deadline=Deadline.after(8.0, clock))
    assert outcome.result is WalkResult.ARRIVED


def test_no_movement_is_an_error() -> None:
    clock, player = _player(SimProfile(walls=(0.0, 200.0)))
    with pytest.raises(CalibrationError, match="did not move"):
        measure_walk(player, player, 1, clock=clock)
    assert not player.held


def test_no_frames_is_an_error() -> None:
    clock, player = _player(SimProfile())
    player.feed_alive = False

    class Empty:
        def latest(self) -> PositionSample | None:
            return None

    with pytest.raises(CalibrationError, match="frames"):
        measure_walk(Empty(), player, 1, clock=clock)


def test_never_stopping_is_an_error() -> None:
    clock, player = _player(SimProfile())
    seq = iter(range(1, 10_000))

    class Drifting:
        """Keeps moving after release (conveyor, knock-back)."""

        def latest(self) -> PositionSample | None:
            n = next(seq)
            return PositionSample(float(n), 50.0, n, clock.now())

    with pytest.raises(CalibrationError, match="did not stop"):
        measure_walk(Drifting(), player, 1, clock=clock)


def test_frozen_frame_timestamps_are_a_calibration_error() -> None:
    clock = FakeClock()
    player = SimPlayer(clock, 100.0)

    class FrozenClockFeed:
        """New frames (seq, x advance) that all carry the same capture time."""

        def latest(self) -> PositionSample | None:
            sample = player.latest()
            if sample is None:
                return None
            return PositionSample(sample.x, sample.y, sample.seq, 0.0)

    with pytest.raises(CalibrationError, match="timestamps"):
        measure_walk(FrozenClockFeed(), player, 1, clock=clock)
    assert not player.held
