"""The filter tracker: the pose filter with the motion tracker as a second opinion.

The pose filter (``pose_filter.py``) always owns the cursor. For a non-round shape, while the motion
tracker (``motion.py``) is more than ``PROPOSE_APART`` shape sizes away, a share of the filter's
particles is restarted at the motion tracker's point every field, and the evidence of the following
fields decides whether they live. Round shapes get no proposals (the filter alone held both circles,
and a motion tracker 200 px off pulled it away), so for them the motion tracker is not run at all.

A motion tracker that moves faster than any shape has lost it: it restarts at the filter's pose and
proposes nothing until it has moved at a plausible speed for a while. The other way round too: a
confident filter restarts a motion tracker that has been elsewhere for a while. Both predict per
game frame, not per elapsed time (``step_clock.StepClock``).

Ported from the research repository (bubut ``lie_detector/figure_seg/combine.py``) with identical
arithmetic. Scored there on nine recorded rounds with this package's lock-on (2026-12-07): on the
shape until success 99.3% in easy mode and 99.9% in hard mode; the motion tracker alone 75.7% and
93.1%.

    tracker = FigureTracker(lock_xy, lock_mask, t0)     # play px, bool play-area mask
    x, y = tracker.update(play_bgr, t, earlier)             # play px; earlier: the last few fields captured
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Self

import numpy as np

from .field import (
    SCALE,
    AimState,
    Earlier,
    Mask,
    Picture,
    Point,
    SharedField,
    Stopwatch,
    Took,
    is_repeat,
    no_stopwatch,
    prepare,
    since,
)
from .motion import MotionTracker
from .pose_filter import PoseFilter, Proposal
from .template import aim_point

ROUND_PERIOD = 15.0  # symmetry period (deg) up to which a shape is round: no proposals
PROPOSE_SHARE = 0.15  # of the filter's particles, per field
PROPOSE_APART = 0.35  # x the shape's size between the two before the motion tracker proposes
PROPOSE_MAX_SPEED = 300.0  # half px / s: a motion tracker faster than any shape has lost it ...
PROPOSE_SETTLE = 8  # ... no proposals until it has moved slower for this many fields in a row
VISIBLE = 0.2  # filter's visible share above this: it is sure of itself
RECOVER = 0.80  # ... or its after-fade score at least this x its running level
BASE_KEEP = 0.70  # the running level only follows scores at least this x itself
BASE_EMA = 0.10
RESTART_APART, RESTART_FRAMES = 1.2, 5
# Motion is measured against the newest earlier field, but never over less than PAIR_MIN_S. Which gap
# hardly matters (replays of 60 fps clips, 2026-12-16: 17 / 33 / 50 ms 98.2 / 95.6 / 97.2% on the shape
# at 100 ms an update); insisting on ~50 ms skipped good fields 33 ms old and did worse.
PAIR_MIN_S = 0.010
PAIR_TRIES = 3  # fields compared with this one: each costs a grey conversion
LOGGED_CUES = ("rim", "lite", "mot_rim", "dif_rim")

MakeFilter = Callable[[Point, Mask, float], PoseFilter]


class FigureTracker:
    """Lock-on shape -> cursor point, frame by frame."""

    kind = "filter"

    def __init__(
        self,
        lock_xy: Point,
        lock_mask: Mask,
        t0: float,
        *,
        make_filter: MakeFilter | None = None,
        stopwatch: Stopwatch = no_stopwatch,
    ) -> None:
        if make_filter is None:
            self.pf = PoseFilter(lock_xy, lock_mask, t0, stopwatch=stopwatch)
        else:  # the caller's own, which it times itself
            self.pf = make_filter(lock_xy, lock_mask, t0)
        self.round = self.pf.period <= ROUND_PERIOD
        self.motion = None if self.round else MotionTracker(lock_xy, lock_mask, t0)
        self.size = self.pf.size  # half px
        self.proposals, self.restarts, self.jumps = 0, 0, 0
        self.base: float | None = None  # the running level of the filter's after-fade score
        self.motion_prev: Point | None = None
        self.far, self.n_seen, self.quiet = 0, 0, 0
        self.out: Point = self.pf.est
        self.timings: dict[str, Took] = {}  # the last update's stages: name -> (wall ms, thread CPU ms)
        self._stopwatch = stopwatch

    @classmethod
    def taking_over(cls, lock_mask: Mask, state: AimState, t: float, age: float = 0.0) -> Self:
        """A tracker that goes on from another one's ``aim_state()``, ``age`` seconds old, in the middle of a round."""
        x, y = aim_point(*state["xy"], state["angle"], (-state["aim_off"][0], -state["aim_off"][1]))
        centre = (x + state["vel"][0] * age, y + state["vel"][1] * age)
        tracker = cls(centre, lock_mask, t)
        pf = tracker.pf
        pf.launched, pf.mode, pf.faded, pf.white_share = True, "track", True, 0.0
        pf.pose = pf.led = (*pf.lock_xy, state["angle"] + state["spin"] * age)
        pf.vel, pf.spin = (state["vel"][0] * SCALE, state["vel"][1] * SCALE), state["spin"]
        if tracker.motion is not None:
            tracker.motion.restart(pf.pose[:2], pf.vel, t)
        return tracker

    @property
    def launched(self) -> bool:
        """True once the target has left its lock position."""
        return self.pf.launched

    @property
    def fields(self) -> int:
        """Distinct fields consumed (a repeated frame changes nothing)."""
        return self.pf.n_fields

    def update(self, play_bgr: Picture, t: float, earlier: Earlier = ()) -> Point:
        """One frame -> the cursor point (play px).

        ``earlier``: [(play area, capture time), ...] captured shortly before this one, solved or not.
        Without them motion is measured against the last field solved.
        """
        self.timings = {}
        started = self._stopwatch()
        prepared = prepare(play_bgr)
        self._pair(earlier, prepared[0], t)
        motion = self.motion
        if motion is None:
            shared: SharedField = {"gray": prepared[0], "cross": prepared[1], "flow": None, "prev": None}
            self.out = self.pf.update(play_bgr, t, None, shared)
            self._time_filter(started)
            return self.out
        motion.update(play_bgr, t, prepared)
        self.timings["motion"] = since(self._stopwatch, started)
        self._check_speed(t)
        proposal: Proposal | None = None
        if self.pf.p is not None and self._apart() > PROPOSE_APART and not self.quiet:
            proposal = (_position(motion), (float(motion.x[2]), float(motion.x[3])), PROPOSE_SHARE)
            self.proposals += 1
        started = self._stopwatch()
        self.out = self.pf.update(play_bgr, t, proposal, motion.shared)
        self._time_filter(started)
        if self.pf.p is not None:
            self._check_motion_tracker(t)
        return self.out

    def _pair(self, earlier: Earlier, gray: Picture, t: float) -> None:
        """Choose the field motion is measured against: the newest earlier one that differs.

        A slow solver skips fields that were captured all the same. Motion against its own last field
        grows with its update time; against a field shortly before this one it looks as it does to a
        fast solver. Only the measurement changes: both trackers still predict over the whole time.

        The capture repeats fields when the game draws slowly (13 new ones a second in 43 captured,
        2026-12-14): a repeat of this one shows no motion, so the next older is tried; a repeat of the
        last field solved is no news, so everything stays as without a pair.
        """
        pf, fields = self.pf, self.pf.fields
        self._measured_over(None)
        if pf.p is None or fields.prev is None or is_repeat(gray, fields.prev):
            return  # before the launch, or a repeat of the last one solved
        usable = [(play, at) for play, at in earlier if at > pf.t_prev and t - at >= PAIR_MIN_S]
        for play, at in sorted(usable, key=lambda field: -field[1])[:PAIR_TRIES]:
            before, cross, _ = prepare(play)
            if is_repeat(gray, before):
                continue
            if is_repeat(before, fields.prev):
                return
            fields.prev, fields.prev_cross = before, cross
            pf.prev_gray = before.astype(np.float32)
            if self.motion is not None:
                self.motion.prev, self.motion.prev_mask = before, cross
            self._measured_over(max(1e-3, t - at))
            return

    def _measured_over(self, pair_dt: float | None) -> None:
        """Tell both trackers how long before this field the one is that motion is measured against."""
        self.pf.pair_dt = pair_dt
        if self.motion is not None:
            self.motion.pair_dt = pair_dt

    def _time_filter(self, started: tuple[float, float]) -> None:
        """Split the pose filter's time into its background model and the rest."""
        whole, background = since(self._stopwatch, started), self.pf.background_took
        self.timings["background"] = background
        self.timings["filter"] = (whole[0] - background[0], whole[1] - background[1])

    def aim_state(self) -> AimState:
        """What the cursor needs to follow the shape between frames (play px, degrees, seconds).

        The cursor point, the angle of the pose it was aimed at, the pose's velocity and spin, and the
        aim point's offset from the shape's centre at angle 0.
        """
        pf = self.pf
        velocity, spin = (0.0, 0.0), 0.0
        if pf.launched:
            velocity, spin = (pf.vel[0] / SCALE, pf.vel[1] / SCALE), pf.spin
        offset = (0.0, 0.0)
        if pf.p is not None:  # before the launch: the lock centre
            offset = (pf.tpl.aim_off[0] / SCALE, pf.tpl.aim_off[1] / SCALE)
        return {"xy": self.out, "angle": pf.led[2], "vel": velocity, "spin": spin, "aim_off": offset}

    def describe(self) -> dict[str, Any]:
        """The shape as this tracker sees it, for the round's summary."""
        return {
            "period": self.pf.period,
            "thin": bool(self.pf.smp.thin),
            "round": self.round,
            "size": round(self.size / SCALE, 1),
        }

    def counters(self) -> dict[str, Any]:
        """What happened so far, for the round's summary."""
        return {"proposals": self.proposals, "restarts": self.restarts, "jumps": self.jumps}

    def snapshot(self) -> dict[str, Any]:
        """The last frame's state for the round log: ``est`` in play px; ``pose``, ``vel`` and ``motion`` in half px."""
        pf = self.pf
        row: dict[str, Any] = {
            "est": _px(self.out),
            "pose": [*_px(pf.pose), round(float(pf.pose[2]), 1)],
            "vel": _px(pf.vel),
            "spin": round(float(pf.spin), 1),
            "mode": pf.mode,
            "visible": round(float(pf.white_share), 3),
            "faded": bool(pf.faded),
            "outlier": bool(pf.outlier),
            "n_eff": round(float(pf.n_eff), 1),
            "spread": round(float(pf.spread) / SCALE, 1),
            "step": round(float(pf.step), 4),
            "fields": pf.n_fields,
            "pair": None if pf.pair_dt is None else round(float(pf.pair_dt), 4),
            "proposals": self.proposals,
            "restarts": self.restarts,
            "jumps": self.jumps,
            "quiet": self.quiet,
        }
        if pf.here is not None:
            row["cues"] = {name: round(float(pf.here[name][0]), 3) for name in LOGGED_CUES}
        if self.motion is not None:
            row["motion"] = _px(_position(self.motion))
            row["motion_mode"] = self.motion.mode
            row["apart"] = round(self._apart() * self.size / SCALE, 1)
        return row

    # --- the two trackers checking each other ---------------------------------

    def _apart(self) -> float:
        """Distance between the two trackers, in shape sizes."""
        if self.motion is None:
            return 0.0
        mx, my = _position(self.motion)
        return float(np.hypot(self.pf.pose[0] - mx, self.pf.pose[1] - my)) / max(1.0, self.size)

    def _check_speed(self, t: float) -> None:
        """A motion tracker that moved faster than any shape is not trusted until it has settled.

        At the first such move it restarts at the filter's pose. Not at every one: a filter that is
        itself behind would then pull it back each field, and its way back to the shape is fast as well.
        """
        motion = self.motion
        if motion is None or motion.n_new == self.n_seen:
            return  # a repeated field
        self.n_seen = motion.n_new
        if not self._jumped(motion):
            self.quiet = max(0, self.quiet - 1)
        else:
            if self.quiet == 0:
                self._restart_motion(motion, t)
            self.quiet, self.jumps = PROPOSE_SETTLE, self.jumps + 1
        self.motion_prev = _position(motion)

    def _jumped(self, motion: MotionTracker) -> bool:
        if self.motion_prev is None or self.pf.p is None:
            return False
        mx, my = _position(motion)
        step = float(np.hypot(mx - self.motion_prev[0], my - self.motion_prev[1]))
        return step / motion.dt_used > PROPOSE_MAX_SPEED  # over the time step the motion tracker used

    def _check_motion_tracker(self, t: float) -> None:
        """A filter that is sure of itself restarts a motion tracker that stayed elsewhere."""
        pf = self.pf
        if self.motion is None or pf.faded_score is None:
            return
        visible = pf.white_share >= VISIBLE and not pf.faded
        if not visible and not pf.outlier:
            if self.base is None:
                self.base = pf.faded_score
            elif pf.faded_score >= BASE_KEEP * self.base:
                self.base = (1 - BASE_EMA) * self.base + BASE_EMA * pf.faded_score
        sure = visible or (self.base is not None and pf.faded_score >= RECOVER * self.base)
        self.far = self.far + 1 if (sure and self._apart() > RESTART_APART) else 0
        if self.far >= RESTART_FRAMES:
            self._restart_motion(self.motion, t)
            self.far = 0

    def _restart_motion(self, motion: MotionTracker, t: float) -> None:
        motion.restart(self.pf.pose[:2], self.pf.vel, t)
        self.motion_prev = None  # its next step is not a speed
        self.restarts += 1


def _position(motion: MotionTracker) -> Point:
    return float(motion.x[0]), float(motion.x[1])


def _px(pair: tuple[float, ...]) -> list[float]:
    """A pair rounded for the log, in the units it has."""
    return [round(float(pair[0]), 1), round(float(pair[1]), 1)]
