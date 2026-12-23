"""Find the target while it waits, white and still, through the countdown.

The target is the only solid-white blob that stays put; the countdown digits and START are
white too, but inside a blue glow, and they change. The lock is the blob's centre and its mask
(the shape the trackers follow), made whole where our own crosshair or a thin joint breaks it.

The standby window ("will start in N sec") carries the same title and a solid-white example
shape: never lock on it (``is_standby``).

A target can sit right under the countdown (another machine, 2026-12-21: a thin 'X' of 935 px at
play-area (334, 177), its centre 3 px inside ``COUNTDOWN_BAND``). The digits' glow hid part of it
in turn: it was a blob of 550-675 px just outside the band, then whole and inside it, then in
pieces, and never one still candidate for ``LOCK_STILL_S``. No lock, so no tracking, and the
round was lost. So there is a second, slower way to a lock: a blob inside the band counts when it
has next to none of the countdown's glow around it (that target 0.00-0.03, digits and START
0.41-0.98), and a blob that is part of the one a track holds, or holds it, is the same blob.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from .cursor import cursor_disc
from .field import COUNTDOWN_BAND, Mask, Picture, Point, grown

# The game window (UIWindow8.img/figureTrackingLieDetector/game/backgrnd, 768x599) and
# its play area (game/cover: origin (-5,-25), 758x508), in window px.
PLAY_RECT = (5, 25, 763, 533)
# The target is pure white (255); light relief cells reach ~230. Real shapes at 1:1: a thin
# 'T' of 769 px (Maple 12-02), a tag of 11.6k px (Maple 12-01).
LOCK_V_MIN, LOCK_S_MAX = 245, 35
LOCK_AREA = (400, 30000)
LOCK_STILL_PX = 6  # a candidate counts as the same blob within this
LOCK_STILL_S = 0.8  # and must stay put this long (the digit changes meanwhile)
LOCK_STILL_FRAMES = 3
LOCK_FORGET_S = 0.4  # a candidate unseen this long is dropped
LOCK_AREA_RATIO = (0.7, 1.4)  # ... and keeps its area within this
# A countdown digit / START sits in a blue glow: bright and blue-dominant on most of the ring around
# the blob (digits 0.55-0.99 of it, targets 0.00-0.01 on nine recorded rounds). Saturation alone will
# not do: the easy mode's sand is saturated too, but not blue.
GLOW_RING_PX = 6
GLOW_TINT_MIN, GLOW_V_MIN = 24, 170
GLOW_SHARE_MAX = 0.25
JOIN_PX = 6  # white pieces this close are one target (a thin 'T' has a grey joint)
JOIN_MAX_AREA = 3.0  # ... unless the piece is more than this x the locked blob
THIN_DEPTH = 8.0  # a shape no deeper than this is strokes: no fill under the crosshair
# The countdown text's glow can hide part of the still target for a few frames (Maple 12-02: the 'T'
# was 662-700 px under START and 769 px just before; tracked from the clipped shape it slipped after
# START in 6 of 8 runs, from the whole one in none). So the lock takes the most complete recent mask
# that still contains the current one.
WHOLE_CONTAINS = 0.97  # share of the current mask an earlier one must cover
WHOLE_GAIN = (1.03, 1.25)  # ... and it must be this much larger, but not more (a letter joined on)
WHOLE_WINDOW_S = 1.5  # how far back the masks are kept
BAND_GLOW_MAX = 0.10  # inside the band: more glow than this around a blob is countdown text
SAME_BLOB_SHARE = 0.90  # of the smaller blob's pixels that lie in the larger one
BRIDGE_WAIT_S = 0.5  # the first way gets this long to lock once the second could
STANDBY_MIN = 0.95  # its sprite scores 1.0 on the standby window and <= 0.81 on the game window
STANDBY_PAD = 3

Blob = tuple[float, float, int, int]  # x, y, area, label
SizedBlob = tuple[float, float, int, int, float, bool]  # ... and glow, in_band


@dataclass
class _Track:
    """The first way's candidate: a blob that stays near one place."""

    x: float
    y: float
    area: int
    first: float
    last: float
    frames: int
    pixels: Picture  # this frame's mask, as flat pixel indices


@dataclass
class _Bridge:
    """The second way's candidate: a blob followed by its pixels."""

    first: float
    last: float
    frames: int
    whole: Picture  # the largest mask it showed
    ready: float | None = None  # when it had stayed long enough


def white_blobs(play_bgr: Picture) -> tuple[list[Blob], Picture, Picture]:
    """(candidates largest first, label image, white mask) of one play-area frame.

    A candidate is a solid-white blob that could be the target: not a glowing countdown digit /
    START (blue ring), not inside ``COUNTDOWN_BAND``.
    """
    blobs, labels, white = sized_blobs(play_bgr)
    return [blob[:4] for blob in blobs if _candidate(blob)], labels, white


def sized_blobs(play_bgr: Picture) -> tuple[list[SizedBlob], Picture, Picture]:
    """(white blobs of a target's size, largest first, label image, white mask).

    A blob is (x, y, area, label, glow, in_band). glow: the share of the ring around it that is the
    countdown text's glow; in_band: its centre lies in ``COUNTDOWN_BAND``.
    """
    hsv = cv2.cvtColor(play_bgr, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] >= LOCK_V_MIN) & (hsv[..., 1] <= LOCK_S_MAX)).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(white, connectivity=8)
    glow = blue_glow(play_bgr)
    ring_kernel = np.ones((GLOW_RING_PX * 2 + 1,) * 2, np.uint8)
    found: list[SizedBlob] = []
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if not LOCK_AREA[0] <= area <= LOCK_AREA[1]:
            continue
        x, y = float(centroids[label][0]), float(centroids[label][1])
        ring = (cv2.dilate((labels == label).astype(np.uint8), ring_kernel) & (white == 0)).astype(bool)
        share = float(glow[ring].mean()) if ring.any() else 0.0
        found.append((x, y, area, label, share, in_countdown_band(x, y)))
    return sorted(found, key=lambda blob: -blob[2]), labels, white


def _candidate(blob: SizedBlob) -> bool:
    """The first way's rule: outside the countdown band, and not a digit / START in its glow."""
    return not blob[5] and blob[4] <= GLOW_SHARE_MAX


def _bridged_candidate(blob: SizedBlob) -> bool:
    """The second way's rule: inside the band too, if next to none of the countdown's glow is around it."""
    return blob[4] <= (BAND_GLOW_MAX if blob[5] else GLOW_SHARE_MAX)


def blue_glow(play_bgr: Picture) -> Mask:
    """Pixels of the countdown text's glow: tinted, bright and blue-dominant."""
    b, g, r = (play_bgr[..., k].astype(np.int16) for k in range(3))
    tint = np.maximum(np.maximum(np.abs(b - r), np.abs(g - r)), np.abs(b - g))
    return (tint > GLOW_TINT_MIN) & (play_bgr.max(axis=2) > GLOW_V_MIN) & (b >= g) & (b > r)


def in_countdown_band(x: float, y: float) -> bool:
    """True for a point where the countdown digits and START are drawn."""
    x0, y0, x1, y1 = COUNTDOWN_BAND
    return x0 <= x <= x1 and y0 <= y <= y1


def find_lock(play_bgr: Picture) -> Point | None:
    """Centre (x, y) of the most likely target in one countdown frame, or None (see ``LockFinder``)."""
    found = white_blobs(play_bgr)[0]
    return (found[0][0], found[0][1]) if found else None


def most_complete(current: Picture, earlier: Sequence[Picture]) -> Picture:
    """The largest mask of ``earlier`` that contains ``current`` and is within ``WHOLE_GAIN`` of its size.

    ``current`` itself if there is none. Masks are sorted arrays of flat pixel indices
    (``np.flatnonzero``).
    """
    best = current
    smallest, largest = WHOLE_GAIN[0] * len(current), WHOLE_GAIN[1] * len(current)
    for pixels in earlier:
        if len(pixels) <= len(best) or not smallest <= len(pixels) <= largest:
            continue
        if len(np.intersect1d(pixels, current, assume_unique=True)) >= WHOLE_CONTAINS * len(current):
            best = pixels
    return best


def repair_lock(blob: Mask, white: Picture, disc: tuple[float, float, float] | None) -> Mask:
    """The locked blob made whole (bool play-area mask).

    White pieces a few px away are part of it (a thin shape's joint), and so is what the crosshair
    hides of it (inside the blob's convex hull; not for thin strokes). ``disc``: ``cursor_disc`` of
    the frame, or None.
    """
    near = grown(blob.astype(np.uint8), JOIN_PX)
    cover = np.zeros(blob.shape, np.uint8)
    if disc is not None:
        cv2.circle(cover, (round(disc[0]), round(disc[1])), int(np.ceil(disc[2])), 1, -1)
        if not (cover & near).any():
            cover[:] = 0  # the crosshair is somewhere else
    _, labels, stats, _ = cv2.connectedComponentsWithStats(white)
    mask = blob.copy()
    limit = JOIN_MAX_AREA * blob.sum()
    for label in np.unique(labels[(near | cover) > 0]):  # also inside the countdown band: a 'T' beside
        if label == 0 or stats[label, cv2.CC_STAT_AREA] > limit:  # the digits reaches into it
            continue
        mask |= labels == label
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    if cover.any() and float(depth.max()) > THIN_DEPTH:
        ys, xs = np.nonzero(mask)
        hull = np.zeros(blob.shape, np.uint8)
        cv2.fillConvexPoly(hull, cv2.convexHull(np.stack([xs, ys], 1).astype(np.int32)), 1)
        mask |= (hull & cover) > 0
    return mask


class LockFinder:
    """The target: a white blob that stays put through the countdown (the digit changes meanwhile).

    Feed countdown play-area crops in time order; ``update`` returns the lock (x, y) once one
    candidate has stayed within ``LOCK_STILL_PX`` for ``LOCK_STILL_S`` over ``LOCK_STILL_FRAMES``
    frames (the largest such), else None. ``mask`` then holds its shape (bool, play px; the most
    complete one seen lately that contains it), and the lock is that mask's centre.

    The second way (``bridged`` is then True): a blob the countdown's glow hides in part, or one
    inside the countdown band, is followed as one blob by its pixels (the part lies in the whole).
    Once it has stayed for ``LOCK_STILL_S`` and the first way has not locked ``BRIDGE_WAIT_S`` later,
    it is the lock, with the largest shape it showed. Every round the first way locks is locked by
    it, exactly as before.
    """

    def __init__(self) -> None:
        self._tracks: list[_Track] = []
        self._seen: list[tuple[float, Picture]] = []  # (t, mask) of every candidate, last WHOLE_WINDOW_S
        self._bridges: list[_Bridge] = []
        self.mask: Mask | None = None
        self.bridged = False

    def update(self, play_bgr: Picture, t: float) -> Point | None:
        """The lock once a candidate has stayed still long enough, else None."""
        blobs, labels, white = sized_blobs(play_bgr)
        disc = cursor_disc(play_bgr)
        shapes = {
            blob[3]: np.flatnonzero(repair_lock(labels == blob[3], white, disc))
            for blob in blobs
            if _candidate(blob) or _bridged_candidate(blob)
        }
        shape = (white.shape[0], white.shape[1])
        lock = self._still_lock([blob[:4] for blob in blobs if _candidate(blob)], shapes, shape, t)
        late = self._bridged_shape([blob[3] for blob in blobs if _bridged_candidate(blob)], shapes, t)
        if lock is not None or late is None:
            return lock
        self.bridged = True
        return self._locked(late, shape)

    def _still_lock(
        self, found: Sequence[Blob], shapes: dict[int, Picture], shape: tuple[int, int], t: float
    ) -> Point | None:
        """The first way: a candidate that stayed within ``LOCK_STILL_PX`` for ``LOCK_STILL_S``."""
        self._seen = [entry for entry in self._seen if t - entry[0] <= WHOLE_WINDOW_S]
        for x, y, area, label in found:
            pixels = shapes[label]
            track = self._match(x, y, area)
            if track is None:
                self._tracks.append(_Track(x, y, area, first=t, last=t, frames=1, pixels=pixels))
                continue
            track.x, track.y, track.area, track.last, track.pixels = x, y, area, t, pixels
            track.frames += 1
        self._tracks = [track for track in self._tracks if t - track.last <= LOCK_FORGET_S]
        best = self._still_one(t)
        self._seen += [(t, track.pixels) for track in self._tracks if track.last == t]
        if best is None:
            return None
        whole = most_complete(best.pixels, [pixels for _, pixels in self._seen])
        return self._locked(whole, shape)

    def _bridged_shape(self, labels: Sequence[int], shapes: dict[int, Picture], t: float) -> Picture | None:
        """The second way: the shape of a blob followed by its pixels, once the first way has had its time."""
        for label in labels:
            pixels = shapes[label]
            track = self._same_blob(pixels)
            if track is None:
                self._bridges.append(_Bridge(first=t, last=t, frames=1, whole=pixels))
                continue
            track.last, track.frames = t, track.frames + 1
            if len(pixels) > len(track.whole):
                track.whole = pixels
        self._bridges = [track for track in self._bridges if t - track.last <= LOCK_FORGET_S]
        for track in self._bridges:
            stayed = track.frames >= LOCK_STILL_FRAMES and track.last - track.first >= LOCK_STILL_S
            if stayed and track.ready is None:
                track.ready = t
        due = [
            track
            for track in self._bridges
            if track.ready is not None and t - track.ready >= BRIDGE_WAIT_S and track.last == t
        ]
        if not due:
            return None
        return max(due, key=lambda track: len(track.whole)).whole

    def _same_blob(self, pixels: Picture) -> _Bridge | None:
        """The second way's track whose largest shape holds ``pixels``, or is held by it, else None."""
        for track in self._bridges:
            small, large = sorted((pixels, track.whole), key=len)
            if len(np.intersect1d(small, large, assume_unique=True)) >= SAME_BLOB_SHARE * len(small):
                return track
        return None

    def _locked(self, pixels: Picture, shape: tuple[int, int]) -> Point:
        """Keep ``pixels`` (flat indices) as the lock's mask; its centre."""
        self.mask = np.zeros(shape, bool)
        self.mask.flat[pixels] = True
        ys, xs = np.nonzero(self.mask)
        return float(xs.mean()), float(ys.mean())

    def _still_one(self, t: float) -> _Track | None:
        """The largest candidate that has stayed still long enough and is in this frame, else None."""
        still = [
            track
            for track in self._tracks
            if track.frames >= LOCK_STILL_FRAMES and track.last - track.first >= LOCK_STILL_S
        ]
        if not still:
            return None
        best = max(still, key=lambda track: track.area)
        return best if best.last == t else None  # not in this frame: its shape is not known

    def _match(self, x: float, y: float, area: int) -> _Track | None:
        for track in self._tracks:
            near = abs(track.x - x) <= LOCK_STILL_PX and abs(track.y - y) <= LOCK_STILL_PX
            if near and LOCK_AREA_RATIO[0] <= area / max(track.area, 1) <= LOCK_AREA_RATIO[1]:
                return track
        return None


def is_standby(frame: Picture, rect: tuple[int, int, int, int] | None, sprite: Picture | None) -> bool:
    """True if the window at ``rect`` (x, y, w, h) is the standby window, not the game.

    ``sprite`` is the standby window's own (BGRA), given by the caller; without it nothing is standby.
    """
    if sprite is None or rect is None:
        return False
    x, y = rect[0], rect[1]
    h, w = sprite.shape[:2]
    pad = STANDBY_PAD
    region = frame[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad]
    if region.shape[0] < h or region.shape[1] < w:
        return False
    mask = cv2.merge([sprite[..., 3]] * 3)
    score = cv2.matchTemplate(region, np.ascontiguousarray(sprite[..., :3]), cv2.TM_CCORR_NORMED, mask=mask)
    score[~np.isfinite(score)] = 0
    return float(score.max()) >= STANDBY_MIN
