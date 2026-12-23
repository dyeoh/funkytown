"""The cursor point: smoothed, and never outside the predicted outline; and our crosshair in the picture.

Ported from the research repository (bubut ``lie_detector/figure_seg/aim.py``, the One-Euro
filter of ``solvers/figure_flow.py`` and ``cursor_disc`` of ``figure_replay.py``) with identical
arithmetic. Units: half px of the play area unless stated.
"""

from __future__ import annotations

import cv2
import numpy as np

from .field import HALF_H, HALF_W, Picture, Point

EDGE_MIN = 1.0  # the point stays at least this far inside the outline
INSIDE_SHARE = 0.4  # else it is pulled to a pixel at least this deep (x the deepest)
MEAS_SIGMA = 3.5
ACCEL_SIGMA = 140.0  # half px / s^2
LEAD_S = 0.03
EURO_MIN_CUTOFF = 1.8  # One-Euro smoother (Hz): damps the wobble at slow speed ...
EURO_BETA = 0.05  # ... and opens up with speed
EURO_D_CUTOFF = 1.0
FAST_MIN_CUTOFF, FAST_BETA = 3.0, 0.05  # the light smoother for a lead-compensated aim
PLAY_HALF = (HALF_W, HALF_H)
CURSOR_GREEN = 40  # the crosshair: green this far above red and blue
CURSOR_MIN_PX = 20
CURSOR_PAD = 4  # play px: its dark outline around the green
CURSOR_MAX_R = 40  # play px: anything larger is not the crosshair


def cursor_disc(play_bgr: Picture) -> tuple[float, float, float] | None:
    """(x, y, radius) of the green crosshair in the play area (play px), or None."""
    b, g, r = cv2.split(play_bgr)
    # saturating uint8 subtraction: a negative difference becomes 0, which is not above the margin either
    ys, xs = np.nonzero((cv2.subtract(g, r) > CURSOR_GREEN) & (cv2.subtract(g, b) > CURSOR_GREEN))
    if len(xs) < CURSOR_MIN_PX:
        return None
    cx, cy = float(np.median(xs)), float(np.median(ys))
    radius = float(np.percentile(np.hypot(xs - cx, ys - cy), 98)) + CURSOR_PAD
    if radius > CURSOR_MAX_R:
        return None
    return cx, cy, radius


class OneEuro:
    """2-D One-Euro filter (Casiez et al. 2012): low lag when fast, smooth when slow."""

    def __init__(self, min_cutoff: float = EURO_MIN_CUTOFF, beta: float = EURO_BETA) -> None:
        self.value: Picture | None = None
        self.deriv: Picture = np.zeros(2)
        self.t: float | None = None
        self.min_cutoff, self.beta = min_cutoff, beta

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * np.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def update(self, xy: Picture | Point, t: float) -> Picture:
        """The smoothed point for a new sample at time ``t``."""
        xy = np.asarray(xy, float)
        if self.value is None or self.t is None or t <= self.t:
            self.value, self.t = xy, t
            return self.value
        dt = t - self.t
        self.t = t
        blend = self._alpha(EURO_D_CUTOFF, dt)
        self.deriv = blend * ((xy - self.value) / dt) + (1 - blend) * self.deriv
        cutoff = self.min_cutoff + self.beta * float(np.hypot(*self.deriv))
        blend = self._alpha(cutoff, dt)
        self.value = blend * xy + (1 - blend) * self.value
        return self.value


class CursorFilter:
    """Smooth the aim point without lag, never leaving the outline."""

    def __init__(self, xy: Point, t: float) -> None:
        self.x: Picture = np.array([xy[0], xy[1], 0.0, 0.0])  # Kalman state: position, velocity
        self.covariance: Picture = np.diag([9.0, 9.0, 36.0, 36.0])
        self.t = t
        self.euro = OneEuro()
        self.fast = OneEuro(FAST_MIN_CUTOFF, FAST_BETA)
        self.out: Point = (float(xy[0]), float(xy[1]))

    def hold(self, xy: Point, t: float) -> Point:
        """A still target at ``xy`` (the countdown): constant-velocity Kalman, then the One-Euro smoother."""
        dt = max(1e-3, t - self.t)
        self.t = t
        transition = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], float)
        gain = np.array([[dt * dt / 2, 0], [0, dt * dt / 2], [dt, 0], [0, dt]])
        self.x = transition @ self.x
        self.covariance = transition @ self.covariance @ transition.T + gain @ gain.T * ACCEL_SIGMA**2
        observe = np.eye(2, 4)
        innovation = observe @ self.covariance @ observe.T + np.eye(2) * MEAS_SIGMA**2
        kalman = self.covariance @ observe.T @ np.linalg.inv(innovation)
        self.x = self.x + kalman @ (np.asarray(xy) - observe @ self.x)
        self.covariance = (np.eye(4) - kalman @ observe) @ self.covariance
        self.x[0] = float(np.clip(self.x[0], 0, PLAY_HALF[0] - 1))
        self.x[1] = float(np.clip(self.x[1], 0, PLAY_HALF[1] - 1))
        point = self.euro.update(self.x[:2] + self.x[2:] * LEAD_S, t)
        self.out = (float(point[0]), float(point[1]))
        return self.out

    def aim(self, xy: Point, t: float, depth: Picture) -> Point:
        """An already-filtered, lead-compensated aim point: the light One-Euro and the inside clamp.

        ``depth``: distance transform of the outline at the pose the point belongs to.
        """
        point = _inside(self.fast.update(np.asarray(xy, float), t), depth)
        self.x[:2], self.t = point, t
        self.out = (float(point[0]), float(point[1]))
        return self.out


def _inside(point: Picture, depth: Picture) -> Picture:
    """``point`` if it is at least ``EDGE_MIN`` inside the outline, else the nearest deep pixel."""
    h, w = depth.shape
    x, y = int(np.clip(round(point[0]), 0, w - 1)), int(np.clip(round(point[1]), 0, h - 1))
    if depth[y, x] >= EDGE_MIN:
        return point
    deep = depth >= max(EDGE_MIN, INSIDE_SHARE * float(depth.max()))
    if not deep.any():
        return point
    ys, xs = np.nonzero(deep)
    nearest = int(np.argmin((xs - point[0]) ** 2 + (ys - point[1]) ** 2))
    return np.array([float(xs[nearest]), float(ys[nearest])])
