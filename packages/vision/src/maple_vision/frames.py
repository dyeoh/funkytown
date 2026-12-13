"""Frames and the buffer that shares them between threads (ADR-0003, ADR-0004).

One writer (the capture worker) publishes; any number of readers take the
latest frame or wait for a newer one. Frames are shared, never copied, so
their pixels are read-only: copy before drawing on one.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from types import TracebackType
from typing import Self, cast

import numpy as np
import numpy.typing as npt
from maple_core.timing import NEVER, AbortToken, Deadline, FakeClock

Image = npt.NDArray[np.uint8]

WAIT_SLICE_S = 0.01  # the longest a waiter goes without looking at its abort token and deadline
DEFAULT_TAP_FRAMES = 256


def as_image(array: object) -> Image:
    """``array`` typed as an 8-bit image (OpenCV types its results more loosely than they are)."""
    return cast("Image", array)


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    """One captured image of the game's client area.

    ``seq`` grows by exactly one per published frame, so a reader can tell a
    new frame from one it has seen and can see a gap. ``captured_at`` is the
    time the image was captured, on the clock the rest of the bot uses, so
    ``now - captured_at`` is how far the frame lags the game.
    """

    image: Image  # height x width x 3, BGR, read-only
    seq: int
    captured_at: float

    @property
    def client_size(self) -> tuple[int, int]:
        """``(width, height)`` in client-area pixels."""
        return self.image.shape[1], self.image.shape[0]


class FrameTap:
    """Every frame published while it is open, for a burst that must not miss one.

    Bounded: when the reader falls ``capacity`` frames behind, the oldest are
    dropped and counted in ``dropped``. Use it as a context manager so it is
    always closed::

        with buffer.tap() as tap:
            ...
            frames = tap.drain()
    """

    def __init__(self, buffer: FrameBuffer, capacity: int) -> None:
        self._buffer = buffer
        self._frames: deque[Frame] = deque()
        self._capacity = capacity
        self._lock = threading.Lock()
        self.dropped = 0

    def offer(self, frame: Frame) -> None:
        """Called by the buffer for each published frame."""
        with self._lock:
            if len(self._frames) >= self._capacity:
                self._frames.popleft()
                self.dropped += 1
            self._frames.append(frame)

    def drain(self) -> list[Frame]:
        """The frames received since the last drain, oldest first."""
        with self._lock:
            frames = list(self._frames)
            self._frames.clear()
        return frames

    def close(self) -> None:
        """Stop receiving frames."""
        self._buffer.close_tap(self)

    def __enter__(self) -> Self:
        """Return the open tap."""
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """Close the tap."""
        self.close()


class FrameBuffer:
    """The newest frame, with a way to wait for the next one."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._frame: Frame | None = None
        self._taps: tuple[FrameTap, ...] = ()

    def publish(self, image: Image, captured_at: float) -> Frame:
        """Make ``image`` the newest frame and wake every waiter. The image becomes read-only."""
        image.setflags(write=False)
        with self._changed:
            seq = self._frame.seq + 1 if self._frame else 1
            frame = Frame(image, seq, captured_at)
            self._frame = frame
            taps = self._taps
            self._changed.notify_all()
        for tap in taps:
            tap.offer(frame)
        return frame

    def latest(self) -> Frame | None:
        """The newest frame, or None before the first one (never blocks)."""
        with self._changed:
            return self._frame

    def wait_newer(self, seq: int, deadline: Deadline, abort: AbortToken = NEVER) -> Frame | None:
        """The newest frame once its ``seq`` is above ``seq``, or None when ``deadline`` passes.

        Pass 0 for "any frame". Raises ``AbortedError`` if ``abort`` fires.
        With a ``FakeClock`` deadline the clock is advanced instead of blocking.
        """
        with self._changed:
            while True:
                frame = self._frame
                if frame is not None and frame.seq > seq:
                    return frame
                abort.check()
                remaining = deadline.remaining()
                if remaining <= 0:
                    return None
                self._pause(min(remaining, WAIT_SLICE_S), deadline)

    def _pause(self, seconds: float, deadline: Deadline) -> None:
        if isinstance(deadline.clock, FakeClock):
            deadline.clock.advance(seconds)
        else:
            self._changed.wait(seconds)

    def tap(self, capacity: int = DEFAULT_TAP_FRAMES) -> FrameTap:
        """Open a tap that receives every frame from now on, up to ``capacity`` unread."""
        tap = FrameTap(self, capacity)
        with self._changed:
            self._taps = (*self._taps, tap)
        return tap

    def close_tap(self, tap: FrameTap) -> None:
        """Stop feeding ``tap`` (closing twice is harmless)."""
        with self._changed:
            self._taps = tuple(open_tap for open_tap in self._taps if open_tap is not tap)
