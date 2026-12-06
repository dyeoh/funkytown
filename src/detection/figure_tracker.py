"""Figure-tracking Lie Detector: follow the fading shape over a panning, wobbling relief.

Ported from the research repo (bubut lie_detector/solvers/figure.py, same
author), where it passes ~95% of simulated rounds. It works on the play-area
crop (BGR) one frame at a time:

1. Pan: phase correlation (per block, median) between the frame and the
   latest background snapshot gives the world offset.
2. Background memory: every ``snap_dt`` a snapshot is stored with the tracked
   target masked out; the per-pixel median of the snapshots (computed once per
   snapshot, then shifted to each frame's offset) is a target-free background.
3. Detection: where the frame differs from that background, normalised by the
   frame's own noise, box-filtered at the target's size; the peak nearest the
   prediction wins.
4. Tracking: constant-velocity filter; coasts on the prediction when the
   evidence is weak.

Changes from the research version: the start position comes from the
countdown lock-on (``find_lock``: the target is the only solid-white blob;
on real rounds it does not start at the centre), and the background median
is built once per snapshot (and with a sort, not np.nanmedian) instead of
every frame. Same 50 simulated rounds (2026-11-30): research 92% passed,
error p50 10.5 px, 36.7 ms/frame; this version 92%, 10.2 px, 5.3 ms/frame.
On real 758x508 crops: p50 3.9 ms, p95 19 ms (a background rebuild every
0.2 s); the solver reads the latest frame only, so a slow one skips a frame.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

# The game window (UIWindow8.img/figureTrackingLieDetector/game/backgrnd, 768x599) and
# its play area (game/cover: origin (-5,-25), 758x508), in window px.
PLAY_RECT = (5, 25, 763, 533)
# Countdown lock-on: the target is solid white on the grey relief; the countdown digits
# and START are white too, but inside a cyan glow. Real V (Maple 2026-11-30): 1183 px,
# thin (solidity ~0.27, so no solidity test).
LOCK_V_MIN, LOCK_S_MAX = 230, 35
LOCK_AREA = (400, 25000)             # px at 1:1 (Maple 12-01: an 11.6k px tag; 12-02: a 767 px thin 'Y')
# The countdown digits and START are drawn in this band (play-area px, x0, y0, x1, y1;
# both recorded rounds): never the target, however white.
COUNTDOWN_BAND = (250, 70, 510, 180)
LOCK_STILL_PX = 6                    # a candidate counts as the same blob within this
LOCK_STILL_S = 0.8                   # and must stay put this long (the digit changes meanwhile)
LOCK_STILL_FRAMES = 3
LOCK_FORGET_S = 0.4                  # a candidate unseen this long is dropped
GLOW_RING_PX = 6
GLOW_S_MAX = 60                      # mean saturation around a blob above this: a glowing digit
# The standby window ("will start in N sec", UIWindow8 .../stanby/backgrnd) carries the same
# title and a solid-white example shape: never lock on it. Its sprite scores 1.0 there and
# <= 0.81 on the game window.
STANDBY_SPRITE = 'assets/game/ui.figure.standby.png'
STANDBY_MIN = 0.95
STANDBY_PAD = 3
_STANDBY = cv2.imread(STANDBY_SPRITE, cv2.IMREAD_UNCHANGED)


@dataclass
class FigureTrackerConfig:
    work_scale: float = 0.5
    pan_blocks: tuple = (3, 4)
    pan_min_resp: float = 0.08
    snap_dt: float = 0.2
    snaps: int = 16
    min_snaps: int = 4
    target_radius: float = 55.0      # crop px; ~half the real shape size at 1:1
    search_radius: float = 140.0
    slack_px: int = 2
    z_clip: float = 6.0
    min_z: float = 1.2
    prior_sigma_frac: float = 0.6
    velocity_gain: float = 0.35
    position_gain: float = 0.6
    max_speed: float = 600.0
    green_lo: tuple = (35, 120, 100) # HSV range of the in-game crosshair
    green_hi: tuple = (85, 255, 255)


@dataclass
class _Snap:
    gray: np.ndarray
    valid: np.ndarray
    world: np.ndarray


def lock_candidates(play_bgr):
    """[(x, y, area)] of solid-white blobs that could be the target, largest first.

    Not a glowing countdown digit / START (cyan ring), not inside COUNTDOWN_BAND.
    """
    hsv = cv2.cvtColor(play_bgr, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] >= LOCK_V_MIN) & (hsv[..., 1] <= LOCK_S_MAX)).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(white, connectivity=8)
    ring_kernel = np.ones((GLOW_RING_PX * 2 + 1,) * 2, np.uint8)
    found = []
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if not LOCK_AREA[0] <= area <= LOCK_AREA[1]:
            continue
        x, y = float(centroids[i][0]), float(centroids[i][1])
        if _in_countdown_band(x, y):
            continue
        blob = (labels == i).astype(np.uint8)
        ring = cv2.dilate(blob, ring_kernel) & (white == 0)
        if ring.any() and float(hsv[..., 1][ring.astype(bool)].mean()) > GLOW_S_MAX:
            continue  # a countdown digit / START in its cyan glow
        found.append((x, y, area))
    return sorted(found, key=lambda c: -c[2])


def find_lock(play_bgr):
    """Centre (x, y) of the most likely target in one countdown frame, or None (see LockFinder)."""
    found = lock_candidates(play_bgr)
    return (found[0][0], found[0][1]) if found else None


def _in_countdown_band(x, y):
    x0, y0, x1, y1 = COUNTDOWN_BAND
    return x0 <= x <= x1 and y0 <= y <= y1


class LockFinder:
    """The target: a white blob that stays put through the countdown (the digit changes meanwhile).

    Feed countdown play-area crops in time order; ``update`` returns the
    lock (x, y) once one candidate has stayed within LOCK_STILL_PX for
    LOCK_STILL_S over LOCK_STILL_FRAMES frames (the largest such), else None.
    """

    def __init__(self):
        self._tracks = []   # dicts: x, y, area, first, last, frames

    def update(self, play_bgr, t):
        """The lock once a candidate has stayed still long enough, else None."""
        for x, y, area in lock_candidates(play_bgr):
            track = self._match(x, y, area)
            if track is None:
                self._tracks.append({'x': x, 'y': y, 'area': area, 'first': t, 'last': t, 'frames': 1})
            else:
                track.update(x=x, y=y, area=area, last=t, frames=track['frames'] + 1)
        self._tracks = [tr for tr in self._tracks if t - tr['last'] <= LOCK_FORGET_S]
        still = [tr for tr in self._tracks
                 if tr['frames'] >= LOCK_STILL_FRAMES and tr['last'] - tr['first'] >= LOCK_STILL_S]
        if not still:
            return None
        best = max(still, key=lambda tr: tr['area'])
        return best['x'], best['y']

    def _match(self, x, y, area):
        for track in self._tracks:
            near = abs(track['x'] - x) <= LOCK_STILL_PX and abs(track['y'] - y) <= LOCK_STILL_PX
            if near and 0.7 <= area / max(track['area'], 1) <= 1.4:
                return track
        return None


def is_standby(frame, rect):
    """True if the window at ``rect`` (x, y, w, h) is the standby window, not the game."""
    if _STANDBY is None or rect is None:
        return False
    x, y = rect[0], rect[1]
    h, w = _STANDBY.shape[:2]
    region = frame[max(0, y - STANDBY_PAD):y + h + STANDBY_PAD, max(0, x - STANDBY_PAD):x + w + STANDBY_PAD]
    if region.shape[0] < h or region.shape[1] < w:
        return False
    mask = cv2.merge([_STANDBY[..., 3]] * 3)
    score = cv2.matchTemplate(region, np.ascontiguousarray(_STANDBY[..., :3]), cv2.TM_CCORR_NORMED, mask=mask)
    score[~np.isfinite(score)] = 0
    return float(score.max()) >= STANDBY_MIN


def nan_median(stack):
    """np.nanmedian(stack, axis=0), ~6x faster: NaNs sorted to the end, the middle of the valid ones."""
    finite = np.isfinite(stack)
    ordered = np.where(finite, stack, np.inf)
    ordered.sort(axis=0)
    count = finite.sum(axis=0)
    low = np.take_along_axis(ordered, np.maximum((count - 1) // 2, 0)[None], 0)[0]
    high = np.take_along_axis(ordered, np.maximum(count // 2, 0)[None], 0)[0]
    median = (low + high) / 2
    median[count == 0] = np.nan
    return median


class FigureTracker:
    """Feed play-area crops in time order; get the target centre (crop px) back."""

    def __init__(self, cfg: FigureTrackerConfig | None = None):
        self.cfg = cfg or FigureTrackerConfig()
        self.prev = None
        self.world = np.zeros(2, np.float64)
        self.snaps: deque[_Snap] = deque(maxlen=self.cfg.snaps)
        self.last_snap_t = -1e9
        self.pos = None                       # work px
        self.vel = np.zeros(2, np.float64)    # work px/s
        self.last_t = None
        self.evidence = 0.0
        self.mode = "init"
        self._win = None
        self._bg = None                       # (median, known, world it is aligned to)
        self._grid = None

    def update(self, crop_bgr, t, lock=None):
        """Process one frame; returns the target centre in crop px.

        ``lock`` (crop px) sets the start position on the first call (the countdown lock-on);
        without it the research default, the centre, is used.
        """
        k = self.cfg.work_scale
        small = cv2.resize(crop_bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
        valid = self._valid_mask(small)
        if self.pos is None:
            h, w = gray.shape
            start = (lock[0] * k, lock[1] * k) if lock is not None else (w / 2.0, h / 2.0)
            self.pos = np.array(start, np.float64)

        self._track_pan(gray)
        dt = 0.0 if self.last_t is None else max(t - self.last_t, 1e-3)
        pred = self.pos + self.vel * dt
        meas = self._measure(gray, valid, pred)
        self._filter(pred, meas, dt)
        self._maybe_snapshot(gray, valid, t)
        self.prev, self.last_t = gray, t
        return float(self.pos[0] / k), float(self.pos[1] / k)

    @property
    def velocity(self):
        """Velocity in crop px/s."""
        k = self.cfg.work_scale
        return float(self.vel[0] / k), float(self.vel[1] / k)

    # --- steps --------------------------------------------------------------

    def _valid_mask(self, small):
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, np.array(self.cfg.green_lo), np.array(self.cfg.green_hi))
        green = cv2.dilate(green, np.ones((5, 5), np.uint8))
        return green == 0

    def _track_pan(self, gray):
        """World offset of this frame, measured against the latest snapshot."""
        ref = self.snaps[-1] if self.snaps else None
        if ref is None or ref.gray.shape != gray.shape:
            return
        shift = self._block_shift(ref.gray, gray)
        if shift is not None:
            self.world = ref.world + shift

    def _block_shift(self, a, b):
        """Median per-block phase-correlation shift of b relative to a."""
        h, w = a.shape
        gy, gx = self.cfg.pan_blocks
        bh, bw = h // gy, w // gx
        if self._win is None or self._win.shape != (bh, bw):
            self._win = cv2.createHanningWindow((bw, bh), cv2.CV_32F)
        shifts = []
        for j in range(gy):
            for i in range(gx):
                pa = a[j * bh:(j + 1) * bh, i * bw:(i + 1) * bw]
                pb = b[j * bh:(j + 1) * bh, i * bw:(i + 1) * bw]
                (dx, dy), resp = cv2.phaseCorrelate(pa, pb, self._win)
                if resp > self.cfg.pan_min_resp:
                    shifts.append((dx, dy))
        if len(shifts) < min(3, gy * gx):
            return None
        return np.median(np.array(shifts), axis=0)

    def _rebuild_background(self, shape):
        """Median of the snapshots aligned to the newest one (once per snapshot, not per frame)."""
        if len(self.snaps) < self.cfg.min_snaps:
            self._bg = None
            return
        h, w = shape
        anchor = self.snaps[-1].world
        stack = np.full((len(self.snaps), h, w), np.nan, np.float32)
        for i, s in enumerate(self.snaps):
            d = anchor - s.world
            m = np.array([[1, 0, d[0]], [0, 1, d[1]]], np.float32)
            g = cv2.warpAffine(s.gray, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=np.nan)
            v = cv2.warpAffine(s.valid.astype(np.uint8), m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
            g[v == 0] = np.nan
            stack[i] = g
        bg = nan_median(stack)
        known = ~np.isnan(bg)
        self._bg = (np.nan_to_num(bg).astype(np.float32), known.astype(np.uint8), anchor.copy())

    def _background(self, shape):
        """The snapshot median shifted to this frame's world offset."""
        if self._bg is None:
            return None
        bg, known, anchor = self._bg
        h, w = shape
        d = self.world - anchor
        m = np.array([[1, 0, d[0]], [0, 1, d[1]]], np.float32)
        bg_now = cv2.warpAffine(bg, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        known_now = cv2.warpAffine(known, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        return bg_now, known_now.astype(bool)

    def _measure(self, gray, valid, pred):
        bg = self._background(gray.shape)
        if bg is None:
            self.mode, self.evidence = "warmup", 0.0
            return None
        bg_img, known = bg
        ok = known & valid
        kernel = np.ones((self.cfg.slack_px * 2 + 1,) * 2, np.uint8)
        bg_hi = cv2.dilate(bg_img, kernel)
        bg_lo = cv2.erode(bg_img, kernel)
        diff = np.maximum(np.maximum(gray - bg_hi, bg_lo - gray), 0)
        noise = 1.4826 * float(np.median(diff[ok])) + 1.0 if ok.any() else 1.0
        z = np.clip(diff / noise, 0, self.cfg.z_clip)
        z[~ok] = 0
        k = self.cfg.work_scale
        box = max(3, int(self.cfg.target_radius * k * 1.4))
        score = cv2.boxFilter(z, -1, (box, box))

        h, w = gray.shape
        if self._grid is None or self._grid[0].shape != (h, w):
            self._grid = np.mgrid[0:h, 0:w].astype(np.float32)
        yy, xx = self._grid
        dist2 = (xx - pred[0]) ** 2 + (yy - pred[1]) ** 2
        r_search = self.cfg.search_radius * k
        sigma = r_search * self.cfg.prior_sigma_frac
        weighted = score * np.exp(-dist2 / (2 * sigma ** 2))
        weighted[dist2 > r_search ** 2] = 0
        iy, ix = np.unravel_index(int(np.argmax(weighted)), weighted.shape)
        self.evidence = float(score[iy, ix])
        if self.evidence < self.cfg.min_z:
            self.mode = "coast"
            return None
        self.mode = "residual"
        return self._refine(score, ix, iy, box)

    @staticmethod
    def _refine(score, ix, iy, box):
        r = max(2, box // 3)
        y1, y2 = max(0, iy - r), min(score.shape[0], iy + r + 1)
        x1, x2 = max(0, ix - r), min(score.shape[1], ix + r + 1)
        win = score[y1:y2, x1:x2]
        win = np.clip(win - win.min(), 0, None)
        total = float(win.sum())
        if total <= 0:
            return np.array([float(ix), float(iy)])
        ys, xs = np.mgrid[y1:y2, x1:x2]
        return np.array([(win * xs).sum() / total, (win * ys).sum() / total])

    def _filter(self, pred, meas, dt):
        if meas is None:
            self.pos = pred
            self.vel *= 0.9
            return
        new_pos = pred + self.cfg.position_gain * (meas - pred)
        if dt > 0:
            inst = (new_pos - self.pos) / dt
            self.vel += self.cfg.velocity_gain * (inst - self.vel)
            speed = np.hypot(*self.vel)
            cap = self.cfg.max_speed * self.cfg.work_scale
            if speed > cap:
                self.vel *= cap / speed
        self.pos = new_pos

    def _maybe_snapshot(self, gray, valid, t):
        if t - self.last_snap_t < self.cfg.snap_dt:
            return
        v = valid.copy()
        if self.pos is not None:
            r = int(self.cfg.target_radius * self.cfg.work_scale * 1.4)
            cv2.circle(v.view(np.uint8), (int(self.pos[0]), int(self.pos[1])), r, 0, -1)
        self.snaps.append(_Snap(gray.copy(), v, self.world.copy()))
        self.last_snap_t = t
        self._rebuild_background(gray.shape)
