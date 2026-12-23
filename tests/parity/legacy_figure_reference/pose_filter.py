"""Rigid-pose particle filter for the figure Lie Detector.

Many guesses of the target's pose (x, y, angle, velocity, spin) are kept
alive at once, each scored against the field with the cues of cues.py, and
resampled. While the target is still white the strong cues (outline,
lightness) lead; after the fade: field difference and leftover motion on the
rim plus outline alignment. The fixed random seed makes a run repeatable.

    pose_filter = PoseFilter(lock_xy_play, lock_mask_play, t0)
    x, y = pose_filter.update(play_bgr, t)          # play px

Ported from the research repo (bubut lie_detector/figure_seg/rppf.py, same
author) with identical arithmetic: the same clips give the same output to
the last digit. Its switches that were off are gone.

Units: half px of the play area, degrees, seconds, unless stated.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from .background import HALF_H, HALF_W, FieldMotion  # reference: was `from src.detection.figure.background`
from .cues import DiscSampler, Maps, Sampler, cues, difference  # reference: was `from src.detection.figure.cues`
from .cursor import CursorFilter, cursor_disc  # reference: was `from src.detection.figure.cursor`
from .motion import SCALE, StepClock, field_shift  # reference: was `from src.detection.figure.motion`
from .template import Template, edge_map, symmetry_period  # reference: was `from src.detection.figure.template`

N_PARTICLES = 128
SEED = 7
ANG_JITTER = 1.5                    # deg per field
TURN_SHARE = 0.2                    # most particles cruise, this share may turn hard
CRUISE = (250.0, 0.6, 600.0)        # acceleration (px / s^2), position jitter (px / field), spin acceleration
TURN = (1400.0, 2.0, 1200.0)
WALL = 11.0                         # inside the play area where the target's centre turns back
WALL_V = 30.0                       # it slides along the edge first: a particle there keeps its speed along
WALL_NUDGE = 0.2                    # the wall, loses the speed into it, and this share gets WALL_V back in
VEL_DAMP = 0.96                     # per field after the fade: without evidence the speed must not grow
FIELD_S = 0.05                      # s: the field the per-field numbers above were tuned on; a longer one is
                                    # predicted as several of these
MOTION_REF_S = 0.05                 # s: the own-motion cue is px per field, so it grows with the field's length
                                    # (live, 2026-12-16: 0.5 at 31 ms, 3.3 at 188 ms) while its weight was fitted
                                    # on this one: over a longer field it is scaled back
LETTER_WHITE, LETTER_FLAT = 205.0, 60.0   # START letters after the launch: the shape is drawn ON them, so
                                    # only their still, white, edge-free insides are unknown
RIM_INSIDE = 1.0                    # white phase: this share of the outline cue must be "lighter inside"
OUTLIER_X = 2.5                     # after the fade: motion evidence this many times its running level is not
OUTLIER_EMA = 0.1                   # the target (a tooltip, a scene cut): motion cues off for the field
OUTLIER_DAMP = 0.92                 # and the velocities damped
STALL_SPEED = 25.0                  # px / s relative to the background: slower than this after the fade is a
STALL_PENALTY = 1.0                 # decoy's behaviour; score units
LATCH_EMA = 0.3                     # visible / faded as a smoothed value that needs outline support and
LATCH_RIM = 0.45                    # latches to 'faded' only after LATCH_FRAMES fields without contrast
LATCH_FRAMES = 7
INIT_POS, INIT_ANG = 1.5, 4.0       # spread at the launch
INIT_V, INIT_SPIN = 60.0, 120.0
PROPOSE_POS, PROPOSE_V = 2.0, 45.0  # spread of particles restarted at a second opinion
RESAMPLE_BELOW = 0.5                # effective share of particles
LEAD_S = 0.035                      # aim this far ahead along the pose's velocity and spin
HOLD_SHIFT = 6                      # searched around the lock position during the countdown
HOLD_SPAN = 15                      # deg per field the white shape may turn in place
HOLD_GAIN = 0.01                    # a turn must fit this much better than no turn
LAUNCH_MOVE = 3.0                   # off the lock position, two fields running: launched
LAUNCH_OVERLAP = 0.6                # ... or the footprint keeps less than this share of its white
LAUNCH_TIMEOUT_S = 6.0
WHITE_REL = 0.5
VISIBLE_BELOW = 0.5                 # visible share under this: the after-fade rules apply
LITE_FULL = 0.12                    # the shape this much lighter than the ring around it: fully visible
LITE_NONE = 0.03                    # below this: only the after-fade cues
LITE_FRAMES = 3                     # median over this many fields
# Weights per unit cue, fitted on true-vs-distractor cue differences on trusted label frames.
FADED_GAIN = 3.0
RING_CUES = ('mot_rim', 'dif_rim')  # read on the angle-free ring (solid shapes)
RIM_CUES = ('rim', 'rim_sgn', 'mot_rim', 'dif_rim')
FILL_CUES = ('lite', 'smooth')
W_WHITE = {'rim': 9.0, 'lite': 2.7}
W_WHITE_THIN = {'rim': 6.6, 'lite': 4.4}
W_FADED = {'rim': 1.9, 'smooth': 0.4, 'mot_rim': 0.9, 'dif_rim': 13.1}
W_FADED_THIN = {'rim': 2.1, 'mot_rim': 0.3, 'dif_rim': 6.6}


class PoseFilter:
    """Lock-on shape -> cursor point, field by field."""

    def __init__(self, lock_xy, lock_mask, t0):
        self.fields = FieldMotion(lock_xy, lock_mask)
        self.background_took = (0.0, 0.0)    # the last update's background step: (wall ms, thread CPU ms)
        self.lock_xy = (float(self.fields.lock_xy[0]), float(self.fields.lock_xy[1]))
        self.tpl = Template(self.fields.lock_mask)
        self.smp = Sampler(self.tpl)
        self.disc = DiscSampler(self.tpl, self.smp.thin)
        self.period = symmetry_period(self.tpl)
        self.size = float(np.sqrt(self.tpl.base.sum()))
        self.rng = np.random.default_rng(SEED)
        self.cursor = CursorFilter(self.lock_xy, t0)
        self.t_lock, self.t_prev = t0, t0
        self.clock = StepClock()
        self.launched, self.mode = False, 'hold'
        self.hold_theta, self.hold_omega, self.hold_t = 0.0, 0.0, t0
        self.hold_fit, self.moved = None, 0
        self.white0 = None
        self.white_share = 1.0
        self.lite_hist = []
        self.faded, self.no_contrast = False, 0
        self.prev_gray = None
        self.f_level, self.outlier = None, False
        self.prev_lit = None
        self.p = None       # particles (N, 6): x, y, angle, vx, vy, spin
        self.w = None
        self.dt = 0.05                                            # s the motion cues were measured over ...
        self.pair_dt = None                                       # ... if not since the last field solved
        self.step = 0.05                                          # s the particles were moved on, for the log
        self.pose = (self.lock_xy[0], self.lock_xy[1], 0.0)
        self.led = self.pose                                      # the pose the cursor point was aimed at
        self.vel, self.spin = (0.0, 0.0), 0.0
        self.mask = self.tpl.mask_at(*self.pose)
        self.score, self.faded_score = 0.0, None
        self.n_fields = 0                                         # distinct fields consumed
        self.n_eff, self.spread = float(N_PARTICLES), 0.0         # for the log
        self.here = None                                          # cue values at the pose, for the log

    @property
    def est(self):
        """The cursor point (play px)."""
        return self.cursor.out[0] / SCALE, self.cursor.out[1] / SCALE

    def update(self, play_bgr, t, proposal=None, shared=None):
        """One frame -> the cursor point (play px).

        proposal: (xy, velocity, share) from a second tracker, or None.
        shared: that tracker's prepared field and optical flow (MotionTracker.shared).
        """
        wall, cpu = time.perf_counter(), time.thread_time()
        field = self.fields.step(play_bgr, self.pose[:2], shared)
        self.background_took = ((time.perf_counter() - wall) * 1000, (time.thread_time() - cpu) * 1000)
        if field is None:
            return self.est
        self.n_fields += 1
        gray, res, background = field
        gray = gray.astype(np.float32)
        white = np.clip((gray - self.fields.white_lo) / self.fields.white_span, 0, 1)
        if not self.launched and self._holding(gray, white, t):
            self.prev_gray, self.t_prev = gray, t
            self.cursor.hold(self.lock_xy, t)
            return self.est
        maps = self._maps(play_bgr, gray, res, background)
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

    def _aim(self, t):
        """The cursor point: the shape's deepest point at the pose LEAD_S ahead, kept inside its outline."""
        self.led = (float(np.clip(self.pose[0] + self.vel[0] * LEAD_S, 0, HALF_W - 1)),
                    float(np.clip(self.pose[1] + self.vel[1] * LEAD_S, 0, HALF_H - 1)),
                    self.pose[2] + self.spin * LEAD_S)
        depth = cv2.distanceTransform(self.tpl.mask_at(*self.led).astype(np.uint8), cv2.DIST_L2, 3)
        self.cursor.aim(self.tpl.aim_at(*self.led), t, depth)

    # --- countdown ----------------------------------------------------------------

    def _holding(self, gray, white, t):
        """True while the white target still waits on its lock position. Follows its turn in place."""
        rim = edge_map(gray)
        still = self.tpl.fit(white, rim, self.lock_xy, self.hold_theta, 0, HOLD_SHIFT)[3]
        fit_x, fit_y, theta, turned = self.tpl.fit(white, rim, self.lock_xy, self.hold_theta, HOLD_SPAN,
                                                   HOLD_SHIFT)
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
        gone = self.moved >= 2 or on < LAUNCH_OVERLAP * self.white0 or t - self.t_lock > LAUNCH_TIMEOUT_S
        if not gone:
            self.hold_t = t
            return True
        self.launched, self.mode = True, 'track'
        velocity, start = (0.0, 0.0), self.lock_xy
        if self.moved >= 2:
            start = (fit_x, fit_y)
        if prev_fit is not None and self.moved >= 2:
            dt = max(1e-3, t - prev_fit[2])
            velocity = ((fit_x - prev_fit[0]) / dt, (fit_y - prev_fit[1]) / dt)
        self.pose = start + (self.hold_theta,)
        self.vel, self.spin = velocity, self.hold_omega
        return False

    # --- the filter ---------------------------------------------------------------

    def _maps(self, play_bgr, gray, res, background):
        dif = np.zeros_like(gray)
        if self.prev_gray is not None:
            dif = difference(gray, self.prev_gray, background)
        invalid = np.zeros(gray.shape, np.uint8)
        disc = cursor_disc(play_bgr)
        if disc is not None:                                      # our own crosshair sits on the target
            centre = (int(round(disc[0] * SCALE)), int(round(disc[1] * SCALE)))
            cv2.circle(invalid, centre, int(np.ceil(disc[2] * SCALE)) + 1, 1, -1)
        seen = gray
        if self.fields.band is None:
            self.prev_lit = None
        else:                                                     # START: the shape is drawn ON the letters
            seen = self._without_glow(play_bgr, invalid)
        maps = Maps(seen, res, invalid > 0, dif)
        if self.prev_gray is not None:
            maps.bg = background
        return maps

    def _without_glow(self, play_bgr, invalid):
        """Lightness without the blue glow; marks the letters' still, white, edge-free insides invalid."""
        small = cv2.resize(play_bgr, (HALF_W, HALF_H), interpolation=cv2.INTER_AREA).astype(np.float32)
        b, g, r = small[..., 0], small[..., 1], small[..., 2]
        seen = np.clip(np.minimum(r, g) - 0.5 * np.maximum(0.0, b - g), 0, 255)
        lit = seen > LETTER_WHITE
        if self.prev_lit is not None:
            gx, gy = cv2.Sobel(seen, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(seen, cv2.CV_32F, 0, 1, ksize=3)
            invalid[lit & self.prev_lit & (np.hypot(gx, gy) < LETTER_FLAT) & self.fields.band] = 1
        self.prev_lit = lit
        return seen

    def _launch(self):
        n, rng = N_PARTICLES, self.rng
        self.p = np.stack([
            self.pose[0] + rng.normal(0, INIT_POS, n), self.pose[1] + rng.normal(0, INIT_POS, n),
            self.pose[2] + rng.normal(0, INIT_ANG, n),
            self.vel[0] + rng.normal(0, INIT_V, n), self.vel[1] + rng.normal(0, INIT_V, n),
            self.spin + rng.normal(0, INIT_SPIN, n)], 1).astype(np.float32)
        self.w = np.full(n, 1.0 / n)

    def _predict(self, dt):
        """Move every particle DT seconds on, as that many ordinary fields."""
        fields = max(1, int(round(dt / FIELD_S)))
        for _ in range(fields):
            self._predict_field(dt / fields)
        self.dt = dt

    def _predict_field(self, dt):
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
        for axis, limit in ((0, HALF_W - 1), (1, HALF_H - 1)):   # the play area's walls
            low, high = WALL, limit - WALL
            speed = p[:, 3 + axis]
            under, over = p[:, axis] < low, p[:, axis] > high
            nudge = rng.random(n) < WALL_NUDGE
            speed[under] = np.maximum(speed[under], 0.0) + WALL_V * nudge[under]
            speed[over] = np.minimum(speed[over], 0.0) - WALL_V * nudge[over]
            p[:, axis] = np.clip(p[:, axis], low, high)

    def _score(self, shape_cues, ring_cues, motion=True):
        """(score, its after-fade part) per particle.

        White-phase cues fade out with the shape; the after-fade cues are
        always on. For a solid shape the motion cues are read on the
        angle-free ring, the outline cue on the shape itself.
        """
        thin = self.smp.thin
        faded = 0
        for name, weight in (W_FADED_THIN if thin else W_FADED).items():
            on_ring = name in RING_CUES
            if on_ring and not motion:
                continue
            source = ring_cues if (on_ring and ring_cues is not None) else shape_cues
            faded = faded + weight * source[name]
        faded = FADED_GAIN * faded
        weights = W_WHITE_THIN if thin else W_WHITE
        white = 0
        for name, weight in weights.items():
            white = white + weight * shape_cues[name]
        # a white shape has a dark border: lighter inside
        inside = np.maximum(0.0, -shape_cues['rim_sgn']) - shape_cues['rim']
        white = white + RIM_INSIDE * weights['rim'] * inside
        return self.white_share * white + faded, faded

    @staticmethod
    def _neutral(values):
        """A cue hidden by the crosshair / the START letters is unknown, not bad: the particles' median."""
        for name in values:
            if name in FILL_CUES:
                ok = values['ok_fill']
            elif name in RIM_CUES:
                ok = values['ok_rim']
            else:
                continue
            fill = float(np.median(values[name][ok])) if ok.any() else 0.0
            values[name] = np.where(ok, values[name], fill)
        return values

    def _weigh(self, maps):
        shape_cues = self._neutral(cues(maps, self.smp, self.p[:, :3]))
        ring_cues = None
        if not self.smp.thin:
            ring_cues = self._neutral(cues(maps, self.disc, self.p[:, :3]))
        for values in (shape_cues, ring_cues):
            if values is not None:
                values['mot_rim'] = values['mot_rim'] * min(1.0, MOTION_REF_S / max(1e-3, self.dt))
        score, faded = self._score(shape_cues, ring_cues)
        self.outlier = False
        if self.white_share < VISIBLE_BELOW:
            log_w = np.log(np.maximum(self.w, 1e-12)) + score     # where the weight is about to go: a few
            log_w = np.exp(log_w - log_w.max())                   # particles carry the spike
            level = float(log_w @ faded / log_w.sum())
            if self.f_level is not None and level > OUTLIER_X * self.f_level:
                self.outlier = True
                score, faded = self._score(shape_cues, ring_cues, motion=False)
            elif self.f_level is None:
                self.f_level = level
            else:
                self.f_level = (1 - OUTLIER_EMA) * self.f_level + OUTLIER_EMA * level
        if maps.bg is not None and self.white_share < VISIBLE_BELOW:
            score = score - STALL_PENALTY * self._stalled(maps.bg)
        ok = shape_cues['ok_fill']
        log_w = np.log(np.maximum(self.w, 1e-12)) + score
        log_w -= log_w.max()
        weights = np.exp(log_w)
        self.w = weights / weights.sum()
        self.scores, self.s_faded = score, faded
        self.lite_top = float(np.percentile(shape_cues['lite'][ok], 90)) if ok.any() else 0.0

    def _stalled(self, background):
        """0..1 per particle: how nearly it sits still on the background (a decoy's behaviour)."""
        xi = np.clip(np.rint(self.p[:, 0]).astype(int), 0, HALF_W - 1)
        yi = np.clip(np.rint(self.p[:, 1]).astype(int), 0, HALF_H - 1)
        dt = max(1e-3, self.dt)
        relative = np.hypot(self.p[:, 3] + background[yi, xi, 0] / dt,
                            self.p[:, 4] + background[yi, xi, 1] / dt)
        return np.clip(1.0 - relative / STALL_SPEED, 0.0, 1.0)

    def _estimate(self, maps):
        top = np.argsort(self.w)[len(self.w) // 2:]
        w = self.w[top] / self.w[top].sum()
        p = self.p[top]
        x, y = float(w @ p[:, 0]), float(w @ p[:, 1])
        wave = 2 * np.pi / self.period                            # angles are the same every `period` degrees
        ref = float(self.pose[2])
        mean = float(np.angle(np.sum(w * np.exp(1j * wave * np.radians(p[:, 2] - ref)))) / wave)
        self.pose = (x, y, ref + np.degrees(mean))
        self.vel, self.spin = (float(w @ p[:, 3]), float(w @ p[:, 4])), float(w @ p[:, 5])
        self.mask = self.tpl.mask_at(*self.pose)
        self.score = float(w @ self.scores[top])
        self.faded_score = float(w @ self.s_faded[top])           # keeps its scale across the fade
        self.n_eff = 1.0 / float(np.sum(self.w ** 2))
        self.spread = float(np.sqrt(w @ ((p[:, 0] - x) ** 2 + (p[:, 1] - y) ** 2)))
        here = cues(maps, self.smp, np.array([self.pose], np.float32))
        if not here['ok_fill'][0]:
            here['lite'][0] = self.lite_top                       # the crosshair hides the fill there
        self.here = here
        self._visibility(here)

    def _visibility(self, here):
        """Update the visible share from the lightness contrast at the pose; latch 'faded'."""
        self.lite_hist = (self.lite_hist + [max(float(here['lite'][0]), self.lite_top)])[-LITE_FRAMES:]
        lite = float(np.median(self.lite_hist))
        now = float(np.clip((lite - LITE_NONE) / (LITE_FULL - LITE_NONE), 0.0, 1.0))
        if not self.faded:
            if float(here['rim'][0]) < LATCH_RIM and here['ok_rim'][0]:
                now = 0.0                                         # pale background without the outline
            self.white_share = (1 - LATCH_EMA) * self.white_share + LATCH_EMA * now
            self.no_contrast = self.no_contrast + 1 if lite < LITE_NONE else 0
            if self.no_contrast >= LATCH_FRAMES:
                self.faded, self.white_share = True, 0.0
        self.mode = 'white' if self.white_share > 0.5 else 'track'

    def _propose(self, xy, velocity, share):
        """A second opinion: the worst `share` of the particles restart there with an ordinary weight.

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

    def _resample(self):
        n = len(self.w)
        if 1.0 / float(np.sum(self.w ** 2)) >= RESAMPLE_BELOW * n:
            return
        edges = np.cumsum(self.w)
        edges[-1] = 1.0
        picks = np.searchsorted(edges, (self.rng.random() + np.arange(n)) / n)
        self.p = self.p[picks].copy()
        self.w = np.full(n, 1.0 / n)
