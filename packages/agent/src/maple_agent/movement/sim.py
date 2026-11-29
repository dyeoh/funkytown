"""A 1-D physics fake of the player as seen on the minimap, for tests and tuning.

``SimPlayer`` is both the ``KeyActuator`` and the ``PositionSource``, driven
by a ``FakeClock`` (``maple_core.timing.sleep`` advances it), so a walk runs
in microseconds and is fully deterministic for a given seed.

It models what made the legacy walker hard to get right: input latency,
acceleration and coasting, frames captured at a fixed rate and read late,
dropped frames, whole-pixel minimap positions, platform edges (fall) and
walls (stop).
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from maple_core.timing import FakeClock

from .types import LEFT_KEY, RIGHT_KEY, PositionSample

STEP_S = 0.001  # integration step
FALL_PX_S = 60.0  # how fast y grows once off the platform
MOVING_PX_S = 1e-6  # speed below this is standing still


@dataclass(frozen=True, slots=True)
class SimProfile:
    """Physics and capture constants (minimap pixels, seconds)."""

    speed_px_s: float = 30.0
    accel_s: float = 0.04  # standstill -> full speed
    decel_s: float = 0.06  # full speed -> standstill after release
    input_latency_s: float = 0.02  # key change -> game reacts
    frame_interval_s: float = 1 / 30
    capture_latency_s: float = 0.03  # frame grabbed -> position readable
    drop_rate: float = 0.0  # fraction of frames lost
    quantize: bool = True  # minimap positions are whole pixels
    platform: tuple[float, float] | None = None  # walking past either end falls
    walls: tuple[float, float] | None = None  # cannot walk past either end
    frame_jitter_s: float = 0.0  # each frame lands up to this early or late (OS scheduling)
    turnaround_s: float = 0.0  # facing the other way first: no acceleration for this long
    input_jitter_s: float = 0.0  # each key change lands this much earlier or later (VM scheduling)
    anim_lock_prob: float = 0.0  # a walk started after a pause hits an attack animation this often
    anim_lock_s: float = 0.0  # ...which ignores movement for this long


# Profiles used by the tests: a quick class on a smooth host, a slow class, and a laggy VM.
FAST = SimProfile(speed_px_s=45.0, accel_s=0.03, decel_s=0.05)
SLOW = SimProfile(speed_px_s=18.0, accel_s=0.05, decel_s=0.08)
LAGGY_VM = SimProfile(
    speed_px_s=30.0,
    input_latency_s=0.05,
    frame_interval_s=1 / 15,
    capture_latency_s=0.06,
    drop_rate=0.2,
    frame_jitter_s=0.015,
    turnaround_s=0.05,
)
# Maple2 (Hyper-V VM, Hayato) as measured live on 2026-11-29: about 16 fps read
# late, slow walk, input that lands 80-150 ms later, and attack animations that
# lock movement at the start of some walks. Reproduces the live drift after
# "arrived", coast=0 on holds and the pulse ping-pong of the first walker.
HYPERV_HAYATO = SimProfile(
    speed_px_s=20.0,
    accel_s=0.04,
    decel_s=0.075,
    input_latency_s=0.115,
    input_jitter_s=0.035,
    frame_interval_s=1 / 16,
    capture_latency_s=0.08,
    frame_jitter_s=0.018,
    drop_rate=0.08,
    turnaround_s=0.05,
    anim_lock_prob=0.14,
    anim_lock_s=0.42,
)
ANIM_LOCK_AFTER_IDLE_S = 0.5  # only a press after this long without keys starts a "new walk"


class SimPlayer:
    """Simulated player: press/release keys, read minimap positions."""

    START_Y = 50.0  # default standing height (minimap px)

    def __init__(
        self, clock: FakeClock, x: float, y: float = START_Y, profile: SimProfile | None = None, seed: int = 0
    ):
        self._clock = clock
        self.profile = profile or SimProfile()
        self._rng = random.Random(seed)
        self._t = clock.now()
        self._x = x
        self._y = y
        self._v = 0.0
        self._facing = 0  # -1 left, +1 right, 0 not yet
        self._turn_until = self._t
        self._lock_until = self._t
        self._idle_since: float | None = self._t  # no key held since (None while one is)
        self._held: set[str] = set()
        self._pending: list[tuple[float, str, bool]] = []  # (effective time, key, down)
        self._effective: set[str] = set()
        self._frames: list[PositionSample] = []
        self._next_frame_at = self._t
        self._seq = 0
        self.presses = 0
        self.feed_alive = True  # set False to stop delivering frames (capture stall)

    # -- KeyActuator --------------------------------------------------------

    def press(self, key: str) -> None:
        """Key down; the game sees it after the input latency."""
        self._advance()
        self._maybe_anim_lock()
        self._held.add(key)
        self._idle_since = None
        self.presses += 1
        self._queue(key, down=True)

    def release(self, key: str) -> None:
        """Key up; the game sees it after the input latency."""
        self._advance()
        self._held.discard(key)
        if not self._held:
            self._idle_since = self._clock.now()
        self._queue(key, down=False)

    def _queue(self, key: str, *, down: bool) -> None:
        """Schedule a key change after a jittered latency, never ahead of an earlier change."""
        jitter = self.profile.input_jitter_s
        at = self._clock.now() + self.profile.input_latency_s + self._rng.uniform(-jitter, jitter)
        if self._pending:
            at = max(at, self._pending[-1][0])
        self._pending.append((at, key, down))

    def _maybe_anim_lock(self) -> None:
        """A walk starting after a pause may land in an attack animation that ignores movement."""
        p = self.profile
        idle = self._idle_since is not None and self._clock.now() - self._idle_since >= ANIM_LOCK_AFTER_IDLE_S
        if idle and p.anim_lock_prob > 0 and self._rng.random() < p.anim_lock_prob:
            self._lock_until = self._clock.now() + p.input_latency_s + p.anim_lock_s

    @property
    def held(self) -> frozenset[str]:
        """Keys currently down from the caller's side."""
        return frozenset(self._held)

    # -- PositionSource -----------------------------------------------------

    def latest(self) -> PositionSample | None:
        """Newest frame whose capture latency has elapsed."""
        self._advance()
        ready = self._clock.now() - self.profile.capture_latency_s
        for frame in reversed(self._frames):
            if frame.captured_at <= ready:
                return frame
        return None

    # -- truth (for assertions) ----------------------------------------------

    @property
    def true_x(self) -> float:
        """Exact x right now."""
        self._advance()
        return self._x

    @property
    def true_y(self) -> float:
        """Exact y right now."""
        self._advance()
        return self._y

    @property
    def moving(self) -> bool:
        """True while the player still has speed."""
        self._advance()
        return abs(self._v) > MOVING_PX_S

    # -- physics --------------------------------------------------------------

    def _advance(self) -> None:
        now = self._clock.now()
        while self._t + STEP_S <= now:
            self._t += STEP_S
            self._apply_keys()
            self._step()
            self._maybe_capture()

    def _apply_keys(self) -> None:
        due = [p for p in self._pending if p[0] <= self._t]
        self._pending = [p for p in self._pending if p[0] > self._t]
        for _at, key, down in due:
            if down:
                self._effective.add(key)
            else:
                self._effective.discard(key)

    def _step(self) -> None:
        p = self.profile
        if self._off_platform():
            self._y += FALL_PX_S * STEP_S
            return
        want = p.speed_px_s * ((RIGHT_KEY in self._effective) - (LEFT_KEY in self._effective))
        want = self._after_turnaround(want)
        if self._t < self._lock_until:
            want = 0.0
        rate = p.speed_px_s / (p.accel_s if want != 0 else p.decel_s) * STEP_S
        if abs(want - self._v) <= rate:
            self._v = want
        else:
            self._v += rate if want > self._v else -rate
        self._x += self._v * STEP_S
        self._hit_walls()

    def _after_turnaround(self, want: float) -> float:
        """Hold back acceleration while the character turns to face the other way."""
        if want == 0:
            return want
        direction = 1 if want > 0 else -1
        if direction != self._facing:
            if self._facing != 0:
                self._turn_until = self._t + self.profile.turnaround_s
            self._facing = direction
        return 0.0 if self._t < self._turn_until else want

    def _off_platform(self) -> bool:
        plat = self.profile.platform
        return plat is not None and not plat[0] <= self._x <= plat[1]

    def _hit_walls(self) -> None:
        walls = self.profile.walls
        if walls is None:
            return
        if self._x < walls[0] or self._x > walls[1]:
            self._x = min(max(self._x, walls[0]), walls[1])
            self._v = 0.0

    def _maybe_capture(self) -> None:
        if self._t < self._next_frame_at:
            return
        jitter = self.profile.frame_jitter_s
        self._next_frame_at += self.profile.frame_interval_s + self._rng.uniform(-jitter, jitter)
        if not self.feed_alive or self._rng.random() < self.profile.drop_rate:
            return
        x, y = (round(self._x), round(self._y)) if self.profile.quantize else (self._x, self._y)
        self._seq += 1
        self._frames.append(PositionSample(float(x), float(y), self._seq, self._t))
        del self._frames[:-8]
