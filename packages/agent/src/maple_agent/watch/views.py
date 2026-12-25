"""What the watchers look at: the newest frame, with what the capture worker has found out about it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

import numpy as np
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline
from maple_vision.capture.service import NO_BACKEND, CaptureService
from maple_vision.frames import Image
from maple_vision.matching.gray import to_gray
from maple_vision.matching.scale import Scale
from maple_vision.minimap.box import Box
from maple_vision.minimap.tracker import NO_FRAME, REFERENCE_CLIENT, MinimapTracker, TrackerOutput

from ..runtime.world import is_calibrated

WAIT_S = 0.25  # for a new frame: how long the watchers that need none may wait for their turn
PLAYER_GONE_S = 2.0  # the player's marker is missed for less than this all the time


@dataclass(frozen=True, eq=False)  # no slots: ``gray`` is kept in the object
class View:
    """One frame, read-only, and what goes with it. All watchers of one pass share it.

    ``frame_seq`` 0 is no frame at all: there is no game window, or nothing was captured yet. The
    image is then empty, and only the watchers that need none are asked.
    """

    frame_seq: int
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


class Views:
    """Makes the views. It takes the newest there is and keeps none that was missed."""

    def __init__(
        self,
        capture: CaptureService,
        tracker: MinimapTracker,
        utc_now: Callable[[], datetime],
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._capture = capture
        self._tracker = tracker
        self._utc_now = utc_now
        self._clock = clock
        self._taken = 0  # ``seq`` of the tracker's output last taken

    def next(self, abort: AbortToken) -> View:
        """The newest view, once there is a new frame or after ``WAIT_S``. Raises ``AbortedError`` when aborted."""
        self._tracker.outputs.wait_newer(self._taken, Deadline.after(WAIT_S, self._clock), abort)
        return self.newest()

    def newest(self) -> View:
        """The view of what is on screen now, whether it was looked at before or not."""
        output = self._tracker.outputs.latest()
        if output is not None:
            self._taken = output.seq
        capturing = self._capture.backend_name != NO_BACKEND and self._capture.geometry is not None
        if output is None or output.frame is None or not capturing:
            return self._empty()
        calibration = output.calibration if is_calibrated(output.calibration) else None
        return View(
            frame_seq=output.frame.seq,
            image=output.frame.image,
            minimap=None if calibration is None else output.picture,
            minimap_box=None if calibration is None else calibration.box,
            has_player=_has_player(output),
            now=self._clock.now(),
            at=self._utc_now(),
        )

    def _empty(self) -> View:
        nothing = np.zeros((0, 0, 3), np.uint8)
        return View(NO_FRAME, nothing, None, None, has_player=False, now=self._clock.now(), at=self._utc_now())


def _has_player(output: TrackerOutput) -> bool:
    seen_at = output.last_seen_at
    return seen_at is not None and output.captured_at - seen_at < PLAYER_GONE_S
