"""Motion tracker for the figure Lie Detector: the one thing that does not move with the background.

The round: a textured background (relief plus embossed decoy copies of the target) pans and warps
almost rigidly; the target moves on its own path and its white fill fades within 1-2 s, after
which it looks like a decoy. So:

1. Half-size grey play area with our green crosshair painted out (``field.prepare``).
2. Dense DIS optical flow between consecutive *different* fields (the capture repeats fields).
3. Background motion: a quadratic flow field fitted with Huber reweighting away from the predicted
   target; what is left over is the target's own motion (the decoys move with the field). A second
   layer that many decoy insides share is removed as well.
4. Score: leftover motion averaged over a rim-weighted disc of the target's size; while the target
   is still white the whiteness leads.
5. Constant-velocity Kalman filter with a gate; coasts when the evidence is weak, and jumps to a
   confirmed far peak after being lost.

Ported from the research repository (bubut ``lie_detector/solvers/figure_flow.py``) with identical
arithmetic. Here it is only the second opinion of the pose filter (``tracker.py``): its state ``x``
and its prepared field are used, so the research version's own cursor point is not computed.

Units: half px of the play area, seconds.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import cv2
import numpy as np

from .appearance import Appearance
from .background import (
    BORDER_PX,
    CROSSHAIR_GROW,
    LAYER2_EXCLUDE,
    QuadraticBackground,
    inner_mask,
    remove_layer2,
    sourced,
)
from .field import (
    COUNTDOWN_BAND,
    SCALE,
    Mask,
    Picture,
    Point,
    SharedField,
    field_shift,
    flow_between,
    grown,
    is_repeat,
    peak_offset,
    prepare,
)
from .step_clock import StepClock

CROSS_KEEP_R = 1.2  # x radius: near the prediction the painted-out crosshair still scores
COUNTDOWN_AFTER_S = 1.0  # START lingers this long after the target starts moving
RIM_INTERIOR = 0.4  # score kernel: interior weight (a flat fill barely shows in the flow)
RIM_IN, RIM_OUT = 0.6, 1.15  # x radius: the rim shell, weight 1
SMOOTH_SIGMA = 1.5
WHITE_FROM = 232.0  # grey level where 'white' starts if the lock field cannot tell
WHITE_BG_MARGIN = 8.0  # 'white' = above the background's brightest at the lock + this
WHITE_FROM_RANGE = (200.0, 240.0)
WHITE_BG_PCT = 99.9
WHITE_BG_MIN_PX = 500
WHITE_SPAN = 20.0
WHITE_GONE = 0.4  # whiteness below this share of the lock's: the fill has faded
WHITE_SCORE_GAIN = 3.0
WHITE_MEAS_SHARE = 0.5  # the white blob is the measurement while this share of it remains
WHITE_MEAS_R = 0.25  # its measurement noise (x MEAS_SIGMA^2): tight
TMPL_S = 1.2  # after the white blob is gone, follow the target's look this long
LAUNCH_OVERLAP = 0.6  # the lock footprint keeps this share of its white: still waiting
LAUNCH_TIMEOUT_S = 4.0
LOCK_ZONE_GROW = 3  # before the target moves, its white is looked for only here
BLEND_S = 0.8  # whiteness -> motion over this long after the target starts moving
MOTION_LEADS = 0.5  # blend above this: the motion decides
MOVE_PX = 4.0  # from the lock: the target has started moving
MOVE_FALLBACK_S = 3.0
MOTION_MIN = 0.6  # disc-mean leftover per field below which a far peak is not evidence
MOTION_MIN_RATE = 12.0  # ... per second for the tracked peak
TIE_RATIO = 0.85  # second candidate within this share of the best: ambiguous
MEAS_SIGMA = 3.0
ACCEL_SIGMA = 250.0  # process noise (half px / s^2)
P_INIT = (9.0, 9.0, 36.0, 36.0)  # initial / reset covariance (position, velocity)
P_RESTART = (16.0, 16.0, 144.0, 144.0)
GATE_CHI2 = 9.21
GATE_MAX = 1.5  # x target size
COAST_DAMP = 0.96
R_WEAK = 4.0
EDGE_COVER_MIN = 0.6  # a candidate's disc must be this much inside the sourced area
VALID_COVER_MIN = 0.45  # ... and this much valid
REACQ_S = 0.4  # weak this long: search the whole field
REACQ_RATIO = 2.0  # a far peak must beat the field's median disc score by this
REACQ_BEAT = 1.5  # ... and the best in-gate candidate by this
REACQ_CONFIRM = 2  # fields in a row the far peak must hold
REACQ_DOMINATE = float("inf")  # module-state: a number; while not lost a far peak never wins
REACQ_DOMINATE_FRAMES = 5
NO_SCORE = -1.0


class _Scores(NamedTuple):
    """The score maps of one field."""

    score: Picture
    motion: Picture  # disc mean of the leftover motion
    white: Picture | None  # disc mean of the whiteness, None once only the motion counts
    cover: Picture  # how much of each disc is valid


class _Peak(NamedTuple):
    """The best candidate inside the gate."""

    candidates: Picture
    ix: Any
    iy: Any
    best: float
    tie: bool
    weak: bool


class MotionTracker:
    """Track the target from the lock-on (play px point, white mask in play px)."""

    def __init__(self, lock_xy: Point, lock_mask: Mask, t0: float) -> None:
        self.size = _size_from_mask(lock_mask)  # diameter
        small = cv2.resize(lock_mask.astype(np.uint8), None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_NEAREST)
        self.lock_mask: Mask = small > 0
        self.radius = max(3, round(self.size / 2))
        self.kernel = _rim_kernel(self.radius)
        self.lock_zone: Mask = grown(self.lock_mask.astype(np.uint8), LOCK_ZONE_GROW) > 0
        self.lock_xy: Point = (lock_xy[0] * SCALE, lock_xy[1] * SCALE)
        self.x: Picture = np.array([self.lock_xy[0], self.lock_xy[1], 0.0, 0.0])  # position, velocity
        self.covariance: Picture = np.diag(P_INIT)
        self.t, self.t_lock = t0, t0
        self.clock, self.released = StepClock(), False
        self.pair_dt: float | None = None  # s from the field motion is measured against, if not the last one solved
        self.dt_used, self.n_new = 0.05, 0  # for the tracker judging this one's speed
        self.prev: Any = None  # last different field ...
        self.prev_mask: Any = None  # ... and its crosshair mask
        self.dis = cv2.DISOpticalFlow.create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        self.moved_at: float | None = None
        self.mode, self.evidence = "init", 0.0
        self.neutral: Any = None  # colourless pixels of the current field
        self.lock_white0: int | None = None  # white pixels on the lock footprint at first
        self.white0: float | None = None  # whiteness around the target at the lock
        self.white_n0: int | None = None  # white pixel count of the target at the lock
        self.white_from: Any = None  # this round's 'white' grey level, read from the first field
        self.white_last: float | None = None  # last time the white blob was measured
        self.appearance = Appearance(self.size)
        self.lost_since: float | None = None
        self.reacq: tuple[Any, Any, int] | None = None  # (x, y, count): a far peak being confirmed
        self.shared: Any = None  # this field, prepared, for the pose filter (a SharedField)
        self._background = QuadraticBackground(self.size)

    def update(self, play_bgr: Picture, t: float, prepared: tuple[Picture, Mask, Mask] | None = None) -> None:
        """Process one frame. ``prepared``: ``prepare(play_bgr)``, if the caller has it already."""
        gray, cross, self.neutral = prepared or prepare(play_bgr)
        shared: SharedField = {"gray": gray, "cross": cross, "flow": None, "prev": None}
        self.shared = shared
        dt = max(1e-3, t - self.t)
        if self.prev is not None and is_repeat(gray, self.prev):
            return  # nothing new
        self.t = t
        flow = None
        if self.released and self.prev is not None:  # the countdown's gaps say nothing
            flow = flow_between(self.dis, gray, self.prev)
            if self.pair_dt is None:
                dt = self.clock.dt(dt, field_shift(flow))
        self.dt_used, self.n_new = dt, self.n_new + 1
        self.x, self.covariance = _predicted(self.x, self.covariance, dt)
        _keep_inside(self.x, gray.shape, self.radius)
        if self.white_from is None:
            self.white_from = _white_level(gray, self.lock_mask, self.lock_xy, self.size)
        if self._holding(gray, t):
            self.prev, self.prev_mask = gray, cross  # flow starts from the last held field
            return
        self.released = True
        if self.prev is None:
            self.prev, self.prev_mask = gray, cross
            return
        self._track(gray, cross, flow, t, dt)

    def restart(self, xy: Picture | Point, velocity: Point, t: float) -> None:
        """Start again from another tracker's state."""
        self.x = np.array([xy[0], xy[1], velocity[0], velocity[1]], float)
        self.covariance = np.diag(P_RESTART)
        self.moved_at = t - 1.0
        self.lost_since, self.reacq = None, None
        self.appearance.forget()

    # --- steps ------------------------------------------------------------------

    def _track(self, gray: Picture, cross: Mask, flow: Picture | None, t: float, dt: float) -> None:
        """One field. ``prev`` moves on only once its motion is known: a failure leaves the last field in place."""
        shape = (gray.shape[0], gray.shape[1])
        base = inner_mask(shape)
        if self.moved_at is None or t - self.moved_at < COUNTDOWN_AFTER_S:
            x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
            base[y0:y1, x0:x1] = False
        hidden = np.zeros(shape, bool)
        crosses = cross | self.prev_mask  # where our crosshair is or was in the field before
        if crosses.any():
            hidden = grown(crosses.astype(np.uint8), CROSSHAIR_GROW) > 0
        valid = base & ~hidden
        if flow is None:
            flow = flow_between(self.dis, gray, self.prev)
        # current -> previous: the flow (and its leftover) sits at the CURRENT field's pixels
        self.shared["flow"], self.shared["prev"] = flow, self.prev
        background = self._background.fit(flow, valid, self.x)
        from_inside = sourced(background)
        exclude = LAYER2_EXCLUDE * self.size
        res = remove_layer2(flow - background, valid & from_inside, (self.x[0], self.x[1]), exclude)
        self.prev, self.prev_mask = gray, cross
        near = _within(shape, self.x[0], self.x[1], CROSS_KEEP_R * self.radius)
        self._measure(gray, res, base & from_inside & (~hidden | near), t, self.pair_dt or dt, from_inside)

    def _holding(self, gray: Picture, t: float) -> bool:
        """Countdown: hold on the lock footprint until it loses its white or ``LAUNCH_TIMEOUT_S`` passes."""
        if self.moved_at is not None or self.lock_mask.shape != gray.shape:
            return False
        on = int(((gray >= self.white_from) & self.neutral & self.lock_mask).sum())
        if self.lock_white0 is None:
            self.lock_white0 = max(on, 1)
        if on >= LAUNCH_OVERLAP * self.lock_white0 and t - self.t_lock < LAUNCH_TIMEOUT_S:
            self.x = np.array([self.lock_xy[0], self.lock_xy[1], 0.0, 0.0])
            self.mode = "hold"
            return True
        self.moved_at = t
        self.covariance = np.diag(P_INIT)
        return False

    def _blend(self, gray: Picture, t: float) -> float:
        """0 while the white fill leads, 1 once only the motion counts."""
        px, py = self.x[0], self.x[1]
        off = np.hypot(px - self.lock_xy[0], py - self.lock_xy[1])
        if self.moved_at is None and (off > MOVE_PX or t - self.t_lock > MOVE_FALLBACK_S):
            self.moved_at = t
        alpha = 0.0
        if self.moved_at is not None:
            alpha = float(np.clip((t - self.moved_at) / BLEND_S, 0, 1))
        white_here = _white_at(gray, self.x, self.radius, self.white_from)
        if self.white0 is None:
            self.white0 = white_here
        if self.white0 > 0 and white_here < WHITE_GONE * self.white0:
            alpha = 1.0  # no longer white (it may fade dark)
            if self.moved_at is None:
                self.moved_at = t
        return alpha

    def _measure(self, gray: Picture, res: Picture, valid: Mask, t: float, dt: float, from_inside: Mask) -> None:
        px, py = self.x[0], self.x[1]
        alpha = self._blend(gray, t)
        maps = _score_maps(gray, res, valid, alpha, self.kernel, self.white_from)
        gate_r = _gate_radius(self.covariance, self.size, self.radius)
        weight = self.kernel.sum()
        eligible = maps.cover >= VALID_COVER_MIN * weight
        eligible &= _disc_sum(from_inside.astype(np.float32), self.kernel) / weight >= EDGE_COVER_MIN
        inside = _within(maps.score.shape, px, py, gate_r) & eligible
        if not inside.any():
            self._coast(t)
            self._reacquire(maps.motion, eligible, valid, NO_SCORE, t, alpha)
            return
        peak = _best_peak(maps, inside, alpha, MOTION_MIN_RATE * dt, self.radius)
        leading = maps.motion if alpha > MOTION_LEADS or maps.white is None else maps.white
        self.evidence = float(leading[peak.iy, peak.ix])
        if peak.weak and peak.tie:
            self._coast(t)
            self._reacquire(maps.motion, eligible, valid, peak.best, t, alpha)
            return
        point, noise = self._position(gray, peak, valid & inside, (t, alpha), gate_r)
        self.x, self.covariance = _corrected(self.x, self.covariance, np.array(point), noise)
        self.appearance.learn(gray, self.x, update=self.white_last is None or self.t - self.white_last < TMPL_S)
        _keep_inside(self.x, gray.shape, self.radius)
        if not (peak.weak or peak.tie):
            self.lost_since = None
        elif self.lost_since is None:
            self.lost_since = t
        self._reacquire(maps.motion, eligible, valid, peak.best, t, alpha)

    def _position(
        self, gray: Picture, peak: _Peak, usable: Mask, at: tuple[float, float], gate_r: float
    ) -> tuple[Point, float]:
        """(where the target is measured, the measurement's noise): its white, then its look, else the peak.

        ``at``: the time and the blend. Sets ``mode``.
        """
        t, alpha = at
        blob = self._white_blob(gray, usable)
        if blob is not None:
            self.mode, self.white_last = "white", t
            return blob, WHITE_MEAS_R
        unsure = peak.weak or peak.tie
        self.mode = "white" if alpha < MOTION_LEADS else "motion"
        if unsure:
            self.mode = "weak"
        if self.mode != "white" and self.white_last is not None and t - self.white_last < TMPL_S:
            match = self.appearance.match(gray, self.x, gate_r)
            if match is not None:
                self.mode = "tmpl"
                return match, WHITE_MEAS_R
        dx, dy = peak_offset(peak.candidates, peak.ix, peak.iy)
        return (peak.ix + dx, peak.iy + dy), R_WEAK if unsure else 1.0

    def _white_blob(self, gray: Picture, usable: Mask) -> Point | None:
        """Centroid of the still-white target inside the gate, while most of its white remains."""
        white = (gray >= self.white_from) & usable & self.neutral
        if self.moved_at is None:
            white &= self.lock_zone  # still waiting: only the target itself
        count = int(white.sum())
        if self.white_n0 is None:
            self.white_n0 = count
            return None
        if count < max(4, WHITE_MEAS_SHARE * self.white_n0):
            return None
        ys, xs = np.nonzero(white)
        return float(xs.mean()), float(ys.mean())

    def _coast(self, t: float) -> None:
        self.mode = "coast"
        self.x[2:4] *= COAST_DAMP
        if self.lost_since is None:
            self.lost_since = t

    def _reacquire(
        self, motion_disc: Picture, eligible: Mask, valid: Mask, best_in_gate: float, t: float, alpha: float
    ) -> None:
        """Lost for ``REACQ_S``: jump to the field's dominant independent motion once it holds."""
        if alpha < MOTION_LEADS:
            return
        lost = self.lost_since is not None and t - self.lost_since >= REACQ_S
        beat = REACQ_BEAT if lost else REACQ_DOMINATE
        fields = REACQ_CONFIRM if lost else REACQ_DOMINATE_FRAMES
        ix, iy, peak = _highest(np.where(eligible, motion_disc, NO_SCORE))
        base = float(np.median(motion_disc[valid])) if valid.any() else 0.0
        far = np.hypot(ix - self.x[0], iy - self.x[1]) > self.radius
        if not far or peak < max(MOTION_MIN, REACQ_RATIO * base) or peak < beat * best_in_gate:
            self.reacq = None
            return
        count = 1
        if self.reacq is not None and np.hypot(ix - self.reacq[0], iy - self.reacq[1]) <= self.radius:
            count = self.reacq[2] + 1
        self.reacq = (ix, iy, count)
        if count < fields:
            return
        self.x = np.array([float(ix), float(iy), 0.0, 0.0])
        self.covariance = np.diag(P_INIT)
        self.mode, self.lost_since, self.reacq = "reacq", None, None


def _white_level(gray: Picture, lock_mask: Mask, lock_xy: Point, size: float) -> float:
    """The round's 'white': just above the brightest background (bar the target and the countdown)."""
    background = np.ones(gray.shape, np.uint8)
    x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
    background[y0:y1, x0:x1] = 0
    if lock_mask.shape == gray.shape:
        background[grown(lock_mask.astype(np.uint8), CROSSHAIR_GROW) > 0] = 0
    else:
        cv2.circle(background, (int(lock_xy[0]), int(lock_xy[1])), int(size), 0, -1)
    if background.sum() < WHITE_BG_MIN_PX:
        return WHITE_FROM
    level = float(np.percentile(gray[background > 0], WHITE_BG_PCT)) + WHITE_BG_MARGIN
    return float(np.clip(level, *WHITE_FROM_RANGE))


def _white_at(gray: Picture, at: Picture, r: int, white_from: float) -> float:
    """The share of white pixels in the square of half side ``r`` around ``at``."""
    h, w = gray.shape
    x, y = at[0], at[1]
    x0, x1 = int(max(0, x - r)), int(min(w, x + r + 1))
    y0, y1 = int(max(0, y - r)), int(min(h, y + r + 1))
    if x0 >= x1 or y0 >= y1:
        return 0.0
    return float((gray[y0:y1, x0:x1] >= white_from).mean())


def _disc_sum(values: Picture, kernel: Picture) -> Picture:
    return cv2.filter2D(values, -1, kernel, borderType=cv2.BORDER_CONSTANT)


def _score_maps(gray: Picture, res: Picture, valid: Mask, alpha: float, kernel: Picture, white_from: float) -> _Scores:
    """Every pixel as the target's centre: leftover motion and, while ``alpha`` is under 1, whiteness on its disc."""
    motion = cv2.GaussianBlur(np.hypot(res[..., 0], res[..., 1]).astype(np.float32), (0, 0), SMOOTH_SIGMA)
    usable = valid.astype(np.float32)
    norm = _disc_sum(usable, kernel) + 1e-3
    motion_disc = _disc_sum(motion * usable, kernel) / norm
    if alpha >= 1.0:
        return _Scores(motion_disc, motion_disc, None, norm)
    white = np.clip((gray.astype(np.float32) - white_from) / WHITE_SPAN, 0, 1)
    white_disc = _disc_sum(white * usable, kernel) / norm
    score = (1 - alpha) * white_disc * WHITE_SCORE_GAIN + alpha * motion_disc
    return _Scores(score, motion_disc, white_disc, norm)


def _gate_radius(covariance: Picture, size: float, radius: int) -> float:
    """How far from the prediction the target may be measured."""
    innovation = covariance[:2, :2] + np.eye(2) * MEAS_SIGMA**2
    gate_r = min(np.sqrt(GATE_CHI2 * float(np.max(np.linalg.eigvalsh(innovation)))), GATE_MAX * size)
    return max(gate_r, radius)


def _within(shape: tuple[int, ...], x: float, y: float, radius: float) -> Mask:
    """The pixels within ``radius`` of (``x``, ``y``)."""
    yy, xx = np.ogrid[0 : shape[0], 0 : shape[1]]
    return (xx - x) ** 2 + (yy - y) ** 2 <= radius**2


def _highest(surface: Picture) -> tuple[Any, Any, float]:
    """(x, y, value) of the largest value; x and y stay numpy's, so adding a float32 offset gives a float64."""
    iy, ix = np.unravel_index(int(np.argmax(surface)), surface.shape)
    return ix, iy, float(surface[iy, ix])


def _best_peak(maps: _Scores, inside: Mask, alpha: float, motion_min: float, radius: int) -> _Peak:
    """The best candidate ``inside`` the gate, and whether it is weak or has a rival."""
    candidates = np.where(inside, maps.score, NO_SCORE)
    ix, iy, best = _highest(candidates)
    far = ~_within(maps.score.shape, ix, iy, 1.5 * radius)
    second = float(np.where(inside & far, maps.score, NO_SCORE).max())
    weak = alpha > MOTION_LEADS and float(maps.motion[iy, ix]) < motion_min
    return _Peak(candidates, ix, iy, best, tie=second > TIE_RATIO * best, weak=weak)


# --- Kalman (constant velocity) ---------------------------------------------


def _predicted(x: Picture, covariance: Picture, dt: float) -> tuple[Picture, Picture]:
    """State and covariance ``dt`` seconds on."""
    transition = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], np.float64)
    gain = np.array([[dt * dt / 2, 0], [0, dt * dt / 2], [dt, 0], [0, dt]])
    return transition @ x, transition @ covariance @ transition.T + gain @ gain.T * ACCEL_SIGMA**2


def _corrected(x: Picture, covariance: Picture, z: Picture, noise: float) -> tuple[Picture, Picture]:
    """State and covariance after measuring the position ``z``."""
    observe = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], np.float64)
    innovation = observe @ covariance @ observe.T + np.eye(2) * MEAS_SIGMA**2 * noise
    gain = covariance @ observe.T @ np.linalg.inv(innovation)
    return x + gain @ (z - observe @ x), (np.eye(4) - gain @ observe) @ covariance


def _keep_inside(x: Picture, shape: tuple[int, ...], radius: int) -> None:
    """Move the position in ``x`` back into the part of the field where the target can be."""
    h, w = shape[0], shape[1]
    r = 0.5 * radius
    x[0] = float(np.clip(x[0], BORDER_PX + r, w - 1 - BORDER_PX - r))
    x[1] = float(np.clip(x[1], BORDER_PX + r, h - 1 - BORDER_PX - r))


def _rim_kernel(r: int) -> Picture:
    """Disc weighting the target's rim over its flat interior (where the flow barely registers)."""
    reach = int(np.ceil(RIM_OUT * r))
    yy, xx = np.mgrid[-reach : reach + 1, -reach : reach + 1].astype(np.float32)
    d = np.hypot(xx, yy)
    inner = np.where(d <= RIM_IN * r, RIM_INTERIOR, 0.0)
    shell = np.where((d > RIM_IN * r) & (d <= RIM_OUT * r), 1.0, 0.0)
    return (inner + shell).astype(np.float32)


def _size_from_mask(mask: Mask) -> float:
    """Target diameter from its white lock-on mask (play px)."""
    ys, xs = np.nonzero(mask)
    extent = max(xs.max() - xs.min(), ys.max() - ys.min())
    return float(np.clip(extent * SCALE, 20, 90))
