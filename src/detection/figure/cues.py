"""Image cues for a rigid pose: dense maps once per field, sparse template samples per pose.

Sampler: points on the lock-on shape's rim (with outward normals), inside it
and on a ring just outside it, turned to any angle (as Template.rotated).
``cues(maps, sampler, poses)`` scores N poses at once:

    rim      gradient direction aligned with the rim normal (either polarity), weighted by edge strength
    rim_sgn  the same, signed (+: lighter outside the shape)
    lite     lightness inside minus on the ring outside
    smooth   less texture inside than on the ring outside (a translucent fill washes the background out)
    mot_rim  own motion on the rim (a translucent target shows the background's motion inside)
    dif_rim  field difference after cancelling the background's motion, on the rim

Samples under the crosshair (or outside the field) are left out: each cue is
the mean over the samples that are visible. The crosshair sits ON the target,
so ``ok_rim`` / ``ok_fill`` say per pose whether enough samples were visible;
a cue that is not ok is unknown, never bad.

Ported from the research repo (bubut lie_detector/figure_seg/cues.py, same
author) with identical arithmetic; cues nothing reads are gone.

Units: half px of the play area; angles in degrees.
"""

from __future__ import annotations

import cv2
import numpy as np

N_RIM = 48
N_IN = 32
RING_OUT = 3.0                      # outside the rim
THIN_DEPTH = 2.6                    # deepest interior point of a stroke shape ('T')
ANGLE_STEP = 3
THIN_RING = 0.5                     # x the furthest point of a stroke shape: radius of its angle-free ring
MIN_RIM = 0.3                       # share of the rim samples that must be visible for the rim cues
MIN_FILL = 0.2                      # ... of the inside samples (with MIN_RIM of the ring) for the fill cues


def _even(points, n):
    index = np.linspace(0, len(points) - 1, min(n, len(points))).round().astype(int)
    return points[index]


class Sampler:
    """Sparse sample points of a Template, relative to its centre."""

    turns = True

    def __init__(self, template):
        base, reach = template.base.astype(np.uint8), template.R
        contours, _ = cv2.findContours(base, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        total = sum(len(c) for c in contours)
        rim = np.concatenate([_even(c[:, 0, :].astype(np.float32), max(4, int(round(N_RIM * len(c) / total))))
                              for c in contours if len(c) >= 4])
        soft = cv2.GaussianBlur(base.astype(np.float32), (0, 0), 1.5)
        gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3)
        xi, yi = rim[:, 0].astype(int), rim[:, 1].astype(int)
        normals = -np.stack([gx[yi, xi], gy[yi, xi]], 1)
        normals /= np.maximum(np.hypot(normals[:, 0], normals[:, 1]), 1e-6)[:, None]
        depth = cv2.distanceTransform(base, cv2.DIST_L2, 3)
        deepest = float(depth.max())
        self.thin = deepest < THIN_DEPTH
        floor = 0.6 * deepest if self.thin else min(2.0, 0.5 * deepest)
        ys, xs = np.nonzero(depth >= floor)
        inside = _even(np.stack([xs, ys], 1).astype(np.float32), N_IN)
        self.rim, self.nrm, self.inn = rim - reach, normals, inside - reach
        self.out = self.rim + RING_OUT * normals


class DiscSampler:
    """The same interface for a disc of the shape's area: sample points that do not depend on the angle.

    After the fade the angle is poorly observable, and a wrong angle takes a
    non-round shape's rim samples off its edge; the ring keeps the position
    evidence (the target's moving edge sweeps it whatever its angle).
    """

    turns = False

    def __init__(self, template, thin=False):
        radius = float(np.sqrt(template.base.sum() / np.pi))
        if thin:                                                  # strokes: a ring half-way out
            ys, xs = np.nonzero(template.base)
            radius = THIN_RING * float(np.hypot(xs - template.R, ys - template.R).max())
        around = np.linspace(0, 2 * np.pi, N_RIM, endpoint=False)
        normals = np.stack([np.cos(around), np.sin(around)], 1).astype(np.float32)
        inner = np.linspace(0, 2 * np.pi, N_IN, endpoint=False)
        radii = (0.25 + 0.4 * (np.arange(N_IN) % 3) / 2.0) * radius                # three rings inside
        self.rim, self.nrm = normals * radius, normals
        self.inn = (np.stack([np.cos(inner), np.sin(inner)], 1) * radii[:, None]).astype(np.float32)
        self.out = normals * (radius + RING_OUT)


class Maps:
    """Dense per-field maps at half resolution."""

    def __init__(self, gray, res_mag, invalid, dif):
        g = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 0.8)
        gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.hypot(gx, gy) + 1e-3
        self.ux, self.uy = gx / mag, gy / mag
        self.gw = np.minimum(1.0, mag / max(1.0, float(np.percentile(mag, 90)))).astype(np.float32)
        self.lite = g / 255.0
        raw = gray.astype(np.float32)
        mean = cv2.blur(raw, (5, 5))
        self.tex = np.sqrt(np.maximum(cv2.blur(raw * raw, (5, 5)) - mean * mean, 0.0)) / 255.0
        self.res = res_mag.astype(np.float32)
        self.dif = dif.astype(np.float32)
        self.valid = ~invalid
        self.h, self.w = gray.shape
        self.bg = None                                            # background flow (current -> previous)
        self._at = (None, None, None, None, None)

    def take(self, values, xy):
        """values at points xy (..., 2), nearest pixel; second value: usable (in the field, not hidden)."""
        key = id(xy)                                              # the same points are read from several maps
        if self._at[0] != key:
            x, y = np.rint(xy[..., 0]).astype(np.intp), np.rint(xy[..., 1]).astype(np.intp)
            ok = (x >= 0) & (x < self.w) & (y >= 0) & (y < self.h)
            np.clip(x, 0, self.w - 1, out=x)
            np.clip(y, 0, self.h - 1, out=y)
            ok &= self.valid[y, x]
            self._at = (key, xy, x, y, ok)                        # xy kept alive so its id stays unique
        _, _, x, y, ok = self._at
        return values[y, x], ok


def _turned(points, cos, sin):
    """points (M, 2) turned by each pose's angle -> (N, M, 2); as cv2.getRotationMatrix2D + warpAffine."""
    x = cos[:, None] * points[None, :, 0] + sin[:, None] * points[None, :, 1]
    y = -sin[:, None] * points[None, :, 0] + cos[:, None] * points[None, :, 1]
    return np.stack([x, y], -1)


def _mean(values, ok):
    count = ok.sum(-1)
    return (values * ok).sum(-1) / np.maximum(count, 1), count


def cues(maps, sampler, poses):
    """Cue values for poses (N, 3: x, y, angle) -> dict of (N,) arrays, plus ``ok_rim`` and ``ok_fill``."""
    poses = np.asarray(poses, np.float32).reshape(-1, 3)
    angle = np.radians((np.rint(poses[:, 2] / ANGLE_STEP) * ANGLE_STEP) % 360)
    cos, sin = np.cos(angle).astype(np.float32), np.sin(angle).astype(np.float32)
    centre = poses[:, None, :2]
    if sampler.turns:
        groups = (sampler.rim, sampler.inn, sampler.out)
        p_rim, p_in, p_out = (_turned(points, cos, sin) + centre for points in groups)
        normals = _turned(sampler.nrm, cos, sin)
    else:
        p_rim, p_in, p_out = (points[None] + centre for points in (sampler.rim, sampler.inn, sampler.out))
        normals = np.broadcast_to(sampler.nrm[None], p_rim.shape)
    out = {}
    ux, ok_rim = maps.take(maps.ux, p_rim)
    uy, _ = maps.take(maps.uy, p_rim)
    gw, _ = maps.take(maps.gw, p_rim)
    aligned = (ux * normals[..., 0] + uy * normals[..., 1]) * gw
    out['rim'], n_rim = _mean(np.abs(aligned), ok_rim)
    out['rim_sgn'], _ = _mean(aligned, ok_rim)
    lite_in, ok_in = maps.take(maps.lite, p_in)
    lite_out, ok_out = maps.take(maps.lite, p_out)
    mean_in, n_in = _mean(lite_in, ok_in)
    mean_out, n_out = _mean(lite_out, ok_out)
    out['lite'] = mean_in - mean_out
    tex_in, _ = _mean(maps.take(maps.tex, p_in)[0], ok_in)
    tex_out, _ = _mean(maps.take(maps.tex, p_out)[0], ok_out)
    out['smooth'] = (tex_out - tex_in) / (tex_out + tex_in + 1e-3)
    out['mot_rim'] = _mean(maps.take(maps.res, p_rim)[0], ok_rim)[0]
    out['dif_rim'] = _mean(maps.take(maps.dif, p_rim)[0], ok_rim)[0]
    out['ok_rim'] = n_rim >= MIN_RIM * sampler.rim.shape[0]
    out['ok_fill'] = (n_in >= MIN_FILL * sampler.inn.shape[0]) & (n_out >= MIN_RIM * sampler.out.shape[0])
    return out


_grids = {}


def _pixel_grid(shape):
    """(yy, xx) pixel coordinates of a field of SHAPE (float32), built once per shape."""
    if shape not in _grids:
        yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
        _grids[shape] = (yy, xx)
    return _grids[shape]


def difference(gray, prev_gray, background):
    """|gray - prev_gray moved by the background flow (current -> previous)|, blurred, 0..1."""
    yy, xx = _pixel_grid(gray.shape)
    warped = cv2.remap(prev_gray.astype(np.float32), xx + background[..., 0], yy + background[..., 1],
                       cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return cv2.GaussianBlur(np.abs(gray.astype(np.float32) - warped), (0, 0), 1.0) / 255.0
