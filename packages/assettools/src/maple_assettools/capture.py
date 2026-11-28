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

HTTP_TIMEOUT_SEC = 10
SCREENSHOT_QUALITY = 90
# mean absolute grey-level difference (0..255) on a downscaled frame that counts
# as "a different screen"; farming animation alone stays well below this
MIN_SCENE_DIFF = 12.0
_THUMB = (160, 90)
# Bot states with no game window: the status server's capture then falls back to
# the desktop (e.g. the bot GUI, with its settings), which must never be saved.
NO_GAME_STATES = frozenset({"client closed", "client patching", "launching"})


def has_game_window(state: str) -> bool:
    """False for bot states in which /screenshot would show the desktop, not the game."""
    return state.strip().lower() not in NO_GAME_STATES


@dataclass
class FrameSampler:
    """Decides which polled frames are worth keeping."""

    min_diff: float = MIN_SCENE_DIFF
    _last_state: str | None = None
    _last_thumb: np.ndarray | None = field(default=None, repr=False)

    def keep(self, state: str, frame: np.ndarray) -> bool:
        """True for the first frame, a new bot state, or a clearly different screen."""
        thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), _THUMB, interpolation=cv2.INTER_AREA)
        changed_state = state != self._last_state
        changed_scene = self._last_thumb is None or float(cv2.absdiff(thumb, self._last_thumb).mean()) >= self.min_diff
        if not (changed_state or changed_scene):
            return False
        self._last_state = state
        self._last_thumb = thumb
        return True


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
) -> list[Path]:
    """Poll for SECONDS, saving kept frames into OUT_DIR. Returns the saved paths."""
    sampler = sampler or FrameSampler()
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
        if frame is not None and has_game_window(state) and sampler.keep(state, frame):
            path = out_dir / frame_name(tag, state, datetime.now(UTC))
            cv2.imwrite(str(path), frame)
            saved.append(path)
        sleep(interval)
    return saved
