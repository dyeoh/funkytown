"""Collect live frames from a running legacy bot for verify-live (P1).

Polls the bot's read-only status server (``/status`` and ``/screenshot``) and
keeps a frame whenever the bot state changes or the screen changes enough, so
an unattended session gathers the screens the catalog still lacks (PIN pad,
cash shop, storage, union...) without hundreds of near-identical frames.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from maple_core import timing

from .privacy import PinDialogGuard, has_game_window, state_is_private

__all__ = ["FrameSampler", "capture", "frame_name", "has_game_window", "may_save"]

HTTP_TIMEOUT_SEC = 10
SCREENSHOT_QUALITY = 90
# mean absolute grey-level difference (0..255) on a downscaled frame that counts
# as "a different screen"; farming animation alone stays well below this
MIN_SCENE_DIFF = 12.0
# within one bot state, keep at most one frame per this many seconds
MIN_STATE_GAP_SEC = 10.0
_THUMB = (160, 90)


def may_save(state: str, *, include_pin: bool = False) -> bool:
    """Whether a frame from STATE may be written to disk at all (see ``privacy``)."""
    return not state_is_private(state, include_login=include_pin)


@dataclass
class FrameSampler:
    """Decides which polled frames are worth keeping.

    A new bot state is always kept. Within one state a frame needs a clearly
    different screen AND at least ``min_gap`` seconds since the last kept one,
    so a busy field (farming, Ardentmill) doesn't flood the frame set.
    """

    min_diff: float = MIN_SCENE_DIFF
    min_gap: float = MIN_STATE_GAP_SEC
    _last_state: str | None = None
    _last_thumb: np.ndarray | None = field(default=None, repr=False)
    _last_kept_at: float = float("-inf")

    def keep(self, state: str, frame: np.ndarray, now: float = 0.0) -> bool:
        """True for the first frame, a new bot state, or a different screen after ``min_gap``."""
        thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), _THUMB, interpolation=cv2.INTER_AREA)
        if state == self._last_state:
            if now - self._last_kept_at < self.min_gap:
                return False
            if self._last_thumb is not None and float(cv2.absdiff(thumb, self._last_thumb).mean()) < self.min_diff:
                return False
        self._last_state = state
        self._last_thumb = thumb
        self._last_kept_at = now
        return True


def _keep(
    state: str, frame: np.ndarray, guard: PinDialogGuard, sampler: FrameSampler, now: float, *, include_pin: bool
) -> bool:
    if not may_save(state, include_pin=include_pin) or guard.shows_pin_dialog(frame):
        return False
    return sampler.keep(state, frame, now)


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SEC) as response:
        return response.read()


def fetch_state(base_url: str) -> str:
    """Current bot state string from ``/status`` ("unknown" if absent)."""
    data = json.loads(_get(f"{base_url}/status"))
    return str(data.get("state", "unknown"))


def fetch_frame(base_url: str) -> np.ndarray | None:
    """Current game frame from ``/screenshot`` as BGR, or None if undecodable."""
    raw = np.frombuffer(_get(f"{base_url}/screenshot?quality={SCREENSHOT_QUALITY}"), np.uint8)
    return cv2.imdecode(raw, cv2.IMREAD_COLOR)


def frame_name(tag: str, state: str, when: datetime) -> str:
    """File-system safe name: <tag>_<state>_<UTC time>.jpg."""
    slug = re.sub(r"[^a-z0-9]+", "-", state.lower()).strip("-") or "unknown"
    return f"{tag}_{slug}_{when:%Y%m%dT%H%M%S}.jpg"


def capture(
    base_url: str,
    out_dir: Path,
    tag: str,
    seconds: float,
    interval: float,
    *,
    sampler: FrameSampler | None = None,
    fetch: Callable[[str], tuple[str, np.ndarray | None]] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = timing.sleep,
    include_pin: bool = False,
    guard: PinDialogGuard | None = None,
) -> list[Path]:
    """Poll for SECONDS, saving kept frames into OUT_DIR. Returns the saved paths.

    Frames showing the 2nd-password dialog are skipped unless INCLUDE_PIN.
    """
    sampler = sampler or FrameSampler()
    guard = guard or (PinDialogGuard(None) if include_pin else PinDialogGuard.load())
    fetch = fetch or (lambda url: (fetch_state(url), fetch_frame(url)))
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    deadline = clock() + seconds
    while clock() < deadline:
        try:
            state, frame = fetch(base_url)
        except OSError:  # bot restarting / VM rebooting: keep polling until the deadline
            sleep(interval)
            continue
        if frame is not None and _keep(state, frame, guard, sampler, clock(), include_pin=include_pin):
            path = out_dir / frame_name(tag, state, datetime.now(UTC))
            cv2.imwrite(str(path), frame)
            saved.append(path)
        sleep(interval)
    return saved
