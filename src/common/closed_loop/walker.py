# Vendored from packages/agent/src/maple_agent/movement/walker.py (monorepo port/movement@796c1944).
# Do not edit here: change it in the monorepo and re-copy.
"""Closed-loop horizontal walking to a minimap x (replaces legacy ``MicroWalker``).

Each move is one of two primitives, always followed by a settle:

* **HOLD** (far from the target): hold the arrow key and release when the
  remaining distance is what the player still travels after release,
  ``speed * (frame age + stop_s)``. Speed is measured over this hold's own
  frames; ``stop_s`` is learned from the coast actually observed.
* **PULSE** (near the target): a tap sized from the distance left and the
  learned tap speed (``WalkModel.pulse_px_per_s``), with a little human
  variance. A tap that moved nothing is lengthened a step, never doubled.
* **SETTLE**: keys up, then wait until the player has visibly stopped. On a
  laggy client (a VM) a key change shows up 100-200 ms later, so only frames
  *captured* after ``release + reaction_s + coast_max_s`` count as evidence,
  and the unchanged frames must span ``settle_span_s`` of capture time. Judging
  earlier reads the player before the last input took effect: zero coast,
  taps that "moved nothing", and "arrived" while the input is still queued.

``WalkModel`` is session state shared across walks: the reaction time
(press -> first captured frame that shows movement, learned on holds), the
tap speed and ``stop_s``. Frame drops are handled by ``PositionSample.seq``
and sample age; a stale feed while a key is held releases the key. Keys are
always released on return, error or abort.
"""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from .timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep
from .types import KeyActuator, PositionSample, PositionSource, WalkModel, direction_key

STILL_PX = 0.5  # a frame-to-frame change below this counts as standing still
SPEED_MIN_FRAMES = 2  # the speed window never drops below this many frames
MOVED_PX = 1.0  # a whole minimap pixel: the first frame that proves movement

# Learning (EMA weights). Underestimating the reaction time is what made the
# first walker judge before its input landed, so it rises fast and falls slowly
# (pixel rounding only ever makes it look later, which errs on the safe side).
REACTION_ALPHA_UP = 0.4
REACTION_ALPHA_DOWN = 0.15
REACTION_RANGE_S = (0.04, 0.30)
PULSE_SPEED_ALPHA = 0.3
PULSE_SPEED_RANGE = (5.0, 400.0)  # px per second of tap; fast classes reach several hundred
STOP_ALPHA = 0.2
STOP_RANGE_S = (0.02, 0.40)
MIN_SPEED_TO_LEARN_STOP = 3.0  # px/s; a slower release says nothing about the coast
MIN_FRAMES_TO_LEARN_STOP = 3  # a speed from 2 frames is one pixel of rounding away from double


def _no_log(_msg: str) -> None:
    """Default logger: discard."""


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    return min(max(value, bounds[0]), bounds[1])


def _ema(old: float, new: float, alpha: float) -> float:
    return old + alpha * (new - old)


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

    ``stop_s`` is the prior for how far the player keeps going after the
    release decision, as time at walking speed; the walker refines it from
    the coast it observes (``WalkModel.stop_s``). Measure a class's value
    with ``calibrate.measure_walk``.
    """

    tol_px: float = 2.0  # arrive when within this of the target
    near_px: float = 6.0  # closer than this: PULSE instead of HOLD
    stop_s: float = 0.08  # prior: latency + coast after release, in seconds of walking
    expected_speed_px_s: float | None = None  # prior speed until this hold measures its own
    speed_window_s: float = 0.1  # speed = displacement over the newest frames within this window
    min_speed_dt_s: float = 0.03  # need at least this much frame time to trust a speed
    max_sample_age_s: float = 0.15  # an older frame is too stale to steer by
    poll_s: float = 0.004  # how often to look for a new frame
    pulse_min_s: float = 0.025  # shortest tap a VM reliably registers
    pulse_plan_max_s: float = 0.09  # longest tap planned from distance (longer: HOLD territory)
    pulse_max_s: float = 0.25  # a tap this long that still moves nothing = stuck
    pulse_dead_s: float = 0.015  # tap time that moves nothing (acceleration)
    pulse_step_s: float = 0.015  # added after a tap that moved nothing
    pulse_jitter: float = 0.1  # +-10% tap length: human variance, << 1 px of movement
    settle_frames: int = 2  # unchanged new frames needed to call the player stopped
    settle_span_s: float = 0.06  # ...spanning at least this much capture time
    coast_max_s: float = 0.09  # after the input lands, the player can still coast this long
    settle_max_s: float = 0.6  # stop waiting for stillness (slopes, mobs pushing)
    stuck_s: float = 0.3  # moving the key this long without gaining stuck_px = stuck
    anim_grace_s: float = 0.45  # an attack animation can ignore a new press this long
    stuck_px: float = 1.0
    hold_floor_speed_px_s: float = 12.0  # hold cap: never hold longer than this speed needs (+ margins)
    hold_margin_s: float = 0.25
    edge_drop_px: float = 5.0  # y increase from the start that means a fall
    max_moves: int = 6  # HOLD/PULSE budget per walk
    max_stalls: int = 2  # holds in a row cut short by a stale feed, no fresh frame between: feed lost
    max_crossings: int = 2  # taps that jump across the target (outside tol) before giving up
    max_still_taps: int = 3  # taps in a row that move nothing = stuck (wall, stun)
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
    reaction_s: float | None = None  # the model's reaction time after this walk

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
    crossings: int = 0  # taps that landed across the target, outside tolerance
    pulse_s: float = 0.0  # length of the last tap
    pulse_boost_s: float = 0.0  # added to the next tap after taps that moved nothing
    still_taps: int = 0  # taps in a row that moved nothing
    pulse_from: float = 0.0
    pulsed: bool = False  # the last move was a PULSE (judge it in _settle), not a HOLD
    speed: float | None = None
    release_x: float | None = None
    release_age_s: float = 0.0  # age of the frame the release was decided on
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
        model: WalkModel | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._source = source
        self._keys = keys
        self._t = tuning or WalkTuning()
        self._clock = clock
        self._log = log or _no_log
        self.model = model or WalkModel()
        self._rng = rng or random.Random(0)  # seeded: deterministic unless a caller passes its own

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
        run = _Run(target, first, first, budget, abort, started)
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
            self.model.reaction_s,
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
        start_x = run.last.x
        pressed_at = self._clock.now()
        hold_cap = abs(run.target - start_x) / self._t.hold_floor_speed_px_s
        release_by = pressed_at + hold_cap + self.model.reaction_s + self._t.hold_margin_s
        # no progress is only "stuck" once the press could have landed and an attack animation ended
        progress_at = pressed_at + self.model.reaction_s + self._t.anim_grace_s
        progress_x = start_x
        reacted = False
        self._press(run, direction)
        while True:
            sample = self._next_sample(run.last.seq, run.deadline.sub(self._t.max_sample_age_s), run.abort)
            if sample is None:  # no fresh frame: never keep walking blind, settle instead
                return self._stall(run)
            run.last = sample
            run.stall_streak = 0
            if self._fell(run):
                return WalkResult.EDGE
            self._track(run, sample)
            if not reacted and abs(sample.x - start_x) >= MOVED_PX:
                reacted = True
                self._learn_reaction(sample.captured_at - pressed_at)
            if self._clock.now() >= release_by and direction * (sample.x - start_x) < self._t.stuck_px:
                return WalkResult.STUCK  # held past any plausible walk without moving: never run on blind
            if self._should_release(run, direction, sample) or self._clock.now() >= release_by:
                self._release(run)
                run.release_x = sample.x
                run.release_age_s = max(0.0, self._clock.now() - sample.captured_at)
                return None
            if direction * (sample.x - progress_x) >= self._t.stuck_px:
                progress_at, progress_x = self._clock.now(), sample.x
            elif self._clock.now() - progress_at >= self._t.stuck_s:
                return WalkResult.STUCK  # no progress: wall, rope, stun

    def _stall(self, run: _Run) -> WalkResult | None:
        """The feed went stale mid-hold: release; a dead feed ends the walk."""
        self._release(run)
        run.stalls += 1
        run.stall_streak += 1
        if run.deadline.expired:
            return WalkResult.TIMEOUT
        return WalkResult.NO_POSITION if run.stall_streak >= self._t.max_stalls else None

    def _pulse(self, run: _Run, direction: int) -> WalkResult | None:
        """Tap toward the target, sized from the distance left and the learned tap speed."""
        run.pulses += 1
        run.pulsed = True
        run.release_x = None
        run.pulse_from = run.last.x
        run.pulse_s = self._plan_pulse(abs(run.target - run.last.x)) + run.pulse_boost_s
        self._press(run, direction)
        try:
            sleep(run.pulse_s, run.abort, self._clock)
        finally:
            self._release(run)
        return None

    def _settle(self, run: _Run) -> WalkResult | None:
        """Keys up; wait until frames captured after the input landed show the player stopped."""
        fence = self._clock.now() + self.model.reaction_s + self._t.coast_max_s
        still, still_since = 0, 0.0
        limit = run.deadline.sub(self._t.settle_max_s + self.model.reaction_s)
        while not (still >= self._t.settle_frames and run.last.captured_at - still_since >= self._t.settle_span_s):
            sample = self._next_sample(run.last.seq, limit, run.abort)
            if sample is None:
                break
            if sample.captured_at >= fence and abs(sample.x - run.last.x) < STILL_PX:
                still += 1
                still_since = sample.captured_at if still == 1 else still_since
            else:
                still = 0
            run.last = sample
            run.stall_streak = 0
            if self._fell(run):
                return WalkResult.EDGE
        if run.pulsed:
            return self._judge_pulse(run)
        if run.release_x is not None:  # a stalled HOLD has no release point to measure coast from
            run.coast = abs(run.last.x - run.release_x)
            self._learn_stop(run)
        return None

    def _judge_pulse(self, run: _Run) -> WalkResult | None:
        """Learn the tap speed from a tap that moved; lengthen the next after one that did not."""
        moved = abs(run.last.x - run.pulse_from)
        if moved < STILL_PX:
            run.still_taps += 1
            if run.still_taps >= self._t.max_still_taps or run.pulse_s >= self._t.pulse_max_s:
                return WalkResult.STUCK  # taps land (the settle waited for them) but move nothing
            run.pulse_boost_s += self._t.pulse_step_s
            return None
        run.still_taps = 0
        run.pulse_boost_s = 0.0
        planned_from_prior = self.model.pulse_samples == 0
        if moved >= MOVED_PX:
            self._learn_pulse_speed(moved / max(run.pulse_s - self._t.pulse_dead_s, self._t.poll_s))
        if self._crossed(run) and not planned_from_prior:
            run.crossings += 1
            if run.crossings >= self._t.max_crossings:
                return WalkResult.GAVE_UP  # taps keep jumping over the target: they cannot land inside tol
        return None

    # -- learning ---------------------------------------------------------

    def _learn_reaction(self, observed_s: float) -> None:
        """Press -> first captured frame that moved; rises fast, falls slowly (see REACTION_ALPHA_*)."""
        if observed_s <= 0:
            return
        alpha = REACTION_ALPHA_UP if observed_s > self.model.reaction_s else REACTION_ALPHA_DOWN
        self.model.reaction_s = _clamp(_ema(self.model.reaction_s, observed_s, alpha), REACTION_RANGE_S)

    def _learn_pulse_speed(self, observed: float) -> None:
        """Tap speed: the first measurement replaces the prior, later ones are averaged in."""
        alpha = 1.0 if self.model.pulse_samples == 0 else PULSE_SPEED_ALPHA
        self.model.pulse_px_per_s = _clamp(_ema(self.model.pulse_px_per_s, observed, alpha), PULSE_SPEED_RANGE)
        self.model.pulse_samples += 1

    def _learn_stop(self, run: _Run) -> None:
        """The coast actually observed, as walking time beyond the release frame's age."""
        if run.coast is None or run.speed is None or abs(run.speed) < MIN_SPEED_TO_LEARN_STOP:
            return
        if len(run.track) < MIN_FRAMES_TO_LEARN_STOP:
            return
        observed = _clamp(run.coast / abs(run.speed) - run.release_age_s, STOP_RANGE_S)
        self.model.stop_s = _ema(self._stop_s(), observed, STOP_ALPHA)

    def _stop_s(self) -> float:
        return self._t.stop_s if self.model.stop_s is None else self.model.stop_s

    # -- helpers ----------------------------------------------------------

    def _plan_pulse(self, distance: float) -> float:
        """Tap length for ``distance`` px, +-``pulse_jitter`` for a human rhythm."""
        planned = distance / self.model.pulse_px_per_s + self._t.pulse_dead_s
        planned = _clamp(planned, (self._t.pulse_min_s, self._t.pulse_plan_max_s))
        return planned * (1 + self._rng.uniform(-self._t.pulse_jitter, self._t.pulse_jitter))

    def _crossed(self, run: _Run) -> bool:
        """The tap carried the player past the target and out of tolerance."""
        need = run.target - run.pulse_from
        error = run.target - run.last.x
        return error * need < 0 and abs(error) > self._t.tol_px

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
        return remaining <= abs(speed) * (age + self._stop_s())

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
