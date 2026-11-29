# Vendored from packages/agent/src/maple_agent/movement/walker.py (monorepo port/movement@1356a6ae).
# Do not edit here: change it in the monorepo and re-copy.
"""Closed-loop horizontal walking to a minimap x (replaces legacy ``MicroWalker``).

One small controller instead of probes, opposite-key brakes, cautious
clamps, EMA velocity/latency/deceleration learning, re-taps and an 8-step
loop. Each move is one of two primitives, always followed by a settle:

* **HOLD** (far from the target): hold the arrow key and release when the
  remaining distance is what the player still travels after release,
  ``speed * (frame age + stop_s)``. Speed is measured over this hold's own
  frames, so it adapts to the map's minimap scale without any learned state.
* **PULSE** (near the target): a timed tap. Its length adapts within the
  walk from what the previous tap did: doubled if it moved nothing (the game
  did not register it, common on VMs), halved if it overshot, grown if it
  fell short. Waiting for a frame to show movement instead overshoots badly
  on a laggy feed, where the first moving frame arrives 150 ms late.
* **SETTLE**: keys up, wait for ``settle_frames`` new frames with no movement
  (and ``settle_min_s``) before trusting the position.

Frame drops are handled by gating on ``PositionSample.seq`` (only a new frame
counts) and on its age: when the feed goes stale while a key is held, the
key is released and the walker settles, so a stall can never turn into a
long blind run. Keys are always released on return, error or abort.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from .timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep
from .types import KeyActuator, PositionSample, PositionSource, direction_key

STILL_PX = 0.5  # a frame-to-frame change below this counts as standing still
SPEED_MIN_FRAMES = 2  # the speed window never drops below this many frames


def _no_log(_msg: str) -> None:
    """Default logger: discard."""


class WalkResult(Enum):
    """How a walk ended."""

    ARRIVED = "arrived"  # settled within tol_px of the target
    EDGE = "edge"  # the player dropped (walked off a platform edge)
    STUCK = "stuck"  # holding the key did not move the player (wall, stun, lost input)
    GAVE_UP = "gave_up"  # move budget spent, still outside tolerance
    TIMEOUT = "timeout"  # deadline passed or the position feed went stale
    NO_POSITION = "no_position"  # no fresh position to start from


@dataclass(frozen=True, slots=True)
class WalkTuning:
    """Per-class walking constants (minimap pixels and seconds).

    ``stop_s`` is the one class-specific number: how far the player keeps
    going after the release decision, expressed as time at walking speed
    (input latency + coast). Being a time, it does not change with the map's
    minimap scale. Measure it with ``calibrate.measure_walk``.
    """

    tol_px: float = 2.0  # arrive when within this of the target
    near_px: float = 6.0  # closer than this: PULSE instead of HOLD
    stop_s: float = 0.08  # latency + coast after release, in seconds of walking
    expected_speed_px_s: float | None = None  # prior speed until this hold measures its own
    speed_window_s: float = 0.1  # speed = displacement over the newest frames within this window
    min_speed_dt_s: float = 0.03  # need at least this much frame time to trust a speed
    max_sample_age_s: float = 0.15  # an older frame is too stale to steer by
    poll_s: float = 0.004  # how often to look for a new frame
    pulse_s: float = 0.04  # first tap length of a walk (adapted per walk from what taps move)
    pulse_min_s: float = 0.02  # shortest tap the game registers
    pulse_max_s: float = 0.25
    settle_frames: int = 2  # unchanged new frames needed to call the player stopped
    settle_min_s: float = 0.06
    settle_max_s: float = 0.5  # stop waiting for stillness (slopes, mobs pushing)
    stuck_s: float = 0.3  # holding this long without gaining stuck_px = stuck
    stuck_px: float = 1.0
    edge_drop_px: float = 5.0  # y increase from the start that means a fall
    max_moves: int = 6  # HOLD/PULSE budget per walk
    max_stalls: int = 2  # holds in a row cut short by a stale feed, no fresh frame between: feed lost
    max_crossings: int = 2  # shortest-tap pulses that jump across the target before giving up
    timeout_s: float = 6.0  # default walk deadline
    first_sample_s: float = 0.5  # wait this long for the first fresh frame


@dataclass(frozen=True, slots=True)
class WalkOutcome:
    """Result and telemetry of one walk."""

    result: WalkResult
    target_x: float
    start_x: float | None
    end_x: float | None
    holds: int
    pulses: int
    stalls: int  # holds cut short because the position feed went stale
    elapsed_s: float
    speed_px_s: float | None  # last measured walking speed
    coast_px: float | None  # distance from the last HOLD release decision to standstill

    @property
    def error_px(self) -> float | None:
        """Signed distance left to the target (positive = target is to the right)."""
        if self.end_x is None:
            return None
        return self.target_x - self.end_x


@dataclass
class _Run:
    """Mutable state of one walk."""

    target: float
    start: PositionSample
    last: PositionSample
    deadline: Deadline
    abort: AbortToken
    started_at: float
    held: str | None = None
    holds: int = 0
    pulses: int = 0
    stalls: int = 0  # holds cut short by a stale feed (not counted against max_moves; see max_stalls)
    stall_streak: int = 0  # stalls since the last fresh frame
    crossings: int = 0  # pulses at pulse_min_s that landed across the target, outside tolerance
    pulse_s: float = 0.0
    pulse_from: float = 0.0
    pulsed: bool = False  # the last move was a PULSE (judge it in _settle), not a HOLD
    speed: float | None = None
    release_x: float | None = None
    coast: float | None = None
    track: deque[PositionSample] = field(default_factory=lambda: deque[PositionSample]())

    @property
    def moves(self) -> int:
        return self.holds + self.pulses - self.stalls


def clamp_target(target_x: float, bounds: tuple[float, float] | None, margin: float) -> float:
    """Keep the target ``margin`` inside the platform ``bounds`` (or its middle if too narrow)."""
    if bounds is None:
        return target_x
    lo, hi = bounds
    if hi - lo <= 2 * margin:
        return (lo + hi) / 2
    return min(max(target_x, lo + margin), hi - margin)


class HorizontalWalker:
    """Walks the player to a minimap x with HOLD / PULSE / SETTLE (see module doc)."""

    def __init__(
        self,
        source: PositionSource,
        keys: KeyActuator,
        tuning: WalkTuning | None = None,
        clock: Clock = SYSTEM_CLOCK,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._source = source
        self._keys = keys
        self._t = tuning or WalkTuning()
        self._clock = clock
        self._log = log or _no_log

    @property
    def tuning(self) -> WalkTuning:
        """The constants this walker uses."""
        return self._t

    def walk(
        self,
        target_x: float,
        *,
        bounds: tuple[float, float] | None = None,
        deadline: Deadline | None = None,
        abort: AbortToken = NEVER,
    ) -> WalkOutcome:
        """Walk to ``target_x`` (clamped into ``bounds``, the platform's x range, if given).

        Raises ``AbortedError`` if ``abort`` fires; keys are released first.
        """
        started = self._clock.now()
        budget = deadline or Deadline.after(self._t.timeout_s, self._clock)
        target = clamp_target(target_x, bounds, self._t.tol_px)
        first = self._next_sample(None, budget.sub(self._t.first_sample_s), abort)
        if first is None:
            return WalkOutcome(WalkResult.NO_POSITION, target, None, None, 0, 0, 0, 0.0, None, None)
        run = _Run(target, first, first, budget, abort, started, pulse_s=self._t.pulse_s)
        try:
            result = self._control(run)
        finally:
            self._release(run)
        outcome = self._outcome(run, result)
        self._log(
            f"walk {outcome.result.value}: {first.x:.1f} -> {run.last.x:.1f} (target {target:.1f}, "
            f"{run.holds} hold/{run.pulses} pulse, {outcome.elapsed_s * 1000:.0f} ms)"
        )
        return outcome

    def _outcome(self, run: _Run, result: WalkResult) -> WalkOutcome:
        elapsed = self._clock.now() - run.started_at
        return WalkOutcome(
            result,
            run.target,
            run.start.x,
            run.last.x,
            run.holds,
            run.pulses,
            run.stalls,
            elapsed,
            run.speed,
            run.coast,
        )

    def _control(self, run: _Run) -> WalkResult:
        """Alternate move + settle until within tolerance or out of budget."""
        while True:
            error = run.target - run.last.x
            if abs(error) <= self._t.tol_px:
                return WalkResult.ARRIVED
            if run.deadline.expired:
                return WalkResult.TIMEOUT
            if run.moves >= self._t.max_moves:
                return WalkResult.GAVE_UP
            direction = 1 if error > 0 else -1
            move = self._hold if abs(error) > self._t.near_px else self._pulse
            ended = move(run, direction)
            if ended is None:
                ended = self._settle(run)
            if ended is not None:
                return ended

    # -- primitives -------------------------------------------------------

    def _hold(self, run: _Run, direction: int) -> WalkResult | None:
        """Hold toward the target; release so the coast ends on it."""
        run.holds += 1
        run.pulsed = False
        run.track.clear()
        run.track.append(run.last)
        run.release_x = None
        progress_at = self._clock.now()
        progress_x = run.last.x
        self._press(run, direction)
        while True:
            sample = self._next_sample(run.last.seq, run.deadline.sub(self._t.max_sample_age_s), run.abort)
            if sample is None:  # no fresh frame: never keep walking blind, settle instead
                self._release(run)
                run.stalls += 1
                run.stall_streak += 1
                if run.deadline.expired:
                    return WalkResult.TIMEOUT
                return WalkResult.NO_POSITION if run.stall_streak >= self._t.max_stalls else None
            run.last = sample
            run.stall_streak = 0
            if self._fell(run):
                return WalkResult.EDGE
            self._track(run, sample)
            if self._should_release(run, direction, sample):
                self._release(run)
                run.release_x = sample.x
                return None
            if direction * (sample.x - progress_x) >= self._t.stuck_px:
                progress_at, progress_x = self._clock.now(), sample.x
            elif self._clock.now() - progress_at >= self._t.stuck_s:
                return WalkResult.STUCK  # no progress for stuck_s: wall, rope, stun

    def _pulse(self, run: _Run, direction: int) -> WalkResult | None:
        """Tap toward the target for ``run.pulse_s`` (adapted per walk by ``_judge_pulse``)."""
        run.pulses += 1
        run.pulsed = True
        run.release_x = None
        run.pulse_from = run.last.x
        self._press(run, direction)
        try:
            sleep(run.pulse_s, run.abort, self._clock)
        finally:
            self._release(run)
        return None

    def _settle(self, run: _Run) -> WalkResult | None:
        """Keys up; wait until the player has stopped, then judge the move."""
        released_at = self._clock.now()
        still = 0
        limit = run.deadline.sub(self._t.settle_max_s)
        while not self._is_settled(still, released_at):
            sample = self._next_sample(run.last.seq, limit, run.abort)
            if sample is None:
                break
            still = still + 1 if abs(sample.x - run.last.x) < STILL_PX else 0
            run.last = sample
            run.stall_streak = 0
            if self._fell(run):
                return WalkResult.EDGE
        if run.pulsed:
            return self._judge_pulse(run)
        if run.release_x is not None:  # a stalled HOLD has no release point to measure coast from
            run.coast = abs(run.last.x - run.release_x)
        return None

    def _judge_pulse(self, run: _Run) -> WalkResult | None:
        """Adapt the next tap from what this one did; a full-length tap that moves nothing is stuck.

        A tap that moved nothing doubles (the game did not register it); one
        that overshot is halved; one that fell short grows in proportion.
        """
        need = run.target - run.pulse_from
        moved = (run.last.x - run.pulse_from) * (1 if need > 0 else -1)
        if self._crossed_at_min_tap(run, need):
            run.crossings += 1
            if run.crossings >= self._t.max_crossings:
                return WalkResult.GAVE_UP  # the shortest tap overshoots: no tap can land inside tol
        if abs(run.last.x - run.pulse_from) < STILL_PX:
            if run.pulse_s >= self._t.pulse_max_s:
                return WalkResult.STUCK
            run.pulse_s = min(run.pulse_s * 2, self._t.pulse_max_s)
            return None
        if moved > abs(need) + self._t.tol_px:
            run.pulse_s = max(run.pulse_s / 2, self._t.pulse_min_s)
        elif 0 < moved < abs(need) - self._t.tol_px:
            run.pulse_s = min(run.pulse_s * min(2.0, abs(need) / moved), self._t.pulse_max_s)
        return None

    # -- helpers ----------------------------------------------------------

    def _crossed_at_min_tap(self, run: _Run, need: float) -> bool:
        """The shortest tap carried the player past the target and out of tolerance."""
        error = run.target - run.last.x
        crossed = error * need < 0 and abs(error) > self._t.tol_px
        return crossed and run.pulse_s <= self._t.pulse_min_s

    def _is_settled(self, still: int, released_at: float) -> bool:
        waited = self._clock.now() - released_at
        return still >= self._t.settle_frames and waited >= self._t.settle_min_s

    def _should_release(self, run: _Run, direction: int, sample: PositionSample) -> bool:
        """Release once the remaining distance is what the player covers after release."""
        remaining = direction * (run.target - sample.x)
        if remaining <= 0:
            return True
        speed = run.speed
        if speed is None or direction * speed <= 0:
            speed = self._t.expected_speed_px_s
        if speed is None:
            return remaining <= self._t.tol_px
        age = max(0.0, self._clock.now() - sample.captured_at)
        return remaining <= abs(speed) * (age + self._t.stop_s)

    def _track(self, run: _Run, sample: PositionSample) -> None:
        """Speed over the newest frames within ``speed_window_s`` (frame time, not read time)."""
        run.track.append(sample)
        window = self._t.speed_window_s
        while len(run.track) > SPEED_MIN_FRAMES and sample.captured_at - run.track[1].captured_at >= window:
            run.track.popleft()
        oldest = run.track[0]
        dt = sample.captured_at - oldest.captured_at
        if dt >= self._t.min_speed_dt_s:
            run.speed = (sample.x - oldest.x) / dt

    def _fell(self, run: _Run) -> bool:
        return run.last.y - run.start.y > self._t.edge_drop_px

    def _next_sample(self, after_seq: int | None, limit: Deadline, abort: AbortToken) -> PositionSample | None:
        """The next frame newer than ``after_seq`` and fresh enough to steer by, or None at ``limit``."""
        while True:
            sample = self._source.latest()
            if sample is not None and self._is_fresh(sample, after_seq):
                return sample
            if limit.expired:
                return None
            sleep(min(self._t.poll_s, max(limit.remaining(), 0.0)), abort, self._clock)

    def _is_fresh(self, sample: PositionSample, after_seq: int | None) -> bool:
        if after_seq is not None and sample.seq <= after_seq:
            return False
        return self._clock.now() - sample.captured_at <= self._t.max_sample_age_s

    def _press(self, run: _Run, direction: int) -> None:
        key = direction_key(direction)
        if run.held == key:
            return
        self._release(run)
        self._keys.press(key)
        run.held = key

    def _release(self, run: _Run) -> None:
        if run.held is None:
            return
        held, run.held = run.held, None
        self._keys.release(held)
