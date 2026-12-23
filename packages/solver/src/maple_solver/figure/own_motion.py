"""What moves on its own: the evidence the path tracker (``paths.py``) reads along the figure's outline.

In the figure minigame the stone and all decoys are one layer that pans and warps; only the real
figure moves by itself. So an earlier field is bent the way the background moved and subtracted:
the decoys cancel, the figure's outline lights up. That picks the right shape. It lights up almost
as much where the figure has just been, though (2.18 now, 2.12 there, on average), so edges that
the bent earlier field does not have there count most: they are now, not before. The outline's own
contrast (the game draws a double line just outside the fill) helps to find its exact place.

A piece of outline that cannot be seen (beyond the edge, under our crosshair, under the START glow)
is unknown, not a mismatch: it counts as an ordinary point would.

Both are combined once per field into one map per edge direction, each already holding the best of
three distances along that direction. Scoring a pose is then one lookup per outline point.

Units: half px of the play area; angles in degrees, as ``template.py`` turns them.
"""

from __future__ import annotations

import cv2
import numpy as np

from .background import FIT_EXCLUDE, TEXT_GLOW_TINT, TEXT_GLOW_V, TEXT_GROW, bg_field, fit_background
from .cues import cover_crosshair
from .cursor import cursor_disc
from .field import HALF_H, HALF_W, Mask, Picture, flow_between, grown, pixel_grid
from .template import Template

OUTLINE_POINTS = 48  # sampled along the silhouette
OUTLINE_SMOOTH = 7  # contour points averaged (at twice the mask's size)
DIRECTIONS = 32  # edge directions the maps are made for
DISTANCES = (0.0, 1.5, 3.0)  # outside the fill: the game's double line lies here
EDGE_CAP = 2.5  # an edge this many times the local level is as good as any
EDGE_WINDOW = 15  # side of the neighbourhood that sets the local level ...
EDGE_FLOOR = 14.0  # ... plus this, so flat areas do not count as edges
MOTION_SPAN = 12.0  # grey levels of difference that count 1
MOTION_CAP = 3.0
MOTION_WEIGHT = 0.8  # of any difference to the earlier field
EDGE_WEIGHT = 0.35  # of the outline's contrast
NEW_EDGE_WEIGHT = 1.0  # of contrast the earlier field does not have there
HIDDEN_EDGE, HIDDEN_MOTION, HIDDEN_NEW = 1.3, 0.9, 0.6  # an unseen point counts as an ordinary one
UNSEEN = -9.0
FLOW_PRESET = cv2.DISOPTICAL_FLOW_PRESET_FAST  # 5 ms less than MEDIUM; the background is smooth
SOURCE_MARGIN = 3  # a background that came from beyond the edge is new, not moving
CROSSHAIR_PAD = 2

Part = tuple[int, int, int, int]  # x0, y0, x1, y1
Around = tuple[float, float, float, float]
Gradient = tuple[Picture, Picture]


def outline(template: Template) -> tuple[Picture, Picture]:
    """(points, outward directions) of a ``Template``'s silhouette, relative to its centre."""
    big = cv2.resize(template.base, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    contours, _ = cv2.findContours(big, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    line = max(contours, key=len)[:, 0].astype(float)
    pad, kernel = OUTLINE_SMOOTH // 2, np.ones(OUTLINE_SMOOTH) / OUTLINE_SMOOTH
    line = np.stack([np.convolve(np.r_[line[-pad:, k], line[:, k], line[:pad, k]], kernel, "valid") for k in (0, 1)], 1)
    along = np.roll(line, -4, 0) - np.roll(line, 4, 0)
    outward = np.stack([along[:, 1], -along[:, 0]], 1)
    outward /= np.hypot(*outward.T)[:, None] + 1e-9
    points = (line - 0.5) / 2 - template.R
    if (points * outward).sum(1).mean() < 0:
        outward = -outward
    picked = np.linspace(0, len(points), OUTLINE_POINTS, endpoint=False).astype(int)
    return points[picked].astype(np.float32), outward[picked].astype(np.float32)


class OwnMotion:
    """Scores poses of one silhouette; ``look`` once per field, then call with poses."""

    def __init__(self, template: Template) -> None:
        points, outward = outline(template)
        turns = np.deg2rad(np.arange(360))
        cos, sin = np.cos(turns)[:, None], np.sin(turns)[:, None]
        self._dx = (cos * points[:, 0] + sin * points[:, 1]).astype(np.float32)  # (360, points)
        self._dy = (-sin * points[:, 0] + cos * points[:, 1]).astype(np.float32)
        facing = np.arctan2(
            -sin * outward[:, 0] + cos * outward[:, 1],
            cos * outward[:, 0] + sin * outward[:, 1],
        )
        direction = np.rint(facing / (2 * np.pi) * DIRECTIONS).astype(int) % DIRECTIONS
        self._pad = template.R + int(max(DISTANCES)) + 2  # no pose centred in the picture reaches further
        self._shape = (HALF_H + 2 * self._pad, HALF_W + 2 * self._pad)
        self._plane = (direction * self._shape[0] * self._shape[1]).astype(np.int64)
        unseen = MOTION_WEIGHT * HIDDEN_MOTION + EDGE_WEIGHT * HIDDEN_EDGE + NEW_EDGE_WEIGHT * HIDDEN_NEW
        self._maps: Picture = np.full((DIRECTIONS, *self._shape), unseen, np.float32)
        self._dis = cv2.DISOpticalFlow.create(FLOW_PRESET)

    def look(
        self,
        play_bgr: Picture,
        gray: Picture,
        earlier: Picture,
        expected_xy: Picture,
        size: float,
        around: Around | None = None,
    ) -> None:
        """Take in one field: ``gray`` (``field.prepare``) and an ``earlier`` field's grey, about 50 ms older.

        ``expected_xy``, ``size``: where the figure should be; left out of the background's fit.
        ``around``: (x0, y0, x1, y1), the only centres that will be scored; None for the whole field.
        """
        hidden = _hidden(play_bgr)
        motion, before = self._own_motion(gray, earlier, hidden, expected_xy, size)
        motion[hidden] = UNSEEN
        self._combine(_contrast(gray), _contrast(before), motion, hidden, self._needed(around))

    def __call__(self, poses: Picture) -> Picture:
        """Evidence of ``poses`` (N, 3: x, y, angle), larger is better."""
        angle = np.rint(poses[:, 2]).astype(int) % 360
        x = np.rint(np.clip(poses[:, :1], 0, HALF_W - 1) + self._dx[angle]).astype(np.int64)
        y = np.rint(np.clip(poses[:, 1:2], 0, HALF_H - 1) + self._dy[angle]).astype(np.int64)
        at = self._plane[angle] + (y + self._pad) * self._shape[1] + x + self._pad
        return self._maps.reshape(-1).take(at).mean(1)

    def _own_motion(
        self, gray: Picture, earlier: Picture, hidden: Mask, expected_xy: Picture, size: float
    ) -> tuple[Picture, Picture]:
        """(how much each pixel differs, ``UNSEEN`` if not known; ``earlier`` bent the way the background moved)."""
        flow = flow_between(self._dis, gray, earlier)
        field = bg_field(fit_background(flow, ~hidden, expected_xy, FIT_EXCLUDE * size))
        yy, xx = pixel_grid()
        source_x, source_y = xx + field[..., 0], yy + field[..., 1]
        moved = cv2.remap(earlier, source_x, source_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        difference = cv2.GaussianBlur(cv2.absdiff(gray, moved).astype(np.float32), (0, 0), 1.0)
        motion = np.minimum(difference / MOTION_SPAN, MOTION_CAP)
        inside = (
            (source_x > SOURCE_MARGIN)
            & (source_x < HALF_W - 1 - SOURCE_MARGIN)
            & (source_y > SOURCE_MARGIN)
            & (source_y < HALF_H - 1 - SOURCE_MARGIN)
        )
        motion[~inside] = UNSEEN
        return motion, moved

    def _needed(self, around: Around | None) -> Part:
        """The part of the field whose values poses centred ``around`` can read."""
        if around is None:
            return 0, 0, HALF_W, HALF_H
        x0, y0, x1, y1 = around
        return (
            max(0, int(x0) - self._pad),
            max(0, int(y0) - self._pad),
            min(HALF_W, int(x1) + self._pad + 1),
            min(HALF_H, int(y1) + self._pad + 1),
        )

    def _combine(self, now: Gradient, before: Gradient, motion: Picture, hidden: Mask, part: Part) -> None:
        """Fill ``part`` of every direction's map with the best of ``DISTANCES`` along it."""
        x0, y0, x1, y1 = part
        pad, reach = self._pad, int(np.ceil(max(DISTANCES)))
        inside = np.s_[y0:y1, x0:x1]
        wide = _Wide(motion, reach, part, MOTION_WEIGHT)
        unknown = motion < 0
        edges: list[_Wide] = []
        gained: list[_Wide] = []
        for k in range(DIRECTIONS // 2):  # the opposite direction has the same edges
            edge = _edge(now[0], now[1], hidden, k)
            edges.append(_Wide(edge, reach, part, EDGE_WEIGHT))
            gain = _gain(edge, _edge(before[0], before[1], unknown, k))
            gained.append(_Wide(gain, reach, part, NEW_EDGE_WEIGHT))
        shape = (y1 - y0, x1 - x0)
        total, best = np.empty(shape, np.float32), np.empty(shape, np.float32)
        for k in range(DIRECTIONS):
            facing = 2 * np.pi * k / DIRECTIONS
            steps = {(round(d * np.cos(facing)), round(d * np.sin(facing))) for d in DISTANCES}
            half = k % (DIRECTIONS // 2)
            wide.best_of(steps, HIDDEN_MOTION, total)
            cv2.add(total, edges[half].best_of(steps, HIDDEN_EDGE, best), total)
            cv2.add(total, gained[half].best_of(steps, HIDDEN_NEW, best), total)
            self._maps[k, pad : pad + HALF_H, pad : pad + HALF_W][inside] = total


class _Wide:
    """An image times ``weight``, cut to ``part`` and bordered by ``reach``, for looking a few pixels to any side."""

    def __init__(self, image: Picture, reach: int, part: Part, weight: float) -> None:
        x0, y0, x1, y1 = part
        left, top = min(reach, x0), min(reach, y0)
        right, bottom = min(reach, image.shape[1] - x1), min(reach, image.shape[0] - y1)
        cut = image[y0 - top : y1 + bottom, x0 - left : x1 + right] * np.float32(weight)
        borders = (reach - top, reach - bottom, reach - left, reach - right)
        self.image: Picture = cv2.copyMakeBorder(cut, *borders, cv2.BORDER_CONSTANT, value=UNSEEN)
        self.reach, self.weight, self.size = reach, weight, (y1 - y0, x1 - x0)

    def best_of(self, steps: set[tuple[int, int]], hidden: float, out: Picture) -> Picture:
        """The largest value at any of ``steps`` from each pixel, ``hidden`` (times the weight) if none is known."""
        (h, w), r = self.size, self.reach
        out.fill(UNSEEN)
        for dx, dy in steps:
            cv2.max(out, self.image[r + dy : r + dy + h, r + dx : r + dx + w], out)
        out[out < 0] = hidden * self.weight
        return out


def _edge(gx: Picture, gy: Picture, hidden: Mask, k: int) -> Picture:
    """Strength of edges that face direction ``k`` (``UNSEEN`` where hidden)."""
    facing = 2 * np.pi * k / DIRECTIONS
    along = cv2.addWeighted(gx, float(np.cos(facing)), gy, float(np.sin(facing)), 0.0)
    edge = np.minimum(np.abs(along), EDGE_CAP)
    edge[hidden] = UNSEEN
    return edge


def _gain(now: Picture, before: Picture) -> Picture:
    """What an edge has gained since the earlier field (``UNSEEN`` where either is not known)."""
    gained = np.maximum(now - before, 0.0)
    gained[(now < 0) | (before < 0)] = UNSEEN
    return gained


def _contrast(gray: Picture) -> Gradient:
    """Gradient (x, y) relative to the local level."""
    soft = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 0.8)
    gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1)
    level = cv2.boxFilter(cv2.magnitude(gx, gy), -1, (EDGE_WINDOW, EDGE_WINDOW)) + EDGE_FLOOR
    return gx / level, gy / level


def _hidden(play_bgr: Picture) -> Mask:
    """Pixels where the figure's outline cannot be seen: our crosshair and the countdown's blue glow."""
    hidden = np.zeros((HALF_H, HALF_W), np.uint8)
    disc = cursor_disc(play_bgr)
    if disc is not None:
        cover_crosshair(hidden, disc, CROSSHAIR_PAD)
    b, g, r = cv2.split(cv2.resize(play_bgr, (HALF_W, HALF_H), interpolation=cv2.INTER_AREA))
    glow = (cv2.subtract(b, r) > TEXT_GLOW_TINT) & (b >= g) & (b > TEXT_GLOW_V)
    if glow.any():
        hidden |= grown(glow.astype(np.uint8), TEXT_GROW)
    return hidden > 0
