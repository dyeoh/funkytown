"""The target's look, a grey patch that is followed for a while after its white has gone. Units: half px."""

from __future__ import annotations

import cv2
import numpy as np

from .field import Picture, Point

TMPL_MIN = 0.55  # normalised correlation below which the look is not used
TMPL_RATE = 0.3  # its update per field
TMPL_PAD = 1.15  # x the target's size: its side


class Appearance:
    """The look of a target of ``size``, learned where it was last seen."""

    def __init__(self, size: float) -> None:
        self._half = round(TMPL_PAD * size / 2)
        self.look: Picture | None = None  # float32

    def forget(self) -> None:
        """Start over with the next patch."""
        self.look = None

    def match(self, gray: Picture, near: Picture, gate_r: float) -> Point | None:
        """Best normalised-correlation match of the look within ``gate_r`` of ``near`` (its centre), or None."""
        if self.look is None:
            return None
        half = self.look.shape[0] // 2
        h, w = gray.shape
        reach = int(np.ceil(gate_r)) + half
        x0, y0 = max(0, int(near[0]) - reach), max(0, int(near[1]) - reach)
        x1, y1 = min(w, int(near[0]) + reach + 1), min(h, int(near[1]) + reach + 1)
        if x1 - x0 <= self.look.shape[1] or y1 - y0 <= self.look.shape[0]:
            return None
        ncc = cv2.matchTemplate(gray[y0:y1, x0:x1].astype(np.float32), self.look, cv2.TM_CCOEFF_NORMED)
        _, best, _, (bx, by) = cv2.minMaxLoc(ncc)
        if best < TMPL_MIN:
            return None
        return float(x0 + bx + half), float(y0 + by + half)

    def learn(self, gray: Picture, at: Picture, *, update: bool) -> None:
        """Take the patch at ``at``: as the look when there is none yet, else mixed in when ``update``."""
        patch = self._patch(gray, at[0], at[1])
        if patch is None:
            return
        if self.look is None or self.look.shape != patch.shape:
            self.look = patch
        elif update:
            self.look = (1 - TMPL_RATE) * self.look + TMPL_RATE * patch

    def _patch(self, gray: Picture, cx: float, cy: float) -> Picture | None:
        half = self._half
        x0, y0 = round(cx) - half, round(cy) - half
        h, w = gray.shape
        if x0 < 0 or y0 < 0 or x0 + 2 * half + 1 > w or y0 + 2 * half + 1 > h:
            return None
        return gray[y0 : y0 + 2 * half + 1, x0 : x0 + 2 * half + 1].astype(np.float32)
