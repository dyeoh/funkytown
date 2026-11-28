"""Record a bot's game screen to hourly AVI files (debugging and review).

Polls the bot's read-only status server (``/status`` + ``/screenshot``) at a
fixed rate and appends each frame, stamped with time and bot state, to
``<out>/<tag>/<tag>_<YYYYmmdd_HH>00.avi``. Files older than ``keep_hours`` are
deleted. Frames that must not be kept (desktop, login screens, the
2nd-password dialog; see ``privacy``) are replaced by a dark PRIVATE frame and
an unreachable bot by an OFFLINE frame, so the timeline stays continuous.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from maple_core import timing

from .capture import fetch_frame, fetch_state
from .privacy import PinDialogGuard, state_is_private

FRAME_SIZE = (1366, 768)  # reference client; other sizes are scaled to it
FOURCC = "XVID"  # in AVI: a file cut off by a crash still plays up to its last frame
EXT = ".avi"
DEFAULT_FPS = 2.0
DEFAULT_KEEP_HOURS = 48.0
_PLACEHOLDER_GREY = 24
_TEXT_SCALE = 0.6
_TEXT_ORIGIN = (10, 22)
_BIG_TEXT_SCALE = 1.4

Fetch = Callable[[str], tuple[str, np.ndarray | None]]


def segment_path(out_dir: Path, tag: str, when: datetime) -> Path:
    """The hourly file a frame taken at WHEN belongs to."""
    return out_dir / tag / f"{tag}_{when:%Y%m%d_%H}00{EXT}"


def placeholder(label: str) -> np.ndarray:
    """A dark frame with LABEL in the middle (PRIVATE / OFFLINE)."""
    frame = np.full((FRAME_SIZE[1], FRAME_SIZE[0], 3), _PLACEHOLDER_GREY, np.uint8)
    (w, h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, _BIG_TEXT_SCALE, 2)
    origin = ((FRAME_SIZE[0] - w) // 2, (FRAME_SIZE[1] + h) // 2)
    cv2.putText(frame, label, origin, cv2.FONT_HERSHEY_SIMPLEX, _BIG_TEXT_SCALE, (200, 200, 200), 2)
    return frame


def stamp(frame: np.ndarray, when: datetime, state: str) -> np.ndarray:
    """Frame at FRAME_SIZE with '<time>  <state>' in the top-left corner."""
    if (frame.shape[1], frame.shape[0]) != FRAME_SIZE:
        frame = cv2.resize(frame, FRAME_SIZE, interpolation=cv2.INTER_AREA)
    else:
        frame = frame.copy()
    text = f"{when:%Y-%m-%d %H:%M:%S}  {state}"
    cv2.putText(frame, text, _TEXT_ORIGIN, cv2.FONT_HERSHEY_SIMPLEX, _TEXT_SCALE, (0, 0, 0), 4)
    cv2.putText(frame, text, _TEXT_ORIGIN, cv2.FONT_HERSHEY_SIMPLEX, _TEXT_SCALE, (255, 255, 255), 1)
    return frame


def safe_frame(state: str, frame: np.ndarray | None, guard: PinDialogGuard) -> np.ndarray:
    """The frame to record for this poll: the game, or a PRIVATE/OFFLINE stand-in."""
    if frame is None:
        return placeholder("OFFLINE")
    if state_is_private(state) or guard.shows_pin_dialog(frame):
        return placeholder("PRIVATE")
    return frame


def prune(out_dir: Path, tag: str, now: datetime, keep_hours: float) -> list[Path]:
    """Delete this tag's segments that ended more than KEEP_HOURS ago."""
    cutoff = now - timedelta(hours=keep_hours)
    removed: list[Path] = []
    for path in sorted((out_dir / tag).glob(f"{tag}_*{EXT}")):
        started = _segment_start(path, tag)
        if started is not None and started + timedelta(hours=1) < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path)
    return removed


def _segment_start(path: Path, tag: str) -> datetime | None:
    stem = path.stem.removeprefix(f"{tag}_")[: len("YYYYmmdd_HHMM")]  # also "..._MMSS" restarts
    try:
        return datetime.strptime(stem, "%Y%m%d_%H%M")
    except ValueError:
        return None


@dataclass
class SegmentWriter:
    """Appends frames to the right hourly file, opening a new one each hour."""

    out_dir: Path
    tag: str
    fps: float
    _path: Path | None = None
    _writer: cv2.VideoWriter | None = field(default=None, repr=False)

    def write(self, frame: np.ndarray, when: datetime) -> Path:
        """Append FRAME (already FRAME_SIZE) to WHEN's segment; returns that file."""
        path = segment_path(self.out_dir, self.tag, when)
        if path != self._path:
            self.close()
            self._open(path)
        assert self._writer is not None
        self._writer.write(frame)
        return path

    def _open(self, segment: Path) -> None:
        segment.parent.mkdir(parents=True, exist_ok=True)
        target = segment
        if target.exists():  # restarted within the hour: keep the earlier part
            target = segment.with_name(f"{segment.stem}_{datetime.now():%M%S}{EXT}")
        fourcc = cv2.VideoWriter.fourcc(*FOURCC)
        self._writer = cv2.VideoWriter(str(target), fourcc, self.fps, FRAME_SIZE)
        self._path = segment  # the hour this writer serves, whatever the file is called

    def close(self) -> None:
        """Finish the open file."""
        if self._writer is not None:
            self._writer.release()
        self._writer = None
        self._path = None


def record(
    base_url: str,
    out_dir: Path,
    tag: str,
    *,
    fps: float = DEFAULT_FPS,
    keep_hours: float = DEFAULT_KEEP_HOURS,
    seconds: float | None = None,
    guard: PinDialogGuard | None = None,
    fetch: Fetch | None = None,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = datetime.now,
    sleep: Callable[[float], None] = timing.sleep,
) -> int:
    """Record until SECONDS pass (forever if None). Returns the number of frames written."""
    guard = guard or PinDialogGuard.load()
    fetch = fetch or _fetch_live
    writer = SegmentWriter(out_dir, tag, fps)
    interval = 1.0 / fps
    end = None if seconds is None else clock() + seconds
    written = 0
    last_hour: datetime | None = None
    try:
        while end is None or clock() < end:
            tick = clock()
            when = now()
            state, frame = _poll(base_url, fetch)
            writer.write(stamp(safe_frame(state, frame, guard), when, state), when)
            written += 1
            hour = when.replace(minute=0, second=0, microsecond=0)
            if hour != last_hour:
                prune(out_dir, tag, when, keep_hours)
                last_hour = hour
            sleep(max(0.0, interval - (clock() - tick)))
    finally:
        writer.close()
    return written


def _fetch_live(base_url: str) -> tuple[str, np.ndarray | None]:
    return fetch_state(base_url), fetch_frame(base_url)


def _poll(base_url: str, fetch: Fetch) -> tuple[str, np.ndarray | None]:
    try:
        return fetch(base_url)
    except OSError:  # bot restarting / VM rebooting: record OFFLINE and keep going
        return "offline", None
