"""The path tracker: follow the shape that moves on its own, several possible paths at once.

Every path is a pose with a velocity and a turn. Each field, the poses around where the paths should
be now are scored (``own_motion.py``) and snapped to the best nearby outline; a path pays for changing
its speed or turn, gains the evidence at its pose, and the cheapest ``PATHS`` go on. So a decoy that
crosses the figure does not take over: its outline rides on the stone and shows no motion of its own,
and changing to it costs.

* Until the target starts to move, the pose filter (``pose_filter.py``) watches it: its launch check,
  start pose and turn are used as they are.
* For a few fields a wrong spot can look better than the figure: the inside of a decoy lights up where
  the figure slides over it. So the paths are spread out (``PER_SPOT``) and every one of them is
  followed up, the 60th like the first.
* When no pose looks like the figure (``LOST``), the next field is searched as a whole.
* Motion is measured against a field about ``PAIR_S`` older, however long an update takes; the paths
  themselves move on over the whole time.
* A path only tries angles next to its own (``ANGLES``), so a wrong angle is kept once it is taken (a
  thin Y, Maple 2026-12-02: about 100 degrees off for most of the round although the true pose showed
  more of the figure). So the cheapest path's place is looked at in every other angle each field, and
  the path is turned to one that shows clearly more (``FLIP_GAIN``), ``FLIP_CONFIRM`` fields in a row.
  On 19 recorded rounds (2026-12-18) it turned that Y once (angle error 102 -> 8 degrees) and did
  nothing in the other 18.

Scored on 16 recorded rounds (2026-12-17) as the share of time the bot's own cursor was on the figure,
updates every 30 ms: ``tracker.FigureTracker`` 79%, this one 86%; every 100 ms 70% and 82%. Tried and
dropped: a bounding box instead of the outline, a challenger that takes over, judging ``LOST`` by the
round's usual level, wider searches, a search of the whole field after a hole in the capture (it finds
a decoy).

    tracker = PathTracker(lock_xy, lock_mask, t0)         # play px, bool play-area mask
    x, y = tracker.update(play_bgr, t, earlier)               # play px; earlier: the last few fields captured

Units: half px of the play area, degrees; velocities per ``STEP_S``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from .field import (
    HALF_H,
    HALF_W,
    SCALE,
    AimState,
    Earlier,
    Mask,
    Picture,
    Point,
    Stopwatch,
    Took,
    is_repeat,
    no_stopwatch,
    prepare,
    since,
)
from .own_motion import OwnMotion
from .pose_filter import PoseFilter
from .template import aim_point, symmetry_period
from .tracker import ROUND_PERIOD, MakeFilter

STEP_S = 0.05  # the time step velocities and costs are given for
MIN_UPDATE_S = 0.045  # fields that follow sooner are left out: they add cost, not accuracy
PAIR_S = 0.05  # motion is measured against the field closest to this much older ...
PAIR_MIN_S, PAIR_TRIES = 0.012, 3  # ... never younger than this; a repeated field is passed over
GRAYS_KEPT = 10  # greys of the last fields, so that none is made twice
SYMMETRY_IOU = 0.89  # a tag, round at one end only, covers 0.87 of itself after half a turn
PATHS = 64
PER_SPOT, SPOT = 3, 5.0  # at most this many paths within this distance of each other
PER_POSE, SAME_VELOCITY = 3, 2.0  # ... and on one pose, with velocities at least this different
BEHIND = 15.0  # a path that costs this much more than the cheapest is given up ...
BEHIND_LOST = 60.0  # ... but while nothing looks like the figure, a jump to it may cost more
EVIDENCE = 6.0  # gain per unit of evidence
TURN_FREE, TURN_COST, TURN_CAP = 2.5, 0.6, 12.0  # change of velocity: free up to, then squared, at most
SPIN_FREE, SPIN_COST, SPIN_CAP = 8.0, 0.03, 12.0  # change of spin
MAX_SPEED, SNAP = 22.5, 2.0  # a faster step is a jump, not a move
JUMP_COST, JUMP_FAR = 25.0, 0.1
VELOCITY_GAIN = 0.6  # share of a pose's miss that goes into its velocity
REACH, REACH_GROWTH, REACH_CELLS = 7.5, 0.5, 4  # search radius at one step; grows with the time passed
CELL, CELL_ANGLE = 2.5, 8.0
CELLS_MAX = 5  # a search radius of more cells than this takes larger cells
ANGLES = (-16.0, -8.0, 0.0, 8.0, 16.0)
APART, APART_ANGLE = 4.0, 10.0  # candidates closer than this are the same
FINE = ((1.5, 4.0), (0.5, 2.0))  # (px, degrees) around each candidate, coarse to fine
LOST = 1.85  # on the true figure the evidence is above this in all but a few fields
LOST_FINE = (3.0, 6.0)
SCAN_CELL, SCAN_ANGLE, SCAN_KEEP = 7, 24, 24
FLIP_APART, FLIP_STEP = 30.0, 8.0  # other angles: at least this far from the path's own, this far apart
FLIP_SHIFTS = (-2.0, 0.0, 2.0)  # ... each tried at these offsets in x and y
FLIP_GAIN = 0.25  # the evidence another angle must show more than the path's own ...
FLIP_CONFIRM = 2  # ... in this many fields in a row
WALL = 11.0  # the shape's centre turns back this far inside the play area
MARGIN = 12.0  # beyond the search radius: rounding and fine steps
SIDES = ((0, HALF_W), (1, HALF_H))
KEY_SPAN, KEY_HALF = 1 << 16, 1 << 15  # three rounded numbers packed into one, see _distinct


def _offsets(step: float, angles: Sequence[float]) -> Picture:
    """(-step, 0, step) in x and y with every angle -> (N, 3)."""
    moves = (-step, 0.0, step)
    return np.array([(x, y, a) for x in moves for y in moves for a in angles])


class GreyFields:
    """The greys of the last few fields by capture time, each made once."""

    def __init__(self) -> None:
        self.by_time: dict[float, Picture] = {}

    def of(self, play_bgr: Picture, at: float) -> Picture:
        """The prepared grey of the field captured ``at``."""
        if at not in self.by_time:
            self.by_time[at] = prepare(play_bgr)[0]
            while len(self.by_time) > GRAYS_KEPT:
                del self.by_time[min(self.by_time)]
        return self.by_time[at]

    def pair(self, gray: Picture, t: float, earlier: Earlier) -> tuple[Picture, float] | None:
        """(the grey motion is measured against, how much older it is): about ``PAIR_S``, not a repeat of ``gray``."""
        usable = [(play, at) for play, at in earlier if t - at >= PAIR_MIN_S]
        for play, at in sorted(usable, key=lambda field: abs(t - field[1] - PAIR_S))[:PAIR_TRIES]:
            before = self.of(play, at)
            if not is_repeat(gray, before):
                return before, t - at
        return None


class PathTracker:
    """Lock-on shape -> cursor point, frame by frame; the interface of ``tracker.FigureTracker``."""

    kind = "paths"

    def __init__(
        self,
        lock_xy: Point,
        lock_mask: Mask,
        t0: float,
        *,
        min_update_s: float = MIN_UPDATE_S,
        make_filter: MakeFilter | None = None,
        stopwatch: Stopwatch = no_stopwatch,
    ) -> None:
        if make_filter is None:
            self.start = PoseFilter(lock_xy, lock_mask, t0, stopwatch=stopwatch)
        else:  # the caller's own, which it times itself
            self.start = make_filter(lock_xy, lock_mask, t0)
        self.tpl, self.size = self.start.tpl, self.start.size
        self.period = symmetry_period(self.tpl, SYMMETRY_IOU)
        self.round = self.period <= ROUND_PERIOD
        self.evidence = OwnMotion(self.tpl)
        self.fields, self.scans = 0, 0  # distinct fields used; searches of the whole field
        self.flips, self._flip_run = 0, 0  # turns to another angle; fields in a row another angle was ahead
        self.out: Point = self.start.est
        self.timings: dict[str, Took] = {}
        self.poses: Any = None  # of the paths (N, 3), cheapest first; None until the launch
        self.velocities: Any = None  # (N, 3)
        self.costs: Any = None  # (N,)
        self.seen = 0.0  # the best evidence of the last field
        self.gray: Any = None  # the last field
        self.t = t0
        self.pair_dt: float | None = None
        self._min_update_s, self._stopwatch = min_update_s, stopwatch
        self._greys = GreyFields()
        angles = (0.0,) if self.round else np.arange(0, self.period, SCAN_ANGLE)
        columns, rows = range(2, HALF_W, SCAN_CELL), range(2, HALF_H, SCAN_CELL)
        self._everywhere: Picture = np.array([(x, y, a) for a in angles for y in rows for x in columns], float)

    @property
    def launched(self) -> bool:
        """True once the target has left its lock position."""
        return self.poses is not None

    def update(self, play_bgr: Picture, t: float, earlier: Earlier = ()) -> Point:
        """One frame -> the cursor point (play px).

        ``earlier``: [(play area, capture time), ...] captured shortly before this one, solved or not.
        """
        if t < self.t or (self.launched and t - self.t < self._min_update_s):
            return self.out
        started = self._stopwatch()
        gray = self._greys.of(play_bgr, t)
        if self.gray is not None and is_repeat(gray, self.gray):
            return self.out
        if self.launched:
            self._follow(play_bgr, gray, t, earlier)
            self.out = self.aim_state()["xy"]
        else:
            self._wait(play_bgr, t)
        self.gray, self.t, self.fields = gray, t, self.fields + 1
        self.timings = {"paths": since(self._stopwatch, started)}
        return self.out

    def aim_state(self) -> AimState:
        """What the cursor needs to follow the shape between frames (play px, degrees, seconds)."""
        offset = (self.tpl.aim_off[0] / SCALE, self.tpl.aim_off[1] / SCALE)
        if not self.launched:
            return {"xy": self.out, "angle": self.start.led[2], "vel": (0.0, 0.0), "spin": 0.0, "aim_off": offset}
        x, y, angle = (float(v) for v in self.poses[0])
        vx, vy, spin = (float(v) / STEP_S for v in self.velocities[0])
        return {
            "xy": aim_point(x / SCALE, y / SCALE, angle, offset),
            "angle": angle,
            "vel": (vx / SCALE, vy / SCALE),
            "spin": spin,
            "aim_off": offset,
        }

    def describe(self) -> dict[str, Any]:
        """The shape as this tracker sees it, for the round's summary."""
        return {
            "period": self.period,
            "thin": bool(self.start.smp.thin),
            "round": self.round,
            "size": round(self.size / SCALE, 1),
        }

    def counters(self) -> dict[str, Any]:
        """What happened so far, for the round's summary."""
        return {"scans": self.scans, "flips": self.flips}

    def snapshot(self) -> dict[str, Any]:
        """The state after the last frame, for the round log (play px)."""
        state = self.aim_state()
        row: dict[str, Any] = {
            "tracker": self.kind,
            "est": [round(float(v), 1) for v in self.out],
            "vel": [round(float(v), 1) for v in state["vel"]],
            "spin": round(state["spin"], 1),
            "mode": "paths" if self.launched else "hold",
            "evidence": round(self.seen, 2),
            "fields": self.fields,
            "scans": self.scans,
            "pair": None if self.pair_dt is None else round(float(self.pair_dt), 4),
        }
        if self.launched:
            x, y, angle = self.poses[0]
            row["pose"] = [round(float(x / SCALE), 1), round(float(y / SCALE), 1), round(float(angle), 1)]
            row["paths"] = len(self.poses)
        return row

    # --- before the launch --------------------------------------------------------

    def _wait(self, play_bgr: Picture, t: float) -> None:
        self.start.update(play_bgr, t)
        self.out = self.start.est
        if self.start.launched:
            self.poses = np.array([self.start.pose], float)
            self.velocities, self.costs = np.zeros((1, 3)), np.zeros(1)

    # --- one field ----------------------------------------------------------------

    def _follow(self, play_bgr: Picture, gray: Picture, t: float, earlier: Earlier) -> None:
        steps = (t - self.t) / STEP_S
        expected = self._expected(steps)
        lost = 0 < self.seen < LOST
        reach = REACH * max(1.0, steps) ** REACH_GROWTH
        around = None
        if not lost:
            low, high = expected[:, :2].min(0) - reach - MARGIN, expected[:, :2].max(0) + reach + MARGIN
            around = (low[0], low[1], high[0], high[1])
        paired = self._greys.pair(gray, t, earlier)
        before, self.pair_dt = (self.gray, t - self.t) if paired is None else paired
        self.evidence.look(play_bgr, gray, before, expected[0, :2], self.size, around)
        poses, gains = self._snap(self._candidates(expected, reach, lost=lost), lost=lost)
        self.seen = float(gains.max())
        self._extend(expected, poses, gains, steps, BEHIND_LOST if lost else BEHIND)
        self._check_angle()

    def _expected(self, steps: float) -> Picture:
        """The paths moved on, turned back at the walls as often as it takes."""
        expected = self.poses + self.velocities * steps
        expected[:, 2] %= self.period
        for axis, side in SIDES:
            span = side - 2 * WALL
            crossings, rest = np.divmod(expected[:, axis] - WALL, span)
            back = crossings % 2 == 1
            expected[:, axis] = WALL + np.where(back, span - rest, rest)
            self.velocities[back, axis] *= -1
        return expected

    def _candidates(self, expected: Picture, reach: float, *, lost: bool) -> Picture:
        """The most promising poses around the expected ones, no two alike."""
        cell = max(CELL, round(2 * reach / REACH_CELLS) / 2) if reach > CELLS_MAX * CELL else CELL
        line = np.arange(-(reach // cell), reach // cell + 1) * cell
        angles = (0.0,) if self.round else ANGLES
        around = np.array([(x, y, a) for x in line for y in line for a in angles])
        unit = np.array([cell, cell, CELL_ANGLE])
        centres = _distinct(expected, unit)
        poses = (centres[:, None] + around[None]).reshape(-1, 3)
        if lost:
            self.scans += 1
            best = np.argsort(-self.evidence(self._everywhere))[:SCAN_KEEP]
            poses = np.vstack([poses, self._everywhere[best]])
        poses[:, 2] %= self.period
        poses = _distinct(poses, np.array([0.5, 0.5, 0.5]))
        return self._unlike(poses, self.evidence(poses))

    def _unlike(self, poses: Picture, gains: Picture) -> Picture:
        """The best ``PATHS`` poses, leaving out those next to a better one."""
        order = np.argsort(-gains)[: PATHS * 12]
        poses = poses[order]
        kept: list[Picture] = []
        free = np.ones(len(poses), bool)
        while len(kept) < PATHS and free.any():
            best = poses[int(np.argmax(free))]
            kept.append(best)
            close = np.abs(poses[:, 0] - best[0]) + np.abs(poses[:, 1] - best[1]) <= APART
            free &= ~(close & (np.abs(self._turn(poses[:, 2] - best[2])) <= APART_ANGLE))
        return np.array(kept)

    def _snap(self, poses: Picture, *, lost: bool) -> tuple[Picture, Picture]:
        """Every pose moved onto the best outline next to it -> (poses, evidence)."""
        gains = np.zeros(len(poses))
        for step, angle in ((LOST_FINE,) if lost else ()) + FINE:
            moves = _offsets(step, (0.0,) if self.round else (-angle, 0.0, angle))
            tried = poses[:, None] + moves[None]
            scores = self.evidence(tried.reshape(-1, 3)).reshape(len(poses), -1)
            best, rows = scores.argmax(1), np.arange(len(poses))
            poses, gains = tried[rows, best], scores[rows, best]
        return poses, gains

    def _extend(self, expected: Picture, poses: Picture, gains: Picture, steps: float, behind: float) -> None:
        """Join every path to every pose and keep the cheapest, spread out."""
        miss = poses[None] - expected[:, None]
        miss[..., 2] = self._turn(miss[..., 2])
        velocity = self.velocities[:, None] + VELOCITY_GAIN * miss / steps
        step_x, step_y = (poses[None, :, k] - self.poses[:, None, k] for k in (0, 1))
        speed = np.hypot(step_x, step_y) / steps
        jump = speed > MAX_SPEED + SNAP / steps
        velocity[jump] = 0.0
        turned = np.maximum(np.hypot(miss[..., 0], miss[..., 1]) / steps - TURN_FREE, 0.0)
        cost = (
            self.costs[:, None]
            - EVIDENCE * gains[None]
            + np.minimum(TURN_COST * turned**2, TURN_CAP)
            + np.where(jump, JUMP_COST + JUMP_FAR * speed, 0.0)
        )
        if self.round:
            velocity[..., 2] = 0.0
        else:
            spun = np.maximum(np.abs(miss[..., 2]) / steps - SPIN_FREE, 0.0)
            cost += np.minimum(SPIN_COST * spun**2, SPIN_CAP)
        came, went = self._spread(cost, velocity, poses, behind)
        self.poses, self.velocities = poses[went], velocity[came, went]
        self.costs = cost[came, went] - cost[came[0], went[0]]

    def _check_angle(self) -> None:
        """Turn the cheapest path to another angle that has shown clearly more of the figure at its place.

        ``FLIP_CONFIRM`` fields in a row it must have. The path's velocity and spin stay as they are.
        """
        if self.round:
            return
        x, y, angle = self.poses[0]
        others = angle + np.arange(FLIP_APART, self.period - FLIP_APART + 1e-9, FLIP_STEP)
        if len(others) == 0:
            return
        shifts = [(dx, dy) for dx in FLIP_SHIFTS for dy in FLIP_SHIFTS]
        tried = np.array([(x + dx, y + dy, a % self.period) for a in others for dx, dy in shifts])
        gains = self.evidence(tried)
        best = int(np.argmax(gains))
        if gains[best] - float(self.evidence(self.poses[:1])[0]) <= FLIP_GAIN:
            self._flip_run = 0
            return
        self._flip_run += 1
        if self._flip_run < FLIP_CONFIRM:
            return
        turned, _ = self._snap(tried[best : best + 1], lost=False)
        self.poses[0] = turned[0]
        self.poses[0, 2] %= self.period
        self.flips, self._flip_run = self.flips + 1, 0

    @staticmethod
    def _spread(cost: Picture, velocity: Picture, poses: Picture, behind: float) -> Picture:
        """(path, pose) indices of the cheapest ``PATHS`` up to ``behind`` the best, few on one spot, no two alike."""
        near = (np.abs(poses[:, None, :2] - poses[None, :, :2]).sum(-1) < SPOT).astype(int)
        crowd = np.zeros(len(poses), int)
        taken: dict[int, list[Point]] = {}
        kept: list[tuple[int, int]] = []
        order = np.argsort(cost, axis=None)
        worth = cost.reshape(-1)[order] <= cost.min() + behind
        for index in order[worth].tolist():
            path, pose = divmod(index, len(poses))
            if crowd[pose] >= PER_SPOT:
                continue
            others = taken.setdefault(pose, [])
            vx, vy, _ = velocity[path, pose]
            alike = any((vx - ox) ** 2 + (vy - oy) ** 2 < SAME_VELOCITY**2 for ox, oy in others)
            if len(others) >= PER_POSE or alike:
                continue
            others.append((vx, vy))
            crowd += near[pose]
            kept.append((path, pose))
            if len(kept) >= PATHS:
                break
        return np.array(kept).T

    def _turn(self, angle: Picture) -> Picture:
        """``angle`` as the smallest equal turn of the shape."""
        return (angle + self.period / 2) % self.period - self.period / 2


def _distinct(poses: Picture, unit: Picture) -> Picture:
    """``poses`` rounded to multiples of ``unit``, each once (np.unique over rows takes ten times as long)."""
    cells = np.rint(poses / unit).astype(np.int64) + KEY_HALF
    keys = np.unique((cells[:, 0] * KEY_SPAN + cells[:, 1]) * KEY_SPAN + cells[:, 2])
    cells = np.stack([keys // KEY_SPAN**2, keys // KEY_SPAN % KEY_SPAN, keys % KEY_SPAN], 1)
    return (cells - KEY_HALF) * unit
