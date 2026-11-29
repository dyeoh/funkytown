"""Measure a class's walking constants on the live game (or the sim).

``measure_walk`` holds one arrow key, measures steady walking speed from the
frames, releases, and measures how far the player keeps going. The result's
``stop_s`` is the value for ``WalkTuning.stop_s``; run it a few times each
way and take the median.
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep

from .types import KeyActuator, PositionSample, PositionSource, direction_key

POLL_S = 0.004
STILL_PX = 0.5
STILL_FRAMES = 3  # unchanged frames in a row = stopped
STOP_WAIT_S = 1.0  # longest coast we wait for


class CalibrationError(RuntimeError):
    """The walk could not be measured (no frames, or the player did not move)."""


@dataclass(frozen=True, slots=True)
class WalkMeasurement:
    """Speed and stopping behaviour of one hold-and-release."""

    speed_px_s: float  # steady walking speed (signed: + right)
    release_x: float  # estimated true x at the moment the key was released
    stop_x: float  # where the player came to rest
    stop_s: float  # (stop_x - release_x) / speed: latency + coast as walking time


def measure_walk(
    source: PositionSource,
    keys: KeyActuator,
    direction: int,
    *,
    hold_s: float = 0.8,
    clock: Clock = SYSTEM_CLOCK,
    abort: AbortToken = NEVER,
) -> WalkMeasurement:
    """Hold ``direction`` for ``hold_s`` then release; measure speed and stop distance.

    Needs room to walk ``hold_s`` seconds plus the coast in that direction.
    """
    key = direction_key(direction)
    samples: list[PositionSample] = []
    keys.press(key)
    try:
        _collect(source, samples, Deadline.after(hold_s, clock), abort, clock)
    finally:
        keys.release(key)
    released_at = clock.now()
    speed = _steady_speed(samples)
    last = samples[-1]
    release_x = last.x + speed * (released_at - last.captured_at)
    stop_x = _wait_still(source, last.seq, Deadline.after(STOP_WAIT_S, clock), abort, clock)
    return WalkMeasurement(speed, release_x, stop_x, (stop_x - release_x) / speed)


def _collect(
    source: PositionSource, out: list[PositionSample], until: Deadline, abort: AbortToken, clock: Clock
) -> None:
    while not until.expired:
        sample = source.latest()
        if sample is not None and (not out or sample.seq > out[-1].seq):
            out.append(sample)
        sleep(POLL_S, abort, clock)


def _steady_speed(samples: list[PositionSample]) -> float:
    """Speed over the second half of the hold (after acceleration)."""
    if len(samples) < 4:  # noqa: PLR2004 - two per half at least
        raise CalibrationError(f"only {len(samples)} frames during the hold")
    half = samples[len(samples) // 2 :]
    dt = half[-1].captured_at - half[0].captured_at
    if dt <= 0:
        raise CalibrationError("frame timestamps do not advance")
    speed = (half[-1].x - half[0].x) / dt
    if abs(speed) < STILL_PX / dt:
        raise CalibrationError("the player did not move while the key was held")
    return speed


def _wait_still(source: PositionSource, after_seq: int, until: Deadline, abort: AbortToken, clock: Clock) -> float:
    still = 0
    last_x: float | None = None
    seq = after_seq
    while not until.expired:
        sample = source.latest()
        if sample is not None and sample.seq > seq:
            seq = sample.seq
            still = still + 1 if last_x is not None and abs(sample.x - last_x) < STILL_PX else 0
            last_x = sample.x
            if still >= STILL_FRAMES:
                return sample.x
        sleep(POLL_S, abort, clock)
    raise CalibrationError("the player did not stop after release")
