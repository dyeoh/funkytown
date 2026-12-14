"""The minimap tracker: for every frame, the calibration in force and where the player is.

It runs on the capture worker, right after a frame is published
(``CaptureService`` calls ``on_frame``), so every frame has one output and no
second thread has to wake up to make it. Readers take the latest
``TrackerOutput`` or wait for a newer one, as they do with frames.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

from maple_core.logging import get_logger
from maple_core.timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, Deadline, FakeClock

from ..frames import WAIT_SLICE_S, Frame, Image
from .calibration import Calibration, CalibrationContext, GamePhase, MinimapCalibrator, Source
from .player import PlayerMatcher, PlayerPosition, relative

log = get_logger(__name__)

REFERENCE_CLIENT = (1366, 768)  # the client size the marker sprite is drawn for
NO_FRAME = 0  # ``frame_seq`` of an output made while no frame arrived


@dataclass(frozen=True, slots=True)
class TrackContext:
    """What only the tracker's owner knows about the moment: read in one go for each frame."""

    phase: GamePhase
    map_key: str | None  # the map now on screen, as the map cache names it


ContextSource = Callable[[], TrackContext]


@dataclass(frozen=True, slots=True)
class TrackerSettings:
    """Timings of the tracker."""

    lost_after_s: float = 2.0  # the marker missing this long is reported as lost (a miss or two is normal)
    report_every_s: float = 60.0


@dataclass(frozen=True, slots=True, eq=False)
class TrackerOutput:
    """What the tracker made of one frame.

    ``position`` is this frame's own match and is None when the marker was
    not found on it; ``last_known`` is the newest position found on any frame.
    """

    seq: int  # grows by one per output
    frame: Frame | None  # the frame it was made from; None if it was made because none arrived
    captured_at: float  # the frame's capture time; without a frame, when the output was made
    calibration: Calibration | None
    picture: Image | None  # the minimap picture cut from the frame (a read-only view)
    position: PlayerPosition | None
    last_known: PlayerPosition | None
    last_seen_at: float | None  # capture time of the frame ``last_known`` was found on
    found_count: int  # positions found so far: it grows by one with each new ``position``

    @property
    def frame_seq(self) -> int:
        """``seq`` of the frame, or ``NO_FRAME``."""
        return self.frame.seq if self.frame is not None else NO_FRAME


@dataclass(frozen=True, slots=True)
class MinimapSnapshot:
    """One finished reporting window."""

    window_s: float
    frames_per_s: float  # frames on which the player was looked for
    samples_per_s: float  # frames on which the player was found
    missed: int  # frames on which the player was looked for and not found
    lost: int  # times the marker stayed missing for ``lost_after_s``
    calibrations: int  # calibrations made


class OutputSlot:
    """The newest ``TrackerOutput``, with a way to wait for the next one."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._output: TrackerOutput | None = None

    def publish(self, output: TrackerOutput) -> None:
        """Make ``output`` the newest one and wake every waiter."""
        with self._changed:
            self._output = output
            self._changed.notify_all()

    def latest(self) -> TrackerOutput | None:
        """The newest output, or None before the first one (never blocks)."""
        with self._changed:
            return self._output

    def wait_newer(self, seq: int, deadline: Deadline, abort: AbortToken = NEVER) -> TrackerOutput | None:
        """The newest output once its ``seq`` is above ``seq``, or None when ``deadline`` passes.

        Raises ``AbortedError`` if ``abort`` fires. With a ``FakeClock``
        deadline the clock is advanced instead of blocking.
        """
        with self._changed:
            while True:
                output = self._output
                if output is not None and output.seq > seq:
                    return output
                abort.check()
                remaining = deadline.remaining()
                if remaining <= 0:
                    return None
                pause = min(remaining, WAIT_SLICE_S)
                if isinstance(deadline.clock, FakeClock):
                    deadline.clock.advance(pause)
                else:
                    self._changed.wait(pause)


class MinimapTracker:
    """Calibrates the minimap and finds the player on each frame. Called by the capture worker only."""

    def __init__(
        self,
        calibrator: MinimapCalibrator,
        matcher: PlayerMatcher,
        context: ContextSource,
        *,
        clock: Clock = SYSTEM_CLOCK,
        settings: TrackerSettings | None = None,
    ) -> None:
        self._calibrator = calibrator
        self._matcher = matcher
        self._context = context
        self._clock = clock
        self._settings = settings or TrackerSettings()
        self.outputs = OutputSlot()
        self.snapshot: MinimapSnapshot | None = None
        self._seq = 0
        self._last_known: PlayerPosition | None = None
        self._last_seen_at: float | None = None
        self._found = 0
        self._missing_since: float | None = None
        self._reported_lost = False
        self._window_started = clock.now()
        self._looked = 0
        self._sampled = 0
        self._lost = 0
        self._calibrations_counted = 0

    @property
    def calibrator(self) -> MinimapCalibrator:
        """The calibrator, for a request to calibrate again."""
        return self._calibrator

    # --- called by the capture worker -----------------------------------------------------

    def on_frame(self, frame: Frame, session: int) -> None:
        """Make and publish the output for ``frame``, which came from capture session ``session``."""
        context = self._context()
        calibration = self._calibrator.step(frame, CalibrationContext(context.phase, context.map_key, session))
        picture: Image | None = None
        position: PlayerPosition | None = None
        if calibration is not None:
            picture = calibration.box.crop(frame.image)
            position = self._find(picture, frame, calibration)
            if calibration.source is not Source.PROVISIONAL:  # before the game there is no marker to miss
                self._count(position)
        self._publish(frame, frame.captured_at, calibration, picture, position)
        self._report()

    def on_idle(self, *, capturing: bool) -> None:
        """No frame arrived this turn; ``capturing`` is False while there is no client area to capture."""
        if not capturing:
            had_calibration = self._calibrator.current is not None
            self._calibrator.drop("no_client_area")
            if had_calibration:
                self._publish(None, self._clock.now(), None, None, None)
        self._report()

    # --- one frame ------------------------------------------------------------------------

    def _find(self, picture: Image, frame: Frame, calibration: Calibration) -> PlayerPosition | None:
        width, height = frame.client_size
        hit = self._matcher.match(picture, (width / REFERENCE_CLIENT[0], height / REFERENCE_CLIENT[1]))
        if hit is None:
            return None
        position = relative(hit[0], hit[1], picture, calibration.box)
        self._last_known, self._last_seen_at = position, frame.captured_at
        self._found += 1
        return position

    def _count(self, position: PlayerPosition | None) -> None:
        """Statistics, and the lost and found reports, for one frame the player was looked for on."""
        self._looked += 1
        now = self._clock.now()
        if position is None:
            if self._missing_since is None:
                self._missing_since = now
            if not self._reported_lost and now - self._missing_since >= self._settings.lost_after_s:
                self._reported_lost = True
                self._lost += 1
                log.warning("minimap.player_lost", missing_s=round(now - self._missing_since, 1))
            return
        self._sampled += 1
        if self._reported_lost and self._missing_since is not None:
            log.info("minimap.player_found", missing_s=round(now - self._missing_since, 1))
        self._missing_since, self._reported_lost = None, False

    def _publish(
        self,
        frame: Frame | None,
        captured_at: float,
        calibration: Calibration | None,
        picture: Image | None,
        position: PlayerPosition | None,
    ) -> None:
        self._seq += 1
        self.outputs.publish(
            TrackerOutput(
                self._seq,
                frame,
                captured_at,
                calibration,
                picture,
                position,
                self._last_known,
                self._last_seen_at,
                self._found,
            )
        )

    # --- statistics -----------------------------------------------------------------------

    def _report(self) -> None:
        now = self._clock.now()
        span = now - self._window_started
        if span < self._settings.report_every_s:
            return
        calibrations = self._calibrator.count
        self.snapshot = MinimapSnapshot(
            window_s=round(span, 1),
            frames_per_s=round(self._looked / span, 1),
            samples_per_s=round(self._sampled / span, 1),
            missed=self._looked - self._sampled,
            lost=self._lost,
            calibrations=calibrations - self._calibrations_counted,
        )
        log.info(
            "minimap.stats",
            frames_per_s=self.snapshot.frames_per_s,
            samples_per_s=self.snapshot.samples_per_s,
            missed_count=self.snapshot.missed,
            lost_count=self.snapshot.lost,
            calibration_count=self.snapshot.calibrations,
        )
        self._window_started, self._calibrations_counted = now, calibrations
        self._looked = self._sampled = self._lost = 0
