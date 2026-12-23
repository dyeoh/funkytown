"""Rigid-pose particle filter for the figure Lie Detector.

Many guesses of the target's pose (x, y, angle, velocity, spin) are kept alive at once, each
scored against the field with the cues of ``cues.py``, and resampled. While the target is still
white the strong cues (outline, lightness) lead; after the fade: field difference and leftover
motion on the rim plus outline alignment. The fixed random seed makes a run repeatable.

    pose_filter = PoseFilter(lock_xy_play, lock_mask_play, t0)
    x, y = pose_filter.update(play_bgr, t)          # play px

Ported from the research repository (bubut ``lie_detector/figure_seg/rppf.py``) with identical
arithmetic: the same clips give the same output to the last digit.

Units: half px of the play area, degrees, seconds, unless stated.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from .background import FieldMotion
from .cues import Cues, DiscSampler, LetterMask, Maps, Sampler, cover_crosshair, cues, difference, neutral
from .cursor import CursorFilter, cursor_disc
from .field import (
    HALF_H,
    HALF_W,
    SCALE,
    Mask,
    Picture,
    Point,
    Pose,
    SharedField,
    Stopwatch,
    Took,
    field_shift,
    no_stopwatch,
    since,
)
from .step_clock import StepClock
from .template import Template, edge_map, symmetry_period

N_PARTICLES = 128
SEED = 7
ANG_JITTER = 1.5  # deg per field
TURN_SHARE = 0.2  # most particles cruise, this share may turn hard
CRUISE = (250.0, 0.6, 600.0)  # acceleration (px / s^2), position jitter (px / field), spin acceleration
TURN = (1400.0, 2.0, 1200.0)
WALL = 11.0  # inside the play area where the target's centre turns back
WALL_V = 30.0  # it slides along the edge first: a particle there keeps its speed along
WALL_NUDGE = 0.2  # the wall, loses the speed into it, and this share gets WALL_V back in
VEL_DAMP = 0.96  # per field after the fade: without evidence the speed must not grow
FIELD_S = 0.05  # s: the field the per-field numbers above were tuned on; a longer one is
# predicted as several of these
MOTION_REF_S = 0.05  # s: the own-motion cue is px per field, so it grows with the field's length
# (live, 2026-12-16: 0.5 at 31 ms, 3.3 at 188 ms) while its weight was fitted on this one: over a
# longer field it is scaled back
RIM_INSIDE = 1.0  # white phase: this share of the outline cue must be "lighter inside"
OUTLIER_X = 2.5  # after the fade: motion evidence this many times its running level is not
OUTLIER_EMA = 0.1  # the target (a tooltip, a scene cut): motion cues off for the field
OUTLIER_DAMP = 0.92  # and the velocities damped
STALL_SPEED = 25.0  # px / s relative to the background: slower than this after the fade is a
STALL_PENALTY = 1.0  # decoy's behaviour; score units
LATCH_EMA = 0.3  # visible / faded as a smoothed value that needs outline support and
LATCH_RIM = 0.45  # latches to 'faded' only after LATCH_FRAMES fields without contrast
LATCH_FRAMES = 7
INIT_POS, INIT_ANG = 1.5, 4.0  # spread at the launch
INIT_V, INIT_SPIN = 60.0, 120.0
PROPOSE_POS, PROPOSE_V = 2.0, 45.0  # spread of particles restarted at a second opinion
RESAMPLE_BELOW = 0.5  # effective share of particles
LEAD_S = 0.035  # aim this far ahead along the pose's velocity and spin
HOLD_SHIFT = 6  # searched around the lock position during the countdown
HOLD_SPAN = 15  # deg per field the white shape may turn in place
HOLD_GAIN = 0.01  # a turn must fit this much better than no turn
LAUNCH_MOVE = 3.0  # off the lock position, two fields running: launched
LAUNCH_FIELDS = 2
LAUNCH_OVERLAP = 0.6  # ... or the footprint keeps less than this share of its white
LAUNCH_TIMEOUT_S = 6.0
WHITE_REL = 0.5
VISIBLE_BELOW = 0.5  # visible share under this: the after-fade rules apply
LITE_FULL = 0.12  # the shape this much lighter than the ring around it: fully visible
LITE_NONE = 0.03  # below this: only the after-fade cues
LITE_FRAMES = 3  # median over this many fields
# Weights per unit cue, fitted on true-vs-distractor cue differences on trusted label frames.
FADED_GAIN = 3.0
RING_CUES = ("mot_rim", "dif_rim")  # read on the angle-free ring (solid shapes)
Weights = tuple[tuple[str, float], ...]
W_WHITE: Weights = (("rim", 9.0), ("lite", 2.7))
W_WHITE_THIN: Weights = (("rim", 6.6), ("lite", 4.4))
W_FADED: Weights = (("rim", 1.9), ("smooth", 0.4), ("mot_rim", 0.9), ("dif_rim", 13.1))
W_FADED_THIN: Weights = (("rim", 2.1), ("mot_rim", 0.3), ("dif_rim", 6.6))

Proposal = tuple[Point, Point, float]  # a second tracker's (position, velocity, share of the particles)


class PoseFilter:
    """Lock-on shape -> cursor point, field by field."""

    def __init__(
        self, lock_xy: Point, lock_mask: Mask, t0: float, *, seed: int = SEED, stopwatch: Stopwatch = no_stopwatch
    ) -> None:
        self.fields = FieldMotion(lock_xy, lock_mask)
        self.background_took: Took = (0.0, 0.0)  # the last update's background step: (wall ms, thread CPU ms)
        self.lock_xy: Point = (float(self.fields.lock_xy[0]), float(self.fields.lock_xy[1]))
        self.tpl = Template(self.fields.lock_mask)
        self.smp = Sampler(self.tpl)
        self.disc = DiscSampler(self.tpl, self.smp.thin)
        self.period = symmetry_period(self.tpl)
        self.size = float(np.sqrt(self.tpl.base.sum()))
        self.rng = np.random.default_rng(seed)
        self.cursor = CursorFilter(self.lock_xy, t0)
        self.t_lock, self.t_prev = t0, t0
        self.clock, self.stopwatch = StepClock(), stopwatch
        self.launched, self.mode = False, "hold"
        self.hold_theta, self.hold_omega, self.hold_t = 0.0, 0.0, t0
        self.hold_fit: tuple[float, float, float] | None = None
        self.moved = 0
        self.white0: int | None = None
        self.white_share, self.faded, self.no_contrast = 1.0, False, 0
        self.lite_hist: list[float] = []
        self.lite_top = 0.0
        self.prev_gray: Picture | None = None
        self.f_level: float | None = None
        self.outlier = False
        self.letters = LetterMask()
        self.p: Any = None  # particles (N, 6): x, y, angle, vx, vy, spin; None until the launch
        self.w: Any = None  # their weights
        self.dt = 0.05  # s the motion cues were measured over ...
        self.pair_dt: float | None = None  # ... if not since the last field solved
        self.step = 0.05  # s the particles were moved on, for the log
        self.pose: Pose = (self.lock_xy[0], self.lock_xy[1], 0.0)
        self.led = self.pose  # the pose the cursor point was aimed at
        self.vel: Point = (0.0, 0.0)
        self.spin = 0.0
        self.mask = self.tpl.mask_at(*self.pose)
        self.score = 0.0
        self.faded_score: float | None = None
        self.n_fields = 0  # distinct fields consumed
        self.n_eff, self.spread = float(N_PARTICLES), 0.0  # for the log
        self.here: Cues | None = None  # cue values at the pose, for the log

    @property
    def est(self) -> Point:
        """The cursor point (play px)."""
        return self.cursor.out[0] / SCALE, self.cursor.out[1] / SCALE

    def update(
        self, play_bgr: Picture, t: float, proposal: Proposal | None = None, shared: SharedField | None = None
    ) -> Point:
        """One frame -> the cursor point (play px).

        ``proposal``: (xy, velocity, share) from a second tracker, or None. ``shared``: that tracker's
        prepared field and optical flow (``MotionTracker.shared``).
        """
        started = self.stopwatch()
        field = self.fields.step(play_bgr, self.pose[:2], shared)
        self.background_took = since(self.stopwatch, started)
        if field is None or self.fields.white is None:
            return self.est
        self.n_fields += 1
        gray, res, background = field
        gray = gray.astype(np.float32)
        white = np.clip((gray - self.fields.white[0]) / self.fields.white[1], 0, 1)
        if not self.launched and self._holding(gray, white, t):
            self.prev_gray, self.t_prev = gray, t
            self.cursor.hold(self.lock_xy, t)
            return self.est
        maps = _field_maps(play_bgr, (gray, self.prev_gray), res, background, self.fields.band, self.letters)
        if self.p is None:
            self._launch()
        else:
            shift = None if maps.bg is None else field_shift(maps.bg)
            elapsed = max(1e-3, t - self.t_prev)
            self._predict(elapsed if self.pair_dt else self.clock.dt(elapsed, shift))
            self.step, self.dt = self.dt, self.pair_dt or self.dt
            if proposal is not None:
                self._propose(*proposal)
        self._weigh(maps)
        self._estimate(maps)
        self._resample()
        self.prev_gray, self.t_prev = gray, t
        self._aim(t)
        return self.est

    def _aim(self, t: float) -> None:
        """The cursor point: the shape's deepest point at the pose ``LEAD_S`` ahead, kept inside its outline."""
        self.led = (
            float(np.clip(self.pose[0] + self.vel[0] * LEAD_S, 0, HALF_W - 1)),
            float(np.clip(self.pose[1] + self.vel[1] * LEAD_S, 0, HALF_H - 1)),
            self.pose[2] + self.spin * LEAD_S,
        )
        depth = cv2.distanceTransform(self.tpl.mask_at(*self.led).astype(np.uint8), cv2.DIST_L2, 3)
        self.cursor.aim(self.tpl.aim_at(*self.led), t, depth)

    # --- countdown ----------------------------------------------------------------

    def _holding(self, gray: Picture, white: Picture, t: float) -> bool:
        """True while the white target still waits on its lock position. Follows its turn in place."""
        rim = edge_map(gray)
        still = self.tpl.fit(white, rim, self.lock_xy, self.hold_theta, 0, HOLD_SHIFT)[3]
        fit_x, fit_y, theta, turned = self.tpl.fit(white, rim, self.lock_xy, self.hold_theta, HOLD_SPAN, HOLD_SHIFT)
        rate = 0.0
        if turned > still + HOLD_GAIN and self.period > HOLD_SPAN:
            rate = (theta - self.hold_theta) / max(1e-3, t - self.hold_t)
            self.hold_theta = theta
        self.hold_omega = 0.7 * self.hold_omega + 0.3 * rate
        footprint = self.tpl.mask_at(self.lock_xy[0], self.lock_xy[1], self.hold_theta)
        on = int(((white > WHITE_REL) & footprint).sum())
        if self.white0 is None:
            self.white0 = max(on, 1)
        off = float(np.hypot(fit_x - self.lock_xy[0], fit_y - self.lock_xy[1]))
        self.moved = self.moved + 1 if off >= LAUNCH_MOVE else 0
        prev_fit, self.hold_fit = self.hold_fit, (fit_x, fit_y, t)
        left = self.moved >= LAUNCH_FIELDS
        gone = left or on < LAUNCH_OVERLAP * self.white0 or t - self.t_lock > LAUNCH_TIMEOUT_S
        if not gone:
            self.hold_t = t
            return True
        self.launched, self.mode = True, "track"
        velocity, start = (0.0, 0.0), self.lock_xy
        if left:
            start = (fit_x, fit_y)
        if prev_fit is not None and left:
            dt = max(1e-3, t - prev_fit[2])
            velocity = ((fit_x - prev_fit[0]) / dt, (fit_y - prev_fit[1]) / dt)
        self.pose = (*start, self.hold_theta)
        self.vel, self.spin = velocity, self.hold_omega
        return False

    # --- the filter ---------------------------------------------------------------

    def _launch(self) -> None:
        n, rng = N_PARTICLES, self.rng
        columns = [
            self.pose[0] + rng.normal(0, INIT_POS, n),
            self.pose[1] + rng.normal(0, INIT_POS, n),
            self.pose[2] + rng.normal(0, INIT_ANG, n),
            self.vel[0] + rng.normal(0, INIT_V, n),
            self.vel[1] + rng.normal(0, INIT_V, n),
            self.spin + rng.normal(0, INIT_SPIN, n),
        ]
        self.p = np.stack(columns, 1).astype(np.float32)
        self.w = np.full(n, 1.0 / n)

    def _predict(self, dt: float) -> None:
        """Move every particle ``dt`` seconds on, as that many ordinary fields."""
        fields = max(1, round(dt / FIELD_S))
        for _ in range(fields):
            self._predict_field(dt / fields)
        self.dt = dt

    def _predict_field(self, dt: float) -> None:
        p, rng, n = self.p, self.rng, len(self.p)
        hard = rng.random(n) < TURN_SHARE
        accel, jitter, spin = (np.where(hard, TURN[i], CRUISE[i]) for i in range(3))
        p[:, 3] += rng.normal(0, 1, n) * accel * dt
        p[:, 4] += rng.normal(0, 1, n) * accel * dt
        p[:, 5] += rng.normal(0, 1, n) * spin * dt
        p[:, 0] += p[:, 3] * dt + rng.normal(0, 1, n) * jitter
        p[:, 1] += p[:, 4] * dt + rng.normal(0, 1, n) * jitter
        p[:, 2] += p[:, 5] * dt + rng.normal(0, ANG_JITTER, n)
        if self.outlier:
            p[:, 3:5] *= OUTLIER_DAMP
        elif self.white_share < VISIBLE_BELOW:
            p[:, 3:5] *= VEL_DAMP
        for axis, limit in ((0, HALF_W - 1), (1, HALF_H - 1)):  # the play area's walls
            low, high = WALL, limit - WALL
            speed = p[:, 3 + axis]
            under, over = p[:, axis] < low, p[:, axis] > high
            nudge = rng.random(n) < WALL_NUDGE
            speed[under] = np.maximum(speed[under], 0.0) + WALL_V * nudge[under]
            speed[over] = np.minimum(speed[over], 0.0) - WALL_V * nudge[over]
            p[:, axis] = np.clip(p[:, axis], low, high)

    def _weigh(self, maps: Maps) -> None:
        shape_cues = neutral(cues(maps, self.smp, self.p[:, :3]))
        ring_cues = None
        if not self.smp.thin:
            ring_cues = neutral(cues(maps, self.disc, self.p[:, :3]))
        for values in (shape_cues, ring_cues):
            if values is not None:
                values["mot_rim"] = values["mot_rim"] * min(1.0, MOTION_REF_S / max(1e-3, self.dt))
        score, faded = pose_scores(shape_cues, ring_cues, self.white_share)
        self.outlier = False
        if self.white_share < VISIBLE_BELOW:
            level = _expected_level(self.w, score, faded)
            if self.f_level is not None and level > OUTLIER_X * self.f_level:
                self.outlier = True
                score, faded = pose_scores(shape_cues, ring_cues, self.white_share, motion=False)
            elif self.f_level is None:
                self.f_level = level
            else:
                self.f_level = (1 - OUTLIER_EMA) * self.f_level + OUTLIER_EMA * level
            if maps.bg is not None:
                score = score - STALL_PENALTY * _stalled(self.p, maps.bg, max(1e-3, self.dt))
        ok = shape_cues["ok_fill"]
        log_w = np.log(np.maximum(self.w, 1e-12)) + score
        log_w -= log_w.max()
        weights = np.exp(log_w)
        self.w = weights / weights.sum()
        self.scores, self.s_faded = score, faded
        self.lite_top = float(np.percentile(shape_cues["lite"][ok], 90)) if ok.any() else 0.0

    def _estimate(self, maps: Maps) -> None:
        top = np.argsort(self.w)[len(self.w) // 2 :]
        w = self.w[top] / self.w[top].sum()
        p = self.p[top]
        x, y = float(w @ p[:, 0]), float(w @ p[:, 1])
        wave = 2 * np.pi / self.period  # angles are the same every `period` degrees
        ref = float(self.pose[2])
        mean = float(np.angle(np.sum(w * np.exp(1j * wave * np.radians(p[:, 2] - ref)))) / wave)
        self.pose = (x, y, ref + np.degrees(mean))
        self.vel, self.spin = (float(w @ p[:, 3]), float(w @ p[:, 4])), float(w @ p[:, 5])
        self.mask = self.tpl.mask_at(*self.pose)
        self.score = float(w @ self.scores[top])
        self.faded_score = float(w @ self.s_faded[top])  # keeps its scale across the fade
        self.n_eff = 1.0 / float(np.sum(self.w**2))
        self.spread = float(np.sqrt(w @ ((p[:, 0] - x) ** 2 + (p[:, 1] - y) ** 2)))
        here = cues(maps, self.smp, np.array([self.pose], np.float32))
        if not here["ok_fill"][0]:
            here["lite"][0] = self.lite_top  # the crosshair hides the fill there
        self.here = here
        self._visibility(here)

    def _visibility(self, here: Cues) -> None:
        """Update the visible share from the lightness contrast at the pose; latch 'faded'."""
        self.lite_hist = [*self.lite_hist, max(float(here["lite"][0]), self.lite_top)][-LITE_FRAMES:]
        lite = float(np.median(self.lite_hist))
        now = float(np.clip((lite - LITE_NONE) / (LITE_FULL - LITE_NONE), 0.0, 1.0))
        if not self.faded:
            if float(here["rim"][0]) < LATCH_RIM and here["ok_rim"][0]:
                now = 0.0  # pale background without the outline
            self.white_share = (1 - LATCH_EMA) * self.white_share + LATCH_EMA * now
            self.no_contrast = self.no_contrast + 1 if lite < LITE_NONE else 0
            if self.no_contrast >= LATCH_FRAMES:
                self.faded, self.white_share = True, 0.0
        self.mode = "white" if self.white_share > VISIBLE_BELOW else "track"

    def _propose(self, xy: Point, velocity: Point, share: float) -> None:
        """A second opinion: the worst ``share`` of the particles restart there with an ordinary weight.

        The evidence of the next fields decides whether they live.
        """
        n = int(share * len(self.w))
        if n < 1:
            return
        worst = np.argsort(self.w)[:n]
        rng = self.rng
        self.p[worst, 0] = xy[0] + rng.normal(0, PROPOSE_POS, n)
        self.p[worst, 1] = xy[1] + rng.normal(0, PROPOSE_POS, n)
        self.p[worst, 2] = self.pose[2] + rng.uniform(-0.5, 0.5, n) * min(self.period, 360.0)
        self.p[worst, 3] = velocity[0] + rng.normal(0, PROPOSE_V, n)
        self.p[worst, 4] = velocity[1] + rng.normal(0, PROPOSE_V, n)
        self.p[worst, 5] = self.spin + rng.normal(0, INIT_SPIN, n)
        self.w[worst] = float(np.median(self.w))
        self.w /= self.w.sum()

    def _resample(self) -> None:
        n = len(self.w)
        if 1.0 / float(np.sum(self.w**2)) >= RESAMPLE_BELOW * n:
            return
        edges = np.cumsum(self.w)
        edges[-1] = 1.0
        picks = np.searchsorted(edges, (self.rng.random() + np.arange(n)) / n)
        self.p = self.p[picks].copy()
        self.w = np.full(n, 1.0 / n)


def _field_maps(
    play_bgr: Picture,
    grays: tuple[Picture, Picture | None],
    res: Picture,
    background: Picture,
    band: Mask | None,
    letters: LetterMask,
) -> Maps:
    """The cue maps of one field: ``grays`` are its own and the one before it, ``band`` the countdown's text."""
    gray, prev_gray = grays
    dif = np.zeros_like(gray)
    if prev_gray is not None:
        dif = difference(gray, prev_gray, background)
    invalid = np.zeros(gray.shape, np.uint8)
    disc = cursor_disc(play_bgr)
    if disc is not None:  # our own crosshair sits on the target
        cover_crosshair(invalid, disc, 1)
    seen = gray
    if band is None:
        letters.forget()
    else:  # START: the shape is drawn ON the letters
        seen = letters.look(play_bgr, invalid, band)
    maps = Maps(seen, res, invalid > 0, dif)
    if prev_gray is not None:
        maps.bg = background
    return maps


def pose_scores(
    shape_cues: Cues, ring_cues: Cues | None, white_share: float, *, motion: bool = True
) -> tuple[Picture, Picture]:
    """(score, its after-fade part) per particle.

    White-phase cues fade out with the shape (``white_share``); the after-fade cues are always on.
    For a solid shape the motion cues are read on the angle-free ring, the outline cue on the shape
    itself; strokes have no ring (``ring_cues`` None).
    """
    thin = ring_cues is None
    faded: Any = 0
    for name, weight in W_FADED_THIN if thin else W_FADED:
        on_ring = name in RING_CUES
        if on_ring and not motion:
            continue
        source = ring_cues if (on_ring and ring_cues is not None) else shape_cues
        faded = faded + weight * source[name]
    faded = FADED_GAIN * faded
    weights = W_WHITE_THIN if thin else W_WHITE
    white: Any = 0
    for name, weight in weights:
        white = white + weight * shape_cues[name]
    # a white shape has a dark border: lighter inside
    inside = np.maximum(0.0, -shape_cues["rim_sgn"]) - shape_cues["rim"]
    white = white + RIM_INSIDE * weights[0][1] * inside
    return white_share * white + faded, faded


def _expected_level(w: Picture, score: Picture, faded: Picture) -> float:
    """The after-fade score where the weight is about to go: a few particles carry a spike."""
    log_w = np.log(np.maximum(w, 1e-12)) + score
    log_w = np.exp(log_w - log_w.max())
    return float(log_w @ faded / log_w.sum())


def _stalled(p: Picture, background: Picture, dt: float) -> Picture:
    """0..1 per particle: how nearly it sits still on the background (a decoy's behaviour)."""
    xi = np.clip(np.rint(p[:, 0]).astype(int), 0, HALF_W - 1)
    yi = np.clip(np.rint(p[:, 1]).astype(int), 0, HALF_H - 1)
    relative = np.hypot(p[:, 3] + background[yi, xi, 0] / dt, p[:, 4] + background[yi, xi, 1] / dt)
    return np.clip(1.0 - relative / STALL_SPEED, 0.0, 1.0)
