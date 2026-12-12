"""Figure-tracking Lie Detector: find the target while it waits, white and still, through the countdown.

The target is the only solid-white blob that stays put; the countdown digits
and START are white too, but inside a blue glow, and they change. The lock is
the blob's centre and its mask (the shape the tracker follows), made whole
where our own crosshair or a thin joint breaks it.

The standby window ("will start in N sec") carries the same title and a
solid-white example shape: never lock on it.
"""

from __future__ import annotations

import cv2
import numpy as np

from src.detection.figure.cursor import cursor_disc

# The game window (UIWindow8.img/figureTrackingLieDetector/game/backgrnd, 768x599) and
# its play area (game/cover: origin (-5,-25), 758x508), in window px.
PLAY_RECT = (5, 25, 763, 533)
# The target is pure white (255); light relief cells reach ~230. Real shapes at 1:1: a thin
# 'T' of 769 px (Maple 12-02), a tag of 11.6k px (Maple 12-01).
LOCK_V_MIN, LOCK_S_MAX = 245, 35
LOCK_AREA = (400, 30000)
# The countdown digits and START are drawn in this band (play-area px, x0, y0, x1, y1):
# never the target, however white.
COUNTDOWN_BAND = (250, 70, 510, 180)
LOCK_STILL_PX = 6                    # a candidate counts as the same blob within this
LOCK_STILL_S = 0.8                   # and must stay put this long (the digit changes meanwhile)
LOCK_STILL_FRAMES = 3
LOCK_FORGET_S = 0.4                  # a candidate unseen this long is dropped
LOCK_AREA_RATIO = (0.7, 1.4)         # ... and keeps its area within this
# A countdown digit / START sits in a blue glow: bright and blue-dominant on most of the ring around
# the blob (digits 0.55-0.99 of it, targets 0.00-0.01 on nine recorded rounds). Saturation alone will
# not do: the easy mode's sand is saturated too, but not blue.
GLOW_RING_PX = 6
GLOW_TINT_MIN, GLOW_V_MIN = 24, 170
GLOW_SHARE_MAX = 0.25
JOIN_PX = 6                          # white pieces this close are one target (a thin 'T' has a grey joint)
JOIN_MAX_AREA = 3.0                  # ... unless the piece is more than this x the locked blob
THIN_DEPTH = 8.0                     # a shape no deeper than this is strokes: no fill under the crosshair
# The countdown text's glow can hide part of the still target for a few frames (Maple 12-02: the 'T'
# was 662-700 px under START and 769 px just before; tracked from the clipped shape it slipped after
# START in 6 of 8 runs, from the whole one in none). So the lock takes the most complete recent mask
# that still contains the current one.
WHOLE_CONTAINS = 0.97                # share of the current mask an earlier one must cover
WHOLE_GAIN = (1.03, 1.25)            # ... and it must be this much larger, but not more (a letter joined on)
WHOLE_WINDOW_S = 1.5                 # how far back the masks are kept
# Its sprite scores 1.0 on the standby window and <= 0.81 on the game window.
STANDBY_SPRITE = 'assets/game/ui.figure.standby.png'
STANDBY_MIN = 0.95
STANDBY_PAD = 3
_STANDBY = cv2.imread(STANDBY_SPRITE, cv2.IMREAD_UNCHANGED)


def white_blobs(play_bgr):
    """(candidates [(x, y, area, label)] largest first, label image, white mask) of one play-area frame.

    A candidate is a solid-white blob that could be the target: not a glowing
    countdown digit / START (blue ring), not inside COUNTDOWN_BAND.
    """
    hsv = cv2.cvtColor(play_bgr, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] >= LOCK_V_MIN) & (hsv[..., 1] <= LOCK_S_MAX)).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(white, connectivity=8)
    glow = _blue_glow(play_bgr)
    ring_kernel = np.ones((GLOW_RING_PX * 2 + 1,) * 2, np.uint8)
    found = []
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if not LOCK_AREA[0] <= area <= LOCK_AREA[1]:
            continue
        x, y = float(centroids[label][0]), float(centroids[label][1])
        if _in_countdown_band(x, y):
            continue
        ring = (cv2.dilate((labels == label).astype(np.uint8), ring_kernel) & (white == 0)).astype(bool)
        if ring.any() and float(glow[ring].mean()) > GLOW_SHARE_MAX:
            continue  # a countdown digit / START in its glow
        found.append((x, y, area, label))
    return sorted(found, key=lambda c: -c[2]), labels, white


def _blue_glow(play_bgr):
    """Pixels of the countdown text's glow: tinted, bright and blue-dominant (bool)."""
    b, g, r = (play_bgr[..., k].astype(np.int16) for k in range(3))
    tint = np.maximum(np.maximum(np.abs(b - r), np.abs(g - r)), np.abs(b - g))
    return (tint > GLOW_TINT_MIN) & (play_bgr.max(axis=2) > GLOW_V_MIN) & (b >= g) & (b > r)


def find_lock(play_bgr):
    """Centre (x, y) of the most likely target in one countdown frame, or None (see LockFinder)."""
    found = white_blobs(play_bgr)[0]
    return (found[0][0], found[0][1]) if found else None


def most_complete(current, earlier):
    """The largest mask of ``earlier`` that contains ``current`` and is within WHOLE_GAIN of its size.

    ``current`` itself if there is none. Masks are sorted arrays of flat pixel
    indices (np.flatnonzero).
    """
    best = current
    smallest, largest = WHOLE_GAIN[0] * len(current), WHOLE_GAIN[1] * len(current)
    for pixels in earlier:
        if len(pixels) <= len(best) or not smallest <= len(pixels) <= largest:
            continue
        if len(np.intersect1d(pixels, current, assume_unique=True)) >= WHOLE_CONTAINS * len(current):
            best = pixels
    return best


def _in_countdown_band(x, y):
    x0, y0, x1, y1 = COUNTDOWN_BAND
    return x0 <= x <= x1 and y0 <= y <= y1


def repair_lock(blob, white, disc):
    """The locked blob made whole (bool play-area mask).

    White pieces a few px away are part of it (a thin shape's joint), and so
    is what the crosshair hides of it (inside the blob's convex hull; not for
    thin strokes). disc: cursor_disc of the frame, or None.
    """
    near = cv2.dilate(blob.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=JOIN_PX)
    cover = np.zeros_like(near)
    if disc is not None:
        cv2.circle(cover, (int(round(disc[0])), int(round(disc[1]))), int(np.ceil(disc[2])), 1, -1)
        if not (cover & near).any():
            cover[:] = 0                                         # the crosshair is somewhere else
    _, labels, stats, _ = cv2.connectedComponentsWithStats(white)
    mask = blob.copy()
    limit = JOIN_MAX_AREA * blob.sum()
    for label in np.unique(labels[(near | cover) > 0]):         # also inside the countdown band: a 'T' beside
        if label == 0 or stats[label, cv2.CC_STAT_AREA] > limit:   # the digits reaches into it
            continue
        mask |= labels == label
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    if cover.any() and float(depth.max()) > THIN_DEPTH:
        ys, xs = np.nonzero(mask)
        hull = np.zeros_like(near)
        cv2.fillConvexPoly(hull, cv2.convexHull(np.stack([xs, ys], 1).astype(np.int32)), 1)
        mask |= (hull & cover) > 0
    return mask


class LockFinder:
    """The target: a white blob that stays put through the countdown (the digit changes meanwhile).

    Feed countdown play-area crops in time order; ``update`` returns the lock
    (x, y) once one candidate has stayed within LOCK_STILL_PX for LOCK_STILL_S
    over LOCK_STILL_FRAMES frames (the largest such), else None. ``mask`` then
    holds its shape (bool, play px; the most complete one seen lately that
    contains it), and the lock is that mask's centre.
    """

    def __init__(self):
        self._tracks = []   # dicts: x, y, area, first, last, frames, pixels (this frame's mask)
        self._seen = []     # (t, mask as flat pixel indices) of every candidate, last WHOLE_WINDOW_S
        self.mask = None

    def update(self, play_bgr, t):
        """The lock once a candidate has stayed still long enough, else None."""
        found, labels, white = white_blobs(play_bgr)
        disc = cursor_disc(play_bgr)
        self._seen = [entry for entry in self._seen if t - entry[0] <= WHOLE_WINDOW_S]
        for x, y, area, label in found:
            pixels = np.flatnonzero(repair_lock(labels == label, white, disc))
            track = self._match(x, y, area)
            if track is None:
                track = {'x': x, 'y': y, 'area': area, 'first': t, 'frames': 0}
                self._tracks.append(track)
            track.update(x=x, y=y, area=area, last=t, frames=track['frames'] + 1, pixels=pixels)
        self._tracks = [tr for tr in self._tracks if t - tr['last'] <= LOCK_FORGET_S]
        best = self._still_one(t)
        self._seen += [(t, tr['pixels']) for tr in self._tracks if tr['last'] == t]
        if best is None:
            return None
        whole = most_complete(best['pixels'], [pixels for _, pixels in self._seen])
        self.mask = np.zeros(white.shape, bool)
        self.mask.flat[whole] = True
        ys, xs = np.nonzero(self.mask)
        return float(xs.mean()), float(ys.mean())

    def _still_one(self, t):
        """The largest candidate that has stayed still long enough and is in this frame, else None."""
        still = [tr for tr in self._tracks
                 if tr['frames'] >= LOCK_STILL_FRAMES and tr['last'] - tr['first'] >= LOCK_STILL_S]
        if not still:
            return None
        best = max(still, key=lambda tr: tr['area'])
        return best if best['last'] == t else None               # not in this frame: its shape is not known

    def _match(self, x, y, area):
        for track in self._tracks:
            near = abs(track['x'] - x) <= LOCK_STILL_PX and abs(track['y'] - y) <= LOCK_STILL_PX
            if near and LOCK_AREA_RATIO[0] <= area / max(track['area'], 1) <= LOCK_AREA_RATIO[1]:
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
