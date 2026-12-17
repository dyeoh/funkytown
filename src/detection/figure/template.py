"""The target as a rigid sprite: its lock-on silhouette, only moved and turned.

    template = Template(lock_mask_half)
    x, y, angle, score = template.fit(fill_evidence, rim_evidence, predicted_xy, last_angle)
    mask = template.mask_at(x, y, angle)        # bool, the full outline
    ax, ay = template.aim_at(x, y, angle)       # the shape's deepest point (where the cursor goes)

Ported from the research repo (bubut lie_detector/figure_seg/rigid.py, same
author) with identical arithmetic.

Units: half px of the play area; angles in degrees.
"""

from __future__ import annotations

import cv2
import numpy as np

HALF_H, HALF_W = 254, 379
ANGLE_STEP = 3
W_IN, W_RIM = 0.60, 0.40
W_DIST = 0.001                       # per px^2 from the prediction (the scores are correlations, ~0..1)
DEEP_SHARE = 0.8                     # the aim point is among the pixels at least this deep (x the deepest)
SYM_PERIODS = (15, 60, 72, 90, 120, 180)   # degrees tried as the shape's own symmetry (15: round)
SYM_IOU = 0.85


def _fill_holes(mask):
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros(mask.shape, np.uint8)
    cv2.drawContours(out, contours, -1, 1, -1)
    return out


class Template:
    """The lock-on silhouette (bool, half px), centred, at any angle."""

    def __init__(self, lock_mask_half):
        mask = cv2.morphologyEx(lock_mask_half.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        mask = _fill_holes(mask)
        ys, xs = np.nonzero(mask)
        cy, cx = float(ys.mean()), float(xs.mean())
        reach = int(np.ceil(np.hypot(ys - cy, xs - cx).max())) + 3
        self.R = reach
        side = 2 * reach + 1
        canvas = np.zeros((side, side), np.uint8)
        rows = (ys - cy + reach).round().astype(int).clip(0, 2 * reach)
        cols = (xs - cx + reach).round().astype(int).clip(0, 2 * reach)
        canvas[rows, cols] = 1
        self.base = cv2.morphologyEx(canvas, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        depth = cv2.distanceTransform(self.base, cv2.DIST_L2, 3)
        yy, xx = np.mgrid[0:side, 0:side]
        from_centre = np.where(depth >= DEEP_SHARE * depth.max(), np.hypot(xx - reach, yy - reach), np.inf)
        iy, ix = np.unravel_index(int(np.argmin(from_centre)), from_centre.shape)
        self.aim_off = np.array([ix - reach, iy - reach], float)      # deepest point relative to the centre
        self._cache = {}

    def rotated(self, angle):
        """(filled silhouette, rim) float32 at an angle (rounded to ANGLE_STEP)."""
        key = int(round(angle / ANGLE_STEP)) * ANGLE_STEP % 360
        if key not in self._cache:
            turn = cv2.getRotationMatrix2D((self.R, self.R), key, 1.0)
            fill = cv2.warpAffine(self.base, turn, self.base.shape[::-1], flags=cv2.INTER_NEAREST)
            rim = cv2.dilate(fill, np.ones((3, 3), np.uint8)) - cv2.erode(fill, np.ones((3, 3), np.uint8))
            self._cache[key] = (fill.astype(np.float32), rim.astype(np.float32))
        return self._cache[key]

    def fit(self, fill_evidence, rim_evidence, pred, angle_prev, span, shift):
        """Best (x, y, angle, score) within +-shift of pred and +-span of angle_prev."""
        px, py = int(round(pred[0])), int(round(pred[1]))
        x0, y0 = px - self.R - shift, py - self.R - shift
        size = 2 * (self.R + shift) + 1
        roi_fill = _crop(fill_evidence, x0, y0, size)
        roi_rim = _crop(rim_evidence, x0, y0, size)
        yy, xx = np.mgrid[-shift:shift + 1, -shift:shift + 1].astype(np.float32)
        penalty = W_DIST * (xx + (px - pred[0])) ** 2 + W_DIST * (yy + (py - pred[1])) ** 2
        best, best_map = (-1e9, px, py, angle_prev), None
        for k in range(-span // ANGLE_STEP, span // ANGLE_STEP + 1):
            angle = angle_prev + k * ANGLE_STEP
            fill, rim = self.rotated(angle)
            match_fill = cv2.matchTemplate(roi_fill, fill, cv2.TM_CCOEFF_NORMED)
            match_rim = cv2.matchTemplate(roi_rim, rim, cv2.TM_CCOEFF_NORMED)
            fitness = W_IN * match_fill + W_RIM * match_rim - penalty
            iy, ix = np.unravel_index(int(np.argmax(fitness)), fitness.shape)
            if fitness[iy, ix] > best[0]:
                best = (float(fitness[iy, ix]), px - shift + ix, py - shift + iy, angle)
                best_map = (fitness, ix, iy)
        score, bx, by, angle = best
        dx, dy = _peak_offset(*best_map)
        return float(bx + dx), float(by + dy), float(angle), score

    def mask_at(self, x, y, angle, shape=(HALF_H, HALF_W)):
        """The full outline at a pose -> bool mask of ``shape``."""
        fill, _ = self.rotated(angle)
        out = np.zeros(shape, bool)
        x0, y0 = int(round(x)) - self.R, int(round(y)) - self.R
        h, w = shape
        sx0, sy0 = max(0, -x0), max(0, -y0)
        x1, y1 = min(w, x0 + fill.shape[1]), min(h, y0 + fill.shape[0])
        left, top = max(0, x0), max(0, y0)
        if x1 > left and y1 > top:
            out[top:y1, left:x1] = fill[sy0:sy0 + y1 - top, sx0:sx0 + x1 - left] > 0
        return out

    def aim_at(self, x, y, angle):
        """The shape's deepest point at a pose (angle rounded to ANGLE_STEP, as the outline is)."""
        return aim_point(x, y, int(round(angle / ANGLE_STEP)) * ANGLE_STEP, self.aim_off)


def aim_point(x, y, angle, aim_off):
    """Centre (x, y) plus ``aim_off`` turned by ``angle`` degrees.

    cv2.getRotationMatrix2D turns counter-clockwise on screen (y down):
    x' = c x + s y, y' = -s x + c y.
    """
    radians = np.deg2rad(angle)
    c, s = np.cos(radians), np.sin(radians)
    return float(x + c * aim_off[0] + s * aim_off[1]), float(y - s * aim_off[0] + c * aim_off[1])


def symmetry_period(template, min_iou=SYM_IOU):
    """The smallest turn (degrees) that maps the shape onto itself: 120 for a triangle, 360 for a 'T'.

    Poses a period apart are the same outline, so angles are compared modulo it.
    """
    base = template.rotated(0.0)[0] > 0.5
    for period in SYM_PERIODS:
        turned = template.rotated(float(period))[0] > 0.5
        if float((base & turned).sum()) / max(1.0, float((base | turned).sum())) >= min_iou:
            return float(period)
    return 360.0


def edge_map(gray):
    """Image edge strength normalised to its 95th percentile.

    np.hypot, not cv2.magnitude: the latter's last digit depends on where the
    arrays sit in memory (IPP), which made a replay of the same frames differ.
    """
    g = gray.astype(np.float32)
    edges = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    return np.clip(edges / max(1.0, float(np.percentile(edges, 95))), 0, 1.5).astype(np.float32)


def _peak_offset(fitness, ix, iy):
    """Parabolic sub-pixel offset of a peak."""
    dx = dy = 0.0
    if 0 < ix < fitness.shape[1] - 1:
        a, b, c = fitness[iy, ix - 1], fitness[iy, ix], fitness[iy, ix + 1]
        den = a - 2 * b + c
        if den < 0:
            dx = 0.5 * (a - c) / den
    if 0 < iy < fitness.shape[0] - 1:
        a, b, c = fitness[iy - 1, ix], fitness[iy, ix], fitness[iy + 1, ix]
        den = a - 2 * b + c
        if den < 0:
            dy = 0.5 * (a - c) / den
    return dx, dy


def _crop(image, x0, y0, size):
    out = np.zeros((size, size), np.float32)
    h, w = image.shape
    x1, y1 = x0 + size, y0 + size
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if cx0 < cx1 and cy0 < cy1:
        out[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = image[cy0:cy1, cx0:cx1]
    return out
