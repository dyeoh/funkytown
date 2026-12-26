"""What the watchers look at: the newest frame, with what the capture worker has found out about it."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

import numpy as np
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline
from maple_vision.frames import WAIT_SLICE_S, Frame, Image
from maple_vision.matching.gray import to_gray
from maple_vision.matching.scale import Scale
from maple_vision.minimap.box import Box
from maple_vision.minimap.tracker import NO_FRAME, REFERENCE_CLIENT, MinimapTracker, TrackerOutput

from ..runtime.world import is_calibrated

WAIT_S = 0.25  # for a new frame: how long the watchers that need none may wait for their turn
PLAYER_GONE_S = 2.0  # the player's marker is missed for less than this all the time


@dataclass(frozen=True, eq=False)  # no slots: ``gray`` is kept in the object
class View:
    """One frame and what goes with it. All watchers of one pass share it, and the pictures are read-only.

    It never leaves the watcher thread: ``gray`` is made and kept on first use, without a lock.

    ``frame_seq`` 0 is no frame at all: there is no game window, it is minimised, or nothing was
    captured yet. The image is then empty, and only the watchers that need none are asked.
    """

    frame_seq: int
    session: int  # the capture session the frame came from: another one is another opening of the window
    image: Image  # the client area, BGR
    minimap: Image | None  # the minimap's picture, when it is known to be the minimap
    minimap_box: Box | None  # where that lies in the client area
    has_player: bool  # the player's marker is on the minimap, or was a moment ago
    now: float  # when this pass began, on the watchers' clock
    at: datetime  # the same moment

    @property
    def scale(self) -> Scale:
        """The client's size over the size every picture was cut at."""
        height, width = self.image.shape[:2]
        return width / REFERENCE_CLIENT[0], height / REFERENCE_CLIENT[1]

    @cached_property
    def gray(self) -> Image:
        """The image in gray, made once for all who ask."""
        return to_gray(self.image)


@dataclass(frozen=True, slots=True, eq=False)
class _Shown:
    """What is on screen, put together on the capture worker while it handles the frame."""

    frame: Frame
    session: int
    output: TrackerOutput | None  # the minimap tracker's, of this very frame


class Views:
    """Makes the views. It holds the newest frame and none that was missed.

    It is a ``FrameTracker`` that comes after the minimap tracker on the capture worker. So the frame,
    its session and what the tracker made of it are one value, replaced whole, and it is empty as
    soon as there is no client area. The pixels are safe to share: ``FrameBuffer.publish`` makes each
    frame's own array read-only, no array is used for a second frame, and the minimap's picture is a
    view into it.
    """

    def __init__(self, tracker: MinimapTracker, utc_now: Callable[[], datetime], clock: Clock = SYSTEM_CLOCK) -> None:
        self._tracker = tracker
        self._utc_now = utc_now
        self._clock = clock
        self._changed = threading.Condition()
        self._shown: _Shown | None = None
        self._put_count = 0
        self._taken = 0  # ``_put_count`` when the last view was made

    # --- the capture worker -----------------------------------------------------------------

    def on_frame(self, frame: Frame, session: int) -> None:
        """A frame was published, and the minimap tracker is done with it."""
        output = self._tracker.outputs.latest()
        mine = output if output is not None and output.frame is frame else None  # not when the tracker has failed
        self._put(_Shown(frame, session, mine))

    def on_idle(self, *, capturing: bool) -> None:
        """No frame came. Without a client area nothing is on screen."""
        if not capturing and self._shown is not None:
            self._put(None)

    def _put(self, shown: _Shown | None) -> None:
        with self._changed:
            self._shown = shown
            self._put_count += 1
            self._changed.notify_all()

    # --- the watcher thread -----------------------------------------------------------------

    def next(self, abort: AbortToken) -> View:
        """The newest view, once there is a new frame or after ``WAIT_S``. Raises ``AbortedError`` when aborted."""
        deadline = Deadline.after(WAIT_S, SYSTEM_CLOCK)  # real time: it is a real thread that waits
        with self._changed:
            while self._put_count == self._taken and not deadline.expired:
                abort.check()
                self._changed.wait(min(deadline.remaining(), WAIT_SLICE_S))
        abort.check()
        return self.newest()

    def newest(self) -> View:
        """The view of what is on screen now, whether it was looked at before or not."""
        with self._changed:
            shown, self._taken = self._shown, self._put_count
        now, at = self._clock.now(), self._utc_now()
        if shown is None:
            return View(NO_FRAME, 0, _no_image(), None, None, has_player=False, now=now, at=at)
        output = shown.output
        calibration = output.calibration if output is not None and is_calibrated(output.calibration) else None
        return View(
            frame_seq=shown.frame.seq,
            session=shown.session,
            image=shown.frame.image,
            minimap=None if output is None or calibration is None else output.picture,
            minimap_box=None if calibration is None else calibration.box,
            has_player=output is not None and _has_player(output),
            now=now,
            at=at,
        )


def _no_image() -> Image:
    nothing = np.zeros((0, 0, 3), np.uint8)
    nothing.setflags(write=False)
    return nothing


def _has_player(output: TrackerOutput) -> bool:
    seen_at = output.last_seen_at
    return seen_at is not None and output.captured_at - seen_at < PLAYER_GONE_S
