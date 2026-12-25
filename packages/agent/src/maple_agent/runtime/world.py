"""What the bot thread knows about the screen (the ``WorldModel`` of ADR-0002).

It belongs to the bot thread, which looks once a turn. One look reads each thing once and makes one
frozen ``Seen`` of it, so that whatever is made from a look agrees with itself. Reading what the
capture worker has published never waits for it.
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_contracts.common import ClientBox, ClientPoint
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_vision.capture.backend import ClientGeometry
from maple_vision.capture.service import NO_BACKEND, CaptureService
from maple_vision.capture.stats import CaptureSnapshot
from maple_vision.minimap.calibration import Calibration, Source
from maple_vision.minimap.tracker import MinimapSnapshot, MinimapTracker, TrackerOutput

CALIBRATED = frozenset({Source.CACHED, Source.MEASURED})  # the box is a minimap, as far as can be told


@dataclass(frozen=True, slots=True)
class WorldSettings:
    """How long something may be missing before it counts as gone."""

    window_gone_s: float = 1.0  # a capture session that is started again has no source for a moment
    stale_s: float = 2.0  # no marker or no frame at all for less than this is normal
    recalibrate_s: float = 20.0  # no marker for this long: the map may have changed, and its minimap's size


@dataclass(frozen=True, slots=True)
class Seen:
    """One look at the world. Never changed, so any thread may read it."""

    has_window: bool = False  # there is a game window, minimised or not
    backend: str = NO_BACKEND
    window: ClientBox | None = None  # its client area, in its own pixels; None while it has none
    ready: bool = False  # frames arrive and the minimap is calibrated
    player: ClientPoint | None = None  # the marker's centre on the minimap, in client-area pixels
    capture: CaptureSnapshot | None = None  # the figures of the last finished window
    minimap: MinimapSnapshot | None = None


def is_calibrated(calibration: Calibration | None) -> bool:
    """True for the box of a minimap; not for one taken for want of a better."""
    return calibration is not None and calibration.source in CALIBRATED


class WorldModel:
    """The game window, the minimap and the player, as last seen.

    All ages are measured on the injected clock, from the look that first found something new. A
    frame's own capture time is not used: it may count from another moment.
    """

    def __init__(
        self,
        capture: CaptureService,
        tracker: MinimapTracker,
        clock: Clock = SYSTEM_CLOCK,
        settings: WorldSettings | None = None,
    ) -> None:
        self._capture = capture
        self._tracker = tracker
        self._clock = clock
        self._settings = settings or WorldSettings()
        self._taken: int = 0  # ``seq`` of the tracker's output last looked at
        self._calibrated = False
        self._player: ClientPoint | None = None
        self._window: ClientBox | None = None
        now = clock.now()
        self._window_at = now - self._settings.window_gone_s  # when each was last there
        self._output_at = self._player_at = self._asked_at = now
        self.seen = Seen()

    def look(self) -> Seen:
        """Take in what has changed since the last look. The same object when nothing has."""
        now = self._clock.now()
        backend, geometry = self._capture.backend_name, self._capture.geometry
        if backend != NO_BACKEND:
            self._window_at = now
        has_window = now - self._window_at < self._settings.window_gone_s
        self._look_at_minimap(now, has_window=has_window)
        seen = Seen(
            has_window=has_window,
            backend=backend,
            window=self._client_area(geometry) if has_window else None,
            ready=self._calibrated and now - self._output_at < self._settings.stale_s,
            player=self._player,
            capture=self._capture.snapshot,
            minimap=self._tracker.snapshot,
        )
        if seen != self.seen:
            self.seen = seen
        return self.seen

    def _client_area(self, geometry: ClientGeometry | None) -> ClientBox | None:
        if geometry is None:
            return None
        size, window = (geometry.width, geometry.height), self._window
        if window is None or size != (window.width, window.height):
            self._window = window = ClientBox(x1=0, y1=0, x2=size[0], y2=size[1])
        return window

    def _look_at_minimap(self, now: float, *, has_window: bool) -> None:
        output = self._tracker.outputs.latest()
        if output is not None and output.seq != self._taken:
            self._taken, self._output_at = output.seq, now
            self._take(output, now)
        if not has_window or not self._calibrated:
            self._calibrated, self._player = False, None
            self._player_at = self._asked_at = now  # not missing: there is nothing to look for it on
        elif now - self._player_at >= self._settings.stale_s:
            self._player = None
            self._measure_again(now)

    def _take(self, output: TrackerOutput, now: float) -> None:
        calibration = output.calibration
        self._calibrated = is_calibrated(calibration)
        if calibration is None or output.position is None:
            return
        self._player_at = now
        x, y = calibration.box.left + output.position.x_px, calibration.box.top + output.position.y_px
        point = (round(x), round(y))
        if self._player is None or point != (self._player.x, self._player.y):
            self._player = ClientPoint(x=point[0], y=point[1])

    def _measure_again(self, now: float) -> None:
        """Have the minimap measured anew when the player has not been on it for a while.

        Nobody tells the agent yet that the character is on another map, and a box that was measured
        in game stands until somebody asks. ``request`` takes the calibrator's own lock and may be
        called from any thread; the capture worker answers it on its next frame.
        """
        if now - max(self._player_at, self._asked_at) >= self._settings.recalibrate_s:
            self._asked_at = now
            self._tracker.calibrator.request("player_missing", fresh=True)
