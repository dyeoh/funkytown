"""Motion tracker for the figure Lie Detector: the one thing that does not move with the background.

The round: a textured background (relief plus embossed decoy copies of the
target) pans and warps almost rigidly; the target moves on its own path and
its white fill fades within 1-2 s, after which it looks like a decoy. So:

1. Half-size grey play area with our green crosshair painted out.
2. Dense DIS optical flow between consecutive *different* fields (the capture
   repeats fields).
3. Background motion: a quadratic flow field fitted with Huber reweighting
   away from the predicted target; what is left over is the target's own
   motion (the decoys move with the field). A second layer that many decoy
   insides share is removed as well.
4. Score: leftover motion averaged over a rim-weighted disc of the target's
   size; while the target is still white the whiteness leads.
5. Constant-velocity Kalman filter with a gate; coasts when the evidence is
   weak, and jumps to a confirmed far peak after being lost.

Ported from the research repo (bubut lie_detector/solvers/figure_flow.py, same
author) with identical arithmetic. Here it is only the second opinion of the
pose filter (tracker.py): its state ``x`` and its prepared field are used, so
the research version's own cursor point is not computed.

Units: half px of the play area, seconds.
"""

from __future__ import annotations

import cv2
import numpy as np

SCALE = 0.5
BORDER_PX = 14                       # DIS edge artefacts
FIT_BORDER_PX = 18                   # the background fit stays this far inside the field
CROSSHAIR_GROW = 6                   # around our crosshair (this and the last field)
CROSS_KEEP_R = 1.2                   # x radius: near the prediction the painted-out crosshair still scores
GREEN_MARGIN = 40
COUNTDOWN_BAND = (250, 70, 510, 180)  # play px (x0, y0, x1, y1): digits and START
COUNTDOWN_AFTER_S = 1.0              # START lingers this long after the target starts moving
DUP_DIFF = 0.5                       # mean grey difference below which a field is a repeat
STEP_FRAMES = 15                     # distinct fields the game's frame period is taken from (median gap)
STEP_SLACK = 1.25                    # a gap up to this x the period is one game frame
STEP_ROUND = 0.25                    # timing alone: n periods from (n - 1) + 0.5 + this on
STEP_DISP_MIN = 1.0                  # below this usual field displacement the timing decides
STEP_MAX = 3
FIT_STEP = 4
FIT_EXCLUDE = 1.3                    # x target size around the prediction left out of the background fit
HUBER_PX = 1.0
IRLS_ROUNDS = 3
RIM_INTERIOR = 0.4                   # score kernel: interior weight (a flat fill barely shows in the flow)
RIM_IN, RIM_OUT = 0.6, 1.15          # x radius: the rim shell, weight 1
SMOOTH_SIGMA = 1.5
WHITE_FROM = 232.0                   # grey level where 'white' starts if the lock field cannot tell
WHITE_BG_MARGIN = 8.0                # 'white' = above the background's brightest at the lock + this
WHITE_FROM_RANGE = (200.0, 240.0)
WHITE_TINT_MAX = 24                  # 'white' is colourless: the START glow is light blue
WHITE_BG_PCT = 99.9
WHITE_SPAN = 20.0
WHITE_GONE = 0.4                     # whiteness below this share of the lock's: the fill has faded
WHITE_SCORE_GAIN = 3.0
WHITE_MEAS_SHARE = 0.5               # the white blob is the measurement while this share of it remains
WHITE_MEAS_R = 0.25                  # its measurement noise (x MEAS_SIGMA^2): tight
TMPL_S = 1.2                         # after the white blob is gone, follow the target's look this long
TMPL_MIN = 0.55                      # normalised correlation below which the look is not used
TMPL_RATE = 0.3                      # its update per field
TMPL_PAD = 1.15                      # x size: its side
LAUNCH_OVERLAP = 0.6                 # the lock footprint keeps this share of its white: still waiting
LAUNCH_TIMEOUT_S = 4.0
LOCK_ZONE_GROW = 3                   # before the target moves, its white is looked for only here
BLEND_S = 0.8                        # whiteness -> motion over this long after the target starts moving
MOVE_PX = 4.0                        # from the lock: the target has started moving
MOVE_FALLBACK_S = 3.0
MOTION_MIN = 0.6                     # disc-mean leftover per field below which a far peak is not evidence
MOTION_MIN_RATE = 12.0               # ... per second for the tracked peak
TIE_RATIO = 0.85                     # second candidate within this share of the best: ambiguous
MEAS_SIGMA = 3.0
ACCEL_SIGMA = 250.0                  # process noise (half px / s^2)
P_INIT = (9.0, 9.0, 36.0, 36.0)      # initial / reset covariance (position, velocity)
GATE_CHI2 = 9.21
GATE_MAX = 1.5                       # x target size
COAST_DAMP = 0.96
R_WEAK = 4.0
DISOCC_MARGIN = 8.0                  # background sourced this close to the edge is new texture panning in
LAYER2_MIN_RES = 1.0                 # leftover motion that may belong to a second background layer ...
LAYER2_MIN_PX = 120                  # ... at least this many such pixels away from the target ...
LAYER2_AGREE = 0.6                   # ... this share within LAYER2_TOL of their median vector ...
LAYER2_TOL = 1.0
LAYER2_CELLS = 2                     # ... spread over at least this many of the 3x3 field cells
LAYER2_EXCLUDE = 1.5                 # x target size around the track: never used to find the layer
EDGE_COVER_MIN = 0.6                 # a candidate's disc must be this much inside the sourced area
VALID_COVER_MIN = 0.45               # ... and this much valid
REACQ_S = 0.4                        # weak this long: search the whole field
REACQ_RATIO = 2.0                    # a far peak must beat the field's median disc score by this
REACQ_BEAT = 1.5                     # ... and the best in-gate candidate by this
REACQ_CONFIRM = 2                    # fields in a row the far peak must hold
REACQ_DOMINATE = float('inf')        # while not lost a far peak never wins (a finite value jumped to swirls)
REACQ_DOMINATE_FRAMES = 5


class StepClock:
    """Time step of one new field.

    The game moves a fixed amount per rendered frame, and the gap between two
    distinct captured fields only says roughly how many frames passed
    (hard-mode captures, 2026-12-07: the field's displacement is the same for
    gaps of 31-110 ms around a 62 ms median and doubles above). So: the
    running median gap, times the number of game frames in this gap, read
    from how far the field moved against its own running median when the gap
    is longer than usual. The first STEP_FRAMES gaps pass unchanged.
    """

    def __init__(self):
        self.gaps, self.disps = [], []

    def dt(self, gap, disp=None):
        """gap: seconds since the last distinct field; disp: how far the field moved since then, or None."""
        if len(self.gaps) < STEP_FRAMES:
            self.gaps.append(gap)
            if disp is not None:
                self.disps.append(disp)
            return gap
        median = float(np.median(self.gaps))
        steps = self._steps(gap, median, disp)
        self.gaps = (self.gaps + [gap / steps])[-STEP_FRAMES:]
        if disp is not None:
            self.disps = (self.disps + [disp / steps])[-STEP_FRAMES:]
        return median * steps

    def _steps(self, gap, median, disp):
        if gap <= STEP_SLACK * median:
            return 1
        usual = float(np.median(self.disps)) if len(self.disps) >= STEP_FRAMES // 2 else 0.0
        if disp is not None and usual >= STEP_DISP_MIN:
            steps = int(round(disp / usual))
        else:
            steps = int(round(gap / median - STEP_ROUND))
        return min(STEP_MAX, max(1, steps))


def field_shift(flow):
    """How far the field moved between two fields: the median flow, which the background dominates."""
    return float(np.hypot(np.median(flow[::6, ::6, 0]), np.median(flow[::6, ::6, 1])))


def prepare(play_bgr):
    """Half-size grey with our crosshair painted out, the crosshair mask and the colourless pixels (bool)."""
    half = cv2.resize(play_bgr, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(half, cv2.COLOR_BGR2GRAY)
    # uint8 all the way (the int16 copies took 1 ms of every frame): a saturated negative
    # difference is 0, never above the margin, and absdiff is |a - b| exactly
    b, g, r = cv2.split(half)
    cross = (cv2.subtract(g, r) > GREEN_MARGIN) & (cv2.subtract(g, b) > GREEN_MARGIN)
    if cross.any():
        grown = cv2.dilate(cross.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2)
        gray = cv2.inpaint(gray, grown, 3, cv2.INPAINT_TELEA)
    tint = cv2.max(cv2.max(cv2.absdiff(b, r), cv2.absdiff(g, r)), cv2.absdiff(b, g))
    return gray, cross, tint <= WHITE_TINT_MAX


def remove_layer2(res, valid, exclude_xy, exclude_r):
    """Leftover flow with a second background layer zeroed.

    Decoys can be windows onto a second layer: their insides move together,
    with one shared vector relative to the main background. That vector is
    looked for among strong leftover motion away from the target (shared and
    spread out, so the target itself cannot pass for it).
    """
    h, w = res.shape[:2]
    mag = np.hypot(res[..., 0], res[..., 1])
    ys, xs = np.nonzero(valid & (mag > LAYER2_MIN_RES))
    if len(ys) < LAYER2_MIN_PX:
        return res
    away = np.hypot(xs - exclude_xy[0], ys - exclude_xy[1]) > exclude_r
    ys, xs = ys[away], xs[away]
    if len(ys) < LAYER2_MIN_PX:
        return res
    vectors = res[ys, xs]
    median = np.median(vectors, axis=0)
    close = np.hypot(*(vectors - median).T) < LAYER2_TOL
    if close.mean() < LAYER2_AGREE:
        return res
    cells = np.unique((ys[close] * 3 // h) * 3 + xs[close] * 3 // w).size     # of the 3x3 cells of the field
    if cells < LAYER2_CELLS:
        return res
    off = np.hypot(res[..., 0] - median[0], res[..., 1] - median[1])
    out = res.copy()
    out[off < np.minimum(mag, LAYER2_TOL)] = 0.0
    return out


class MotionTracker:
    """Track the target from the lock-on (play px point, white mask in play px)."""

    def __init__(self, lock_xy, lock_mask, t0):
        self.size = _size_from_mask(lock_mask)                 # diameter
        self.lock_mask = cv2.resize(lock_mask.astype(np.uint8), None, fx=SCALE, fy=SCALE,
                                    interpolation=cv2.INTER_NEAREST) > 0
        self.radius = max(3, int(round(self.size / 2)))
        self.kernel = _rim_kernel(self.radius)
        self.lock_zone = cv2.dilate(self.lock_mask.astype(np.uint8), np.ones((3, 3), np.uint8),
                                    iterations=LOCK_ZONE_GROW) > 0
        self.lock_xy = (lock_xy[0] * SCALE, lock_xy[1] * SCALE)
        self.x = np.array([self.lock_xy[0], self.lock_xy[1], 0.0, 0.0])
        self.P = np.diag(P_INIT)
        self.t, self.t_lock = t0, t0
        self.clock, self.released = StepClock(), False
        self.pair_dt = None     # s from the field motion is measured against, if not the last one solved
        self.dt_used, self.n_new = 0.05, 0                     # for the tracker judging this one's speed
        self.prev, self.prev_mask = None, None                 # last different field and its crosshair mask
        self.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        self.moved_at = None
        self.mode, self.evidence = 'init', 0.0
        self.neutral = None                                    # colourless pixels of the current field
        self.lock_white0 = None                                # white pixels on the lock footprint at first
        self.white0 = None                                     # whiteness around the target at the lock
        self.white_n0 = None                                   # white pixel count of the target at the lock
        self.white_from = None                                 # this round's 'white' grey level
        self.white_last = None                                 # last time the white blob was measured
        self.tmpl = None                                       # the target's look (grey, float32)
        self.lost_since = None
        self.reacq = None                                      # (x, y, count): a far peak being confirmed
        self.shared = None                                     # this field, prepared, for the pose filter
        self._grid = self._fit = None

    def update(self, play_bgr, t, prepared=None):
        """Process one frame. prepared: prepare(play_bgr), if the caller has it already."""
        gray, cross, self.neutral = prepared or prepare(play_bgr)
        self.shared = {'gray': gray, 'cross': cross, 'flow': None, 'prev': None}
        dt = max(1e-3, t - self.t)
        if self.prev is not None and float(cv2.absdiff(gray, self.prev).mean()) < DUP_DIFF:
            return                                             # a repeated field: nothing new
        self.t = t
        flow = None
        if self.released and self.prev is not None:           # the countdown's gaps say nothing
            flow = self.dis.calc(gray, self.prev, None)
            if self.pair_dt is None:
                dt = self.clock.dt(dt, field_shift(flow))
        self.dt_used, self.n_new = dt, self.n_new + 1
        self._predict(dt)
        self._clamp(gray.shape)
        if self.white_from is None:
            self.white_from = self._white_level(gray)
        if self._holding(gray, t):
            self.prev, self.prev_mask = gray, cross            # flow starts from the last held field
            return
        self.released = True
        if self.prev is None:
            self.prev, self.prev_mask = gray, cross
            return
        self._track(gray, cross, flow, t, dt)

    def restart(self, xy, velocity, t):
        """Start again from another tracker's state."""
        self.x = np.array([xy[0], xy[1], velocity[0], velocity[1]], float)
        self.P = np.diag((16.0, 16.0, 144.0, 144.0))
        self.moved_at = t - 1.0
        self.lost_since, self.reacq, self.tmpl = None, None, None

    # --- steps ------------------------------------------------------------------

    def _track(self, gray, cross, flow, t, dt):
        base, grown = self._valid(gray.shape, cross, t)
        valid = base & ~grown
        # current -> previous: the flow (and its leftover) sits at the CURRENT field's pixels
        if flow is None:
            flow = self.dis.calc(gray, self.prev, None)
        self.shared['flow'], self.shared['prev'] = flow, self.prev
        background = self._background(flow, valid)
        sourced = self._sourced(background)
        res = remove_layer2(flow - background, valid & sourced, (self.x[0], self.x[1]),
                            LAYER2_EXCLUDE * self.size)
        self.prev, self.prev_mask = gray, cross
        h, w = gray.shape
        yy, xx = np.ogrid[0:h, 0:w]
        near = (xx - self.x[0]) ** 2 + (yy - self.x[1]) ** 2 <= (CROSS_KEEP_R * self.radius) ** 2
        self._measure(gray, res, base & sourced & (~grown | near), t, self.pair_dt or dt, sourced)

    def _holding(self, gray, t):
        """Countdown: hold on the lock footprint until it loses its white or LAUNCH_TIMEOUT_S passes."""
        if self.moved_at is not None or self.lock_mask.shape != gray.shape:
            return False
        on = int(((gray >= self.white_from) & self.neutral & self.lock_mask).sum())
        if self.lock_white0 is None:
            self.lock_white0 = max(on, 1)
        if on >= LAUNCH_OVERLAP * self.lock_white0 and t - self.t_lock < LAUNCH_TIMEOUT_S:
            self.x = np.array([self.lock_xy[0], self.lock_xy[1], 0.0, 0.0])
            self.mode = 'hold'
            return True
        self.moved_at = t
        self.P = np.diag(P_INIT)
        return False

    def _valid(self, shape, cross, t):
        h, w = shape
        valid = np.zeros(shape, np.uint8)
        valid[BORDER_PX:h - BORDER_PX, BORDER_PX:w - BORDER_PX] = 1
        if self.moved_at is None or t - self.moved_at < COUNTDOWN_AFTER_S:
            x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
            valid[y0:y1, x0:x1] = 0
        both = (cross | self.prev_mask).astype(np.uint8)
        grown = np.zeros(shape, bool)
        if both.any():
            grown = cv2.dilate(both, np.ones((3, 3), np.uint8), iterations=CROSSHAIR_GROW) > 0
        return valid.astype(bool), grown

    def _sourced(self, background):
        """Pixels whose background came from inside the previous field (not new texture at an edge)."""
        h, w = background.shape[:2]
        _, xx, yy = self._grid
        sx, sy = xx + background[..., 0], yy + background[..., 1]
        margin = DISOCC_MARGIN + BORDER_PX
        return (sx >= margin) & (sx <= w - 1 - margin) & (sy >= margin) & (sy <= h - 1 - margin)

    def _background(self, flow, valid):
        """Quadratic flow field of the background (Huber IRLS), evaluated everywhere."""
        h, w = valid.shape
        if self._grid is None:
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            xn, yn = xx / w, yy / h
            basis = np.stack([np.ones_like(xn), xn, yn, xn * xn, xn * yn, yn * yn], -1)
            self._grid = (basis, xx, yy)
            inside = np.zeros((h, w), bool)
            inside[FIT_BORDER_PX:-FIT_BORDER_PX, FIT_BORDER_PX:-FIT_BORDER_PX] = True
            self._fit = tuple(a[::FIT_STEP, ::FIT_STEP].copy() for a in (inside, basis, xx, yy))
        basis = self._grid[0]
        fit_inside, fit_basis, fit_x, fit_y = self._fit
        keep = valid[::FIT_STEP, ::FIT_STEP] & fit_inside
        keep &= np.hypot(fit_x - self.x[0], fit_y - self.x[1]) > FIT_EXCLUDE * self.size
        samples, values = fit_basis[keep], flow[::FIT_STEP, ::FIT_STEP][keep]
        if len(samples) < 20:
            return np.zeros_like(flow)
        weights = np.ones(len(samples), np.float32)
        coef = None
        for _ in range(IRLS_ROUNDS):
            coef = np.linalg.lstsq(samples * weights[:, None], values * weights[:, None], rcond=None)[0]
            error = np.hypot(*(values - samples @ coef).T)
            weights = np.sqrt(1.0 / np.maximum(1.0, error / HUBER_PX)).astype(np.float32)
        return (basis.reshape(-1, 6) @ coef).reshape(h, w, 2).astype(np.float32)

    def _blend(self, gray, t):
        """0 while the white fill leads, 1 once only the motion counts."""
        px, py = self.x[0], self.x[1]
        off = np.hypot(px - self.lock_xy[0], py - self.lock_xy[1])
        if self.moved_at is None and (off > MOVE_PX or t - self.t_lock > MOVE_FALLBACK_S):
            self.moved_at = t
        alpha = 0.0
        if self.moved_at is not None:
            alpha = float(np.clip((t - self.moved_at) / BLEND_S, 0, 1))
        white_here = self._white_at(gray, px, py, self.radius)
        if self.white0 is None:
            self.white0 = white_here
        if self.white0 > 0 and white_here < WHITE_GONE * self.white0:
            alpha = 1.0                                        # no longer white (it may fade dark)
            if self.moved_at is None:
                self.moved_at = t
        return alpha

    def _scores(self, gray, res, valid, alpha):
        """(score map, motion map, whiteness map or None, disc cover of the valid pixels)."""
        motion = cv2.GaussianBlur(np.hypot(res[..., 0], res[..., 1]).astype(np.float32), (0, 0), SMOOTH_SIGMA)
        usable = valid.astype(np.float32)
        norm = cv2.filter2D(usable, -1, self.kernel, borderType=cv2.BORDER_CONSTANT) + 1e-3
        motion_disc = cv2.filter2D(motion * usable, -1, self.kernel, borderType=cv2.BORDER_CONSTANT) / norm
        if alpha >= 1.0:
            return motion_disc, motion_disc, None, norm
        white = np.clip((gray.astype(np.float32) - self.white_from) / WHITE_SPAN, 0, 1)
        white_disc = cv2.filter2D(white * usable, -1, self.kernel, borderType=cv2.BORDER_CONSTANT) / norm
        score = (1 - alpha) * white_disc * WHITE_SCORE_GAIN + alpha * motion_disc
        return score, motion_disc, white_disc, norm

    def _measure(self, gray, res, valid, t, dt, sourced):
        r = self.radius
        px, py = self.x[0], self.x[1]
        alpha = self._blend(gray, t)
        score, motion_disc, white_disc, norm = self._scores(gray, res, valid, alpha)

        innovation = self.P[:2, :2] + np.eye(2) * MEAS_SIGMA ** 2
        gate_r = min(np.sqrt(GATE_CHI2 * float(np.max(np.linalg.eigvalsh(innovation)))), GATE_MAX * self.size)
        gate_r = max(gate_r, r)
        h, w = score.shape
        yy, xx = np.ogrid[0:h, 0:w]
        inside = (xx - px) ** 2 + (yy - py) ** 2 <= gate_r ** 2
        weight = self.kernel.sum()
        eligible = norm >= VALID_COVER_MIN * weight
        cover = cv2.filter2D(sourced.astype(np.float32), -1, self.kernel, borderType=cv2.BORDER_CONSTANT)
        eligible &= cover / weight >= EDGE_COVER_MIN
        inside &= eligible
        if not inside.any():
            self._coast(t)
            self._reacquire(motion_disc, eligible, valid, -1.0, t, alpha)
            return
        cand = np.where(inside, score, -1.0)
        iy, ix = np.unravel_index(int(np.argmax(cand)), cand.shape)
        best = float(cand[iy, ix])
        far = (xx - ix) ** 2 + (yy - iy) ** 2 > (1.5 * r) ** 2
        second = float(np.where(inside & far, score, -1.0).max())
        motion_here = float(motion_disc[iy, ix])
        weak = alpha > 0.5 and motion_here < MOTION_MIN_RATE * dt
        tie = second > TIE_RATIO * best
        self.evidence = motion_here if alpha > 0.5 else float(white_disc[iy, ix])
        if weak and tie:
            self._coast(t)
            self._reacquire(motion_disc, eligible, valid, best, t, alpha)
            return
        unsure = weak or tie
        point, noise = _subpixel(cand, ix, iy), 1.0
        self.mode = 'white' if alpha < 0.5 else 'motion'
        if unsure:
            noise, self.mode = R_WEAK, 'weak'
        blob = self._white_blob(gray, valid, inside)
        if blob is not None:
            point, noise, self.mode = blob, WHITE_MEAS_R, 'white'
            self.white_last = t
        if self.mode != 'white' and self.white_last is not None and t - self.white_last < TMPL_S:
            match = self._template(gray, gate_r)
            if match is not None:
                point, noise, self.mode = match, WHITE_MEAS_R, 'tmpl'
        self._correct(np.array(point), noise)
        self._update_template(gray)
        self._clamp(gray.shape)
        if not unsure:
            self.lost_since = None
        elif self.lost_since is None:
            self.lost_since = t
        self._reacquire(motion_disc, eligible, valid, best, t, alpha)

    def _patch(self, gray, cx, cy):
        half = int(round(TMPL_PAD * self.size / 2))
        x0, y0 = int(round(cx)) - half, int(round(cy)) - half
        h, w = gray.shape
        if x0 < 0 or y0 < 0 or x0 + 2 * half + 1 > w or y0 + 2 * half + 1 > h:
            return None
        return gray[y0:y0 + 2 * half + 1, x0:x0 + 2 * half + 1].astype(np.float32)

    def _template(self, gray, gate_r):
        """Best normalised-correlation match of the target's look inside the gate (centre), or None."""
        if self.tmpl is None:
            return None
        half = self.tmpl.shape[0] // 2
        h, w = gray.shape
        reach = int(np.ceil(gate_r)) + half
        x0, y0 = max(0, int(self.x[0]) - reach), max(0, int(self.x[1]) - reach)
        x1, y1 = min(w, int(self.x[0]) + reach + 1), min(h, int(self.x[1]) + reach + 1)
        if x1 - x0 <= self.tmpl.shape[1] or y1 - y0 <= self.tmpl.shape[0]:
            return None
        ncc = cv2.matchTemplate(gray[y0:y1, x0:x1].astype(np.float32), self.tmpl, cv2.TM_CCOEFF_NORMED)
        _, best, _, (bx, by) = cv2.minMaxLoc(ncc)
        if best < TMPL_MIN:
            return None
        return float(x0 + bx + half), float(y0 + by + half)

    def _update_template(self, gray):
        patch = self._patch(gray, self.x[0], self.x[1])
        if patch is None:
            return
        if self.tmpl is None or self.tmpl.shape != patch.shape:
            self.tmpl = patch
        elif self.white_last is None or self.t - self.white_last < TMPL_S:
            self.tmpl = (1 - TMPL_RATE) * self.tmpl + TMPL_RATE * patch

    def _white_blob(self, gray, valid, inside):
        """Centroid of the still-white target inside the gate, while most of its white remains."""
        white = (gray >= self.white_from) & inside & valid & self.neutral
        if self.moved_at is None:
            white &= self.lock_zone                            # still waiting: only the target itself
        count = int(white.sum())
        if self.white_n0 is None:
            self.white_n0 = count
            return None
        if count < max(4, WHITE_MEAS_SHARE * self.white_n0):
            return None
        ys, xs = np.nonzero(white)
        return float(xs.mean()), float(ys.mean())

    def _coast(self, t):
        self.mode = 'coast'
        self.x[2:4] *= COAST_DAMP
        if self.lost_since is None:
            self.lost_since = t

    def _reacquire(self, motion_disc, eligible, valid, best_in_gate, t, alpha):
        """Lost for REACQ_S: jump to the field's dominant independent motion once it holds."""
        if alpha < 0.5:
            return
        lost = self.lost_since is not None and t - self.lost_since >= REACQ_S
        beat = REACQ_BEAT if lost else REACQ_DOMINATE
        frames = REACQ_CONFIRM if lost else REACQ_DOMINATE_FRAMES
        cand = np.where(eligible, motion_disc, -1.0)
        iy, ix = np.unravel_index(int(np.argmax(cand)), cand.shape)
        peak = float(cand[iy, ix])
        base = float(np.median(motion_disc[valid])) if valid.any() else 0.0
        far = np.hypot(ix - self.x[0], iy - self.x[1]) > self.radius
        if not far or peak < MOTION_MIN or peak < REACQ_RATIO * base or peak < beat * best_in_gate:
            self.reacq = None
            return
        count = 1
        if self.reacq is not None and np.hypot(ix - self.reacq[0], iy - self.reacq[1]) <= self.radius:
            count = self.reacq[2] + 1
        self.reacq = (ix, iy, count)
        if count < frames:
            return
        self.x = np.array([float(ix), float(iy), 0.0, 0.0])
        self.P = np.diag(P_INIT)
        self.mode, self.lost_since, self.reacq = 'reacq', None, None

    def _clamp(self, shape):
        h, w = shape
        r = 0.5 * self.radius
        self.x[0] = float(np.clip(self.x[0], BORDER_PX + r, w - 1 - BORDER_PX - r))
        self.x[1] = float(np.clip(self.x[1], BORDER_PX + r, h - 1 - BORDER_PX - r))

    def _white_level(self, gray):
        """The round's 'white': just above the brightest background (bar the target and the countdown)."""
        h, w = gray.shape
        background = np.ones((h, w), np.uint8)
        x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
        background[y0:y1, x0:x1] = 0
        if self.lock_mask.shape == (h, w):
            grown = cv2.dilate(self.lock_mask.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=6)
            background[grown > 0] = 0
        else:
            cv2.circle(background, (int(self.lock_xy[0]), int(self.lock_xy[1])), int(self.size), 0, -1)
        if background.sum() < 500:
            return WHITE_FROM
        level = float(np.percentile(gray[background > 0], WHITE_BG_PCT)) + WHITE_BG_MARGIN
        return float(np.clip(level, *WHITE_FROM_RANGE))

    def _white_at(self, gray, x, y, r):
        h, w = gray.shape
        x0, x1 = int(max(0, x - r)), int(min(w, x + r + 1))
        y0, y1 = int(max(0, y - r)), int(min(h, y + r + 1))
        if x0 >= x1 or y0 >= y1:
            return 0.0
        return float((gray[y0:y1, x0:x1] >= self.white_from).mean())

    # --- Kalman (constant velocity) ---------------------------------------------

    def _predict(self, dt):
        transition = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], np.float64)
        gain = np.array([[dt * dt / 2, 0], [0, dt * dt / 2], [dt, 0], [0, dt]])
        self.x = transition @ self.x
        self.P = transition @ self.P @ transition.T + gain @ gain.T * ACCEL_SIGMA ** 2

    def _correct(self, z, noise):
        observe = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], np.float64)
        innovation = observe @ self.P @ observe.T + np.eye(2) * MEAS_SIGMA ** 2 * noise
        gain = self.P @ observe.T @ np.linalg.inv(innovation)
        self.x = self.x + gain @ (z - observe @ self.x)
        self.P = (np.eye(4) - gain @ observe) @ self.P


def _rim_kernel(r):
    """Disc weighting the target's rim over its flat interior (where the flow barely registers)."""
    reach = int(np.ceil(RIM_OUT * r))
    yy, xx = np.mgrid[-reach:reach + 1, -reach:reach + 1].astype(np.float32)
    d = np.hypot(xx, yy)
    inner = np.where(d <= RIM_IN * r, RIM_INTERIOR, 0.0)
    shell = np.where((d > RIM_IN * r) & (d <= RIM_OUT * r), 1.0, 0.0)
    return (inner + shell).astype(np.float32)


def _size_from_mask(mask):
    """Target diameter from its white lock-on mask (play px)."""
    ys, xs = np.nonzero(mask)
    extent = max(xs.max() - xs.min(), ys.max() - ys.min())
    return float(np.clip(extent * SCALE, 20, 90))


def _subpixel(score, ix, iy):
    """Parabolic refinement of a peak."""
    h, w = score.shape
    dx = dy = 0.0
    if 0 < ix < w - 1:
        a, b, c = score[iy, ix - 1], score[iy, ix], score[iy, ix + 1]
        den = a - 2 * b + c
        if den < 0:
            dx = 0.5 * (a - c) / den
    if 0 < iy < h - 1:
        a, b, c = score[iy - 1, ix], score[iy, ix], score[iy + 1, ix]
        den = a - 2 * b + c
        if den < 0:
            dy = 0.5 * (a - c) / den
    return ix + dx, iy + dy
