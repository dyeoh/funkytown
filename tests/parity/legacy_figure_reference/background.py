"""Per-field background motion for the pose filter: what moved on its own, and how the background moved.

DIS optical flow between consecutive different fields, minus a smooth 6x4
node grid fitted to it (it bends with the easy mode's swirl and the hard
mode's wave), minus a second layer shared by decoy insides. The countdown
digits and START (a blue glow) are left out.

Ported from the research repo (bubut lie_detector/figure_seg/features.py, same
author) with identical arithmetic; the channels only its network read are gone.

Units: half px of the play area.
"""

from __future__ import annotations

import cv2
import numpy as np

from .motion import COUNTDOWN_BAND, SCALE, prepare, remove_layer2  # reference: was `from src.detection.figure.motion`

HALF_W, HALF_H = 379, 254
RES_CLIP = 12.0                             # half px per field
BORDER_PX = 14
FIT_BORDER_PX = 18
FIT_STEP = 4
FIT_EXCLUDE = 1.3                           # x target size around the target left out of the fit
HUBER_PX = 1.0
IRLS_ROUNDS = 3
DISOCC_MARGIN = 8.0
CROSSHAIR_GROW = 6
DUP_DIFF = 0.5
WHITE_MIN_SPAN = 20.0
TEXT_ZONE = (170, 0, 590, 260)              # play px: where the countdown digits and START draw
TEXT_GLOW_TINT = 24                         # their glow is blue: tinted and bright ...
TEXT_GLOW_V = 170
TEXT_GROW = 5                               # ... grown this much to cover the white letter cores
GRID_NX, GRID_NY = 6, 4
GRID_LAMBDA = 2.0                           # smoothness between neighbouring nodes (x the mean data weight)
LAYER2_EXCLUDE = 1.5                        # x target size around the target: never used to find the layer

_YY, _XX = np.mgrid[0:HALF_H, 0:HALF_W].astype(np.float32)


def _grid_basis():
    """Bilinear weights of each pixel on a GRID_NX x GRID_NY node grid -> (H, W, NX * NY)."""
    nodes_x = np.linspace(0, HALF_W - 1, GRID_NX)
    nodes_y = np.linspace(0, HALF_H - 1, GRID_NY)
    wx = np.clip(1 - np.abs(_XX[..., None] - nodes_x) / (nodes_x[1] - nodes_x[0]), 0, 1)
    wy = np.clip(1 - np.abs(_YY[..., None] - nodes_y) / (nodes_y[1] - nodes_y[0]), 0, 1)
    return (wy[..., :, None] * wx[..., None, :]).reshape(HALF_H, HALF_W, GRID_NY * GRID_NX).astype(np.float32)


def _grid_smoothness():
    """Differences between neighbouring nodes, one per row."""
    pairs = []
    for j in range(GRID_NY):
        for i in range(GRID_NX):
            k = j * GRID_NX + i
            if i + 1 < GRID_NX:
                pairs.append((k, k + 1))
            if j + 1 < GRID_NY:
                pairs.append((k, k + GRID_NX))
    rows = np.zeros((len(pairs), GRID_NX * GRID_NY), np.float32)
    for row, (a, b) in enumerate(pairs):
        rows[row, a], rows[row, b] = -1.0, 1.0
    return rows


GRID_BASIS = _grid_basis()
GRID_D = _grid_smoothness()
GRID_NODES = GRID_BASIS.shape[-1]


def bg_field(coef):
    """Node values (K, 2) -> (HALF_H, HALF_W, 2) background flow (current -> previous)."""
    return (GRID_BASIS.reshape(-1, GRID_NODES) @ coef).reshape(HALF_H, HALF_W, 2).astype(np.float32)


# The same for every field: every FIT_STEP-th pixel, and the two regularisers of the fit
_FIT_INSIDE = np.zeros((HALF_H, HALF_W), bool)
_FIT_INSIDE[FIT_BORDER_PX:-FIT_BORDER_PX, FIT_BORDER_PX:-FIT_BORDER_PX] = True
_FIT_INSIDE, _FIT_BASIS, _FIT_X, _FIT_Y = (a[::FIT_STEP, ::FIT_STEP].copy() for a in (_FIT_INSIDE, GRID_BASIS, _XX, _YY))
_GRID_SMOOTH = GRID_D.T @ GRID_D
_GRID_RIDGE = 1e-6 * np.eye(GRID_NODES)


def fit_background(flow, valid, exclude_xy, exclude_r):
    """Huber-IRLS fit of the node grid to the background flow; returns (K, 2) node values.

    Solves (A' W A + lam D' D) theta = A' W f per axis: it bends locally, but
    the nodes are coupled, so a target-sized patch of other motion cannot pull
    the field (and the target's surroundings are left out).
    """
    keep = valid[::FIT_STEP, ::FIT_STEP] & _FIT_INSIDE
    if exclude_r > 0:
        keep &= np.hypot(_FIT_X - exclude_xy[0], _FIT_Y - exclude_xy[1]) > exclude_r
    samples, values = _FIT_BASIS[keep], flow[::FIT_STEP, ::FIT_STEP][keep]
    if len(samples) < 40:
        return np.zeros((GRID_NODES, 2), np.float32)
    weights = np.ones(len(samples), np.float32)
    theta = np.zeros((GRID_NODES, 2), np.float32)
    for _ in range(IRLS_ROUNDS):
        weighted = (samples * weights[:, None]).T
        normal = weighted @ samples
        lam = GRID_LAMBDA * float(np.trace(normal)) / GRID_NODES
        theta = np.linalg.solve(normal + lam * _GRID_SMOOTH + _GRID_RIDGE, weighted @ values)
        error = np.hypot(*(values - samples @ theta).T)
        weights = np.sqrt(1.0 / np.maximum(1.0, error / HUBER_PX)).astype(np.float32)
    return theta.astype(np.float32)


def sourced(background):
    """Pixels whose background came from inside the previous field (not new texture at an edge)."""
    sx, sy = _XX + background[..., 0], _YY + background[..., 1]
    margin = DISOCC_MARGIN + BORDER_PX
    return (sx >= margin) & (sx <= HALF_W - 1 - margin) & (sy >= margin) & (sy <= HALF_H - 1 - margin)


class FieldMotion:
    """One round's fields, from the lock-on (play px point and white mask)."""

    def __init__(self, lock_xy, lock_mask):
        self.lock_xy = (lock_xy[0] * SCALE, lock_xy[1] * SCALE)
        self.lock_mask = cv2.resize(lock_mask.astype(np.uint8), (HALF_W, HALF_H),
                                    interpolation=cv2.INTER_NEAREST) > 0
        ys, xs = np.nonzero(self.lock_mask)
        self.size = float(np.clip(float(max(np.ptp(xs), np.ptp(ys))) or 50.0, 20, 90))
        self.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        self.prev = self.prev_cross = None
        self.white_lo = self.white_span = None
        self.prev_text = None                               # last field's countdown-text mask
        self.band = None                                    # this and the last field's, or None

    def step(self, play_bgr, target_xy, shared=None):
        """One frame -> (grey, leftover motion magnitude, background flow), or None for a repeated field.

        target_xy: where the target is believed to be, left out of the background fit.
        shared: MotionTracker.shared of the same frame, so the field is prepared and the flow
        computed once for both.
        """
        if shared is not None:
            gray, cross = shared['gray'], shared['cross']
        else:
            gray, cross, _ = prepare(play_bgr)
        if self.prev is not None and float(cv2.absdiff(gray, self.prev).mean()) < DUP_DIFF:
            return None
        if self.white_lo is None:
            self._white_ref(gray)
        valid = np.zeros(gray.shape, bool)
        valid[BORDER_PX:-BORDER_PX, BORDER_PX:-BORDER_PX] = True
        self.band = self._text(play_bgr)
        if self.band is not None:
            valid[self.band] = False                        # countdown digits / START: not motion
        flow = np.zeros(gray.shape + (2,), np.float32)
        coef = np.zeros((GRID_NODES, 2), np.float32)
        if self.prev is not None:
            both = (cross | self.prev_cross).astype(np.uint8)
            if both.any():
                valid &= ~(cv2.dilate(both, np.ones((3, 3), np.uint8), iterations=CROSSHAIR_GROW) > 0)
            flow = self._flow(gray, shared)
            coef = fit_background(flow, valid, target_xy, FIT_EXCLUDE * self.size)
        background = bg_field(coef)
        valid &= sourced(background)
        res = flow - background
        if self.prev_cross is not None:
            res = remove_layer2(res, valid, target_xy, LAYER2_EXCLUDE * self.size)
        res = np.clip(res, -RES_CLIP, RES_CLIP) * valid[..., None]
        scaled = (res / RES_CLIP).astype(np.float32)
        self.prev, self.prev_cross = gray, cross
        return gray, np.hypot(scaled[..., 0], scaled[..., 1]) * RES_CLIP, background

    def _flow(self, gray, shared):
        if shared is not None and shared['flow'] is not None and shared['prev'] is self.prev:
            return shared['flow']                           # the same pair of fields: the same flow
        return self.dis.calc(gray, self.prev, None)

    def _white_ref(self, gray):
        """Background 90th percentile (bar the target and the countdown) and the lock's white."""
        background = np.ones(gray.shape, bool)
        x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
        background[y0:y1, x0:x1] = False
        grown = cv2.dilate(self.lock_mask.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=6)
        background &= ~(grown > 0)
        low = float(np.percentile(gray[background], 90)) if background.any() else 128.0
        high = float(np.median(gray[self.lock_mask])) if self.lock_mask.any() else 250.0
        self.white_lo, self.white_span = low, max(WHITE_MIN_SPAN, high - low)

    def _text(self, play_bgr):
        """The countdown digits / START (bool, this and the last field's), or None if there are none."""
        x0, y0, x1, y1 = TEXT_ZONE
        roi = play_bgr[y0:y1, x0:x1]
        b, g, r = cv2.split(roi)             # uint8: absdiff is |a - b| exactly (see motion.prepare)
        tint = cv2.max(cv2.max(cv2.absdiff(b, r), cv2.absdiff(g, r)), cv2.absdiff(b, g))
        glow = (tint > TEXT_GLOW_TINT) & (cv2.max(cv2.max(b, g), r) > TEXT_GLOW_V)
        glow &= (b >= g) & (b > r)          # blue-dominant; our crosshair is green and sits ON the target
        half_size = ((x1 - x0) // 2, (y1 - y0) // 2)
        small = cv2.resize(glow.astype(np.uint8), half_size, interpolation=cv2.INTER_AREA)
        text = np.zeros((HALF_H, HALF_W), np.uint8)
        text[y0 // 2:y0 // 2 + small.shape[0], x0 // 2:x0 // 2 + small.shape[1]] = small
        if text.any():
            text = cv2.dilate(text, np.ones((3, 3), np.uint8), iterations=TEXT_GROW)
        text = text > 0
        both = text if self.prev_text is None else (text | self.prev_text)
        self.prev_text = text
        return both if both.any() else None
