"""How the background moved between two fields, and what moved on its own.

DIS optical flow between consecutive different fields, minus a smooth 6x4 node grid fitted to it
(it bends with the easy mode's swirl and the hard mode's wave), minus a second layer shared by
decoy insides. The countdown digits and START (a blue glow) are left out.

Ported from the research repository (bubut ``lie_detector/figure_seg/features.py``) with
identical arithmetic. Units: half px of the play area.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import cv2
import numpy as np

from .field import (
    COUNTDOWN_BAND,
    HALF_H,
    HALF_W,
    SCALE,
    Mask,
    Picture,
    Point,
    SharedField,
    flow_between,
    grown,
    is_repeat,
    pixel_grid,
    prepare,
    tint_of,
)

RES_CLIP = 12.0  # half px per field
BORDER_PX = 14  # DIS edge artefacts
FIT_BORDER_PX = 18  # the background fit stays this far inside the field
FIT_STEP = 4
FIT_EXCLUDE = 1.3  # x target size around the target left out of the fit
FIT_MIN_SAMPLES = 40
QUADRATIC_MIN_SAMPLES = 20
QUADRATIC_TERMS = 6
HUBER_PX = 1.0
IRLS_ROUNDS = 3
DISOCC_MARGIN = 8.0  # background sourced this close to the edge is new texture panning in
CROSSHAIR_GROW = 6  # around our crosshair (this and the last field)
WHITE_MIN_SPAN = 20.0
TEXT_ZONE = (170, 0, 590, 260)  # play px: where the countdown digits and START draw
TEXT_GLOW_TINT = 24  # their glow is blue: tinted and bright ...
TEXT_GLOW_V = 170
TEXT_GROW = 5  # ... grown this much to cover the white letter cores
GRID_NX, GRID_NY = 6, 4
GRID_NODES = GRID_NX * GRID_NY
GRID_LAMBDA = 2.0  # smoothness between neighbouring nodes (x the mean data weight)
LAYER2_MIN_RES = 1.0  # leftover motion that may belong to a second background layer ...
LAYER2_MIN_PX = 120  # ... at least this many such pixels away from the target ...
LAYER2_AGREE = 0.6  # ... this share within LAYER2_TOL of their median vector ...
LAYER2_TOL = 1.0
LAYER2_CELLS = 2  # ... spread over at least this many of the 3x3 field cells
LAYER2_EXCLUDE = 1.5  # x target size around the target: never used to find the layer


def _grid_basis() -> Picture:
    """Bilinear weights of each pixel on a ``GRID_NX`` x ``GRID_NY`` node grid -> (H, W, NX * NY)."""
    yy, xx = pixel_grid()
    nodes_x = np.linspace(0, HALF_W - 1, GRID_NX)
    nodes_y = np.linspace(0, HALF_H - 1, GRID_NY)
    wx = np.clip(1 - np.abs(xx[..., None] - nodes_x) / (nodes_x[1] - nodes_x[0]), 0, 1)
    wy = np.clip(1 - np.abs(yy[..., None] - nodes_y) / (nodes_y[1] - nodes_y[0]), 0, 1)
    return (wy[..., :, None] * wx[..., None, :]).reshape(HALF_H, HALF_W, GRID_NY * GRID_NX).astype(np.float32)


def _grid_smoothness() -> Picture:
    """Differences between neighbouring nodes, one per row."""
    pairs: list[tuple[int, int]] = []
    for k in range(GRID_NODES):
        if k % GRID_NX + 1 < GRID_NX:
            pairs.append((k, k + 1))
        if k // GRID_NX + 1 < GRID_NY:
            pairs.append((k, k + GRID_NX))
    rows = np.zeros((len(pairs), GRID_NODES), np.float32)
    for row, (a, b) in enumerate(pairs):
        rows[row, a], rows[row, b] = -1.0, 1.0
    return rows


@dataclass(frozen=True)
class NodeGrid:
    """What the fit of the node grid needs, the same for every field (read-only arrays)."""

    basis: Picture  # (H, W, nodes)
    inside: Mask  # every FIT_STEP-th pixel from here on: away from the edge
    fit_basis: Picture
    fit_x: Picture
    fit_y: Picture
    differences: Picture  # between neighbouring nodes, one per row
    smooth: Picture  # the two regularisers
    ridge: Picture


@lru_cache(maxsize=1)
def node_grid() -> NodeGrid:
    """The node grid, made on the first call (some 20 ms): make it before a round, not in it."""
    yy, xx = pixel_grid()
    basis, differences = _grid_basis(), _grid_smoothness()
    inside = np.zeros((HALF_H, HALF_W), bool)
    inside[FIT_BORDER_PX:-FIT_BORDER_PX, FIT_BORDER_PX:-FIT_BORDER_PX] = True
    fit_inside, fit_basis, fit_x, fit_y = (a[::FIT_STEP, ::FIT_STEP].copy() for a in (inside, basis, xx, yy))
    smooth = differences.T @ differences
    arrays = (basis, fit_inside, fit_basis, fit_x, fit_y, differences, smooth, 1e-6 * np.eye(GRID_NODES))
    for array in arrays:
        array.setflags(write=False)  # shared by every tracker
    return NodeGrid(*arrays)


def bg_field(coef: Picture) -> Picture:
    """Node values (K, 2) -> (``HALF_H``, ``HALF_W``, 2) background flow (current -> previous)."""
    flat = node_grid().basis.reshape(-1, GRID_NODES) @ coef
    return flat.reshape(HALF_H, HALF_W, 2).astype(np.float32)


def fit_background(flow: Picture, valid: Mask, exclude_xy: Picture | Point, exclude_r: float) -> Picture:
    """Huber-IRLS fit of the node grid to the background flow; returns (K, 2) node values.

    Solves (A' W A + lam D' D) theta = A' W f per axis: it bends locally, but the nodes are coupled,
    so a target-sized patch of other motion cannot pull the field (and the target's surroundings are
    left out).
    """
    grid = node_grid()
    keep = valid[::FIT_STEP, ::FIT_STEP] & grid.inside
    if exclude_r > 0:
        keep &= np.hypot(grid.fit_x - exclude_xy[0], grid.fit_y - exclude_xy[1]) > exclude_r
    samples, values = grid.fit_basis[keep], flow[::FIT_STEP, ::FIT_STEP][keep]
    if len(samples) < FIT_MIN_SAMPLES:
        return np.zeros((GRID_NODES, 2), np.float32)
    weights = np.ones(len(samples), np.float32)
    theta = np.zeros((GRID_NODES, 2), np.float32)
    for _ in range(IRLS_ROUNDS):
        weighted = (samples * weights[:, None]).T
        normal = weighted @ samples
        lam = GRID_LAMBDA * float(np.trace(normal)) / GRID_NODES
        theta = np.linalg.solve(normal + lam * grid.smooth + grid.ridge, weighted @ values)
        error = np.hypot(*(values - samples @ theta).T)
        weights = np.sqrt(1.0 / np.maximum(1.0, error / HUBER_PX)).astype(np.float32)
    return theta.astype(np.float32)


class QuadraticBackground:
    """The background's flow as one quadratic field, fitted away from a target of ``size`` (Huber IRLS)."""

    def __init__(self, size: float) -> None:
        self._exclude = FIT_EXCLUDE * size
        self._basis: Picture | None = None  # of every pixel, made with the first field
        self._fit: tuple[Picture, Picture, Picture, Picture] | None = None  # inside, basis, x, y of the samples

    def fit(self, flow: Picture, valid: Mask, around: Picture) -> Picture:
        """The background's flow everywhere, from the ``valid`` pixels that are not ``around`` the target."""
        h, w = valid.shape
        if self._basis is None or self._fit is None:
            self._basis, self._fit = self._prepared(h, w)
        fit_inside, fit_basis, fit_x, fit_y = self._fit
        keep = valid[::FIT_STEP, ::FIT_STEP] & fit_inside
        keep &= np.hypot(fit_x - around[0], fit_y - around[1]) > self._exclude
        samples, values = fit_basis[keep], flow[::FIT_STEP, ::FIT_STEP][keep]
        if len(samples) < QUADRATIC_MIN_SAMPLES:
            return np.zeros_like(flow)
        weights = np.ones(len(samples), np.float32)
        coef = np.zeros((QUADRATIC_TERMS, 2), np.float32)
        for _ in range(IRLS_ROUNDS):
            coef = np.linalg.lstsq(samples * weights[:, None], values * weights[:, None], rcond=None)[0]
            error = np.hypot(*(values - samples @ coef).T)
            weights = np.sqrt(1.0 / np.maximum(1.0, error / HUBER_PX)).astype(np.float32)
        return (self._basis.reshape(-1, QUADRATIC_TERMS) @ coef).reshape(h, w, 2).astype(np.float32)

    @staticmethod
    def _prepared(h: int, w: int) -> tuple[Picture, tuple[Picture, Picture, Picture, Picture]]:
        yy, xx = pixel_grid((h, w))
        xn, yn = xx / w, yy / h
        basis = np.stack([np.ones_like(xn), xn, yn, xn * xn, xn * yn, yn * yn], -1)
        inside = np.zeros((h, w), bool)
        inside[FIT_BORDER_PX:-FIT_BORDER_PX, FIT_BORDER_PX:-FIT_BORDER_PX] = True
        fit_inside, fit_basis, fit_x, fit_y = (a[::FIT_STEP, ::FIT_STEP].copy() for a in (inside, basis, xx, yy))
        return basis, (fit_inside, fit_basis, fit_x, fit_y)


def sourced(background: Picture) -> Mask:
    """Pixels whose background came from inside the previous field (not new texture at an edge)."""
    h, w = background.shape[:2]
    yy, xx = pixel_grid((h, w))
    sx, sy = xx + background[..., 0], yy + background[..., 1]
    margin = DISOCC_MARGIN + BORDER_PX
    return (sx >= margin) & (sx <= w - 1 - margin) & (sy >= margin) & (sy <= h - 1 - margin)


def remove_layer2(res: Picture, valid: Mask, exclude_xy: Picture | Point, exclude_r: float) -> Picture:
    """Leftover flow with a second background layer zeroed.

    Decoys can be windows onto a second layer: their insides move together, with one shared vector
    relative to the main background. That vector is looked for among strong leftover motion away
    from the target (shared and spread out, so the target itself cannot pass for it).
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
    cells = np.unique((ys[close] * 3 // h) * 3 + xs[close] * 3 // w).size  # of the 3x3 cells of the field
    if cells < LAYER2_CELLS:
        return res
    off = np.hypot(res[..., 0] - median[0], res[..., 1] - median[1])
    out = res.copy()
    out[off < np.minimum(mag, LAYER2_TOL)] = 0.0
    return out


def inner_mask(shape: tuple[int, int]) -> Mask:
    """The pixels of a field that are not at its edge, where the optical flow is wrong."""
    valid = np.zeros(shape, bool)
    valid[BORDER_PX : shape[0] - BORDER_PX, BORDER_PX : shape[1] - BORDER_PX] = True
    return valid


class FieldMotion:
    """One round's fields, from the lock-on (play px point and white mask)."""

    def __init__(self, lock_xy: Point, lock_mask: Mask) -> None:
        self.lock_xy: Point = (lock_xy[0] * SCALE, lock_xy[1] * SCALE)
        small = cv2.resize(lock_mask.astype(np.uint8), (HALF_W, HALF_H), interpolation=cv2.INTER_NEAREST)
        self.lock_mask: Mask = small > 0
        ys, xs = np.nonzero(self.lock_mask)
        self.size = float(np.clip(float(max(np.ptp(xs), np.ptp(ys))) or 50.0, 20, 90))
        self.dis = cv2.DISOpticalFlow.create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        self.prev: Picture | None = None
        self.prev_cross: Mask | None = None
        self.white_lo: Any = None  # the grey level where white starts ...
        self.white_span: Any = None  # ... and its span
        self.prev_text: Mask | None = None  # last field's countdown-text mask
        self.band: Mask | None = None  # this and the last field's, or None
        node_grid()  # made here, at the lock-on, and not in the round's first update

    def step(
        self, play_bgr: Picture, target_xy: Picture | Point, shared: SharedField | None = None
    ) -> tuple[Picture, Picture, Picture] | None:
        """One frame -> (grey, leftover motion magnitude, background flow), or None for a repeated field.

        ``target_xy``: where the target is believed to be, left out of the background fit. ``shared``:
        the motion tracker's own of the same frame, so the field is prepared and the flow computed
        once for both.
        """
        if shared is not None:
            gray, cross = shared["gray"], shared["cross"]
        else:
            gray, cross, _ = prepare(play_bgr)
        if self.prev is not None and is_repeat(gray, self.prev):
            return None
        if self.white_lo is None:
            self.white_lo, self.white_span = self._white_ref(gray)
        valid = inner_mask((gray.shape[0], gray.shape[1]))
        self.band = self._text(play_bgr)
        if self.band is not None:
            valid[self.band] = False  # countdown digits / START: not motion
        flow = np.zeros((*gray.shape, 2), np.float32)
        coef = np.zeros((GRID_NODES, 2), np.float32)
        if self.prev is not None and self.prev_cross is not None:
            both = (cross | self.prev_cross).astype(np.uint8)
            if both.any():
                valid &= ~(grown(both, CROSSHAIR_GROW) > 0)
            flow = self._flow(gray, self.prev, shared)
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

    def _flow(self, gray: Picture, prev: Picture, shared: SharedField | None) -> Picture:
        if shared is not None and shared["flow"] is not None and shared["prev"] is prev:
            return shared["flow"]  # the same pair of fields: the same flow
        return flow_between(self.dis, gray, prev)

    def _white_ref(self, gray: Picture) -> tuple[float, float]:
        """Background 90th percentile (bar the target and the countdown) and the lock's white above it."""
        background = np.ones(gray.shape, bool)
        x0, y0, x1, y1 = (int(v * SCALE) for v in COUNTDOWN_BAND)
        background[y0:y1, x0:x1] = False
        background &= ~(grown(self.lock_mask.astype(np.uint8), CROSSHAIR_GROW) > 0)
        low = float(np.percentile(gray[background], 90)) if background.any() else 128.0
        high = float(np.median(gray[self.lock_mask])) if self.lock_mask.any() else 250.0
        return low, max(WHITE_MIN_SPAN, high - low)

    def _text(self, play_bgr: Picture) -> Mask | None:
        """The countdown digits / START (this and the last field's), or None if there are none."""
        x0, y0, x1, y1 = TEXT_ZONE
        b, g, r = cv2.split(play_bgr[y0:y1, x0:x1])
        glow = (tint_of(b, g, r) > TEXT_GLOW_TINT) & (cv2.max(cv2.max(b, g), r) > TEXT_GLOW_V)
        glow &= (b >= g) & (b > r)  # blue-dominant; our crosshair is green and sits ON the target
        half_size = ((x1 - x0) // 2, (y1 - y0) // 2)
        small = cv2.resize(glow.astype(np.uint8), half_size, interpolation=cv2.INTER_AREA)
        text = np.zeros((HALF_H, HALF_W), np.uint8)
        text[y0 // 2 : y0 // 2 + small.shape[0], x0 // 2 : x0 // 2 + small.shape[1]] = small
        if text.any():
            text = grown(text, TEXT_GROW)
        now = text > 0
        both = now if self.prev_text is None else (now | self.prev_text)
        self.prev_text = now
        return both if both.any() else None
