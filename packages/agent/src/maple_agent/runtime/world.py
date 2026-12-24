"""What the bot thread knows about the screen (the ``WorldModel`` of ADR-0002).

It belongs to the bot thread, which looks once a turn. Others learn of it through events and
snapshots. A look reads what the capture worker has published and never waits for it.
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_contracts.common import ClientBox, ClientPoint
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_vision.capture.service import NO_BACKEND, CaptureService
from maple_vision.minimap.calibration import Calibration, Source
from maple_vision.minimap.tracker import MinimapTracker, TrackerOutput

CALIBRATED = frozenset({Source.CACHED, Source.MEASURED})  # the box is a minimap, as far as can be told


@dataclass(frozen=True, slots=True)
class WorldSettings:
    """How long something may be missing before it counts as gone."""

    window_gone_s: float = 1.0  # a capture session that is started again has no source for a moment
    player_lost_s: float = 2.0  # a marker missed on a frame or two is normal
    recalibrate_s: float = 20.0  # no marker for this long: the map may have changed, and its minimap's size


def is_calibrated(calibration: Calibration | None) -> bool:
    """True for the box of a minimap; not for one taken for want of a better."""
    return calibration is not None and calibration.source in CALIBRATED


class WorldModel:
    """The game window, the minimap and the player, as last seen."""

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
        self._window_seen_at: float | None = None
        self._taken = 0  # ``seq`` of the tracker's output last looked at
        self._player_seen_at = clock.now()
        self._asked_at = clock.now()
        self.has_window = False  # there is a game window, minimised or not
        self.window: ClientBox | None = None  # its client area, in its own pixels; None while it has none
        self.ready = False  # the minimap is calibrated
        self.player: ClientPoint | None = None  # the marker's centre on the minimap, in client-area pixels

    def look(self) -> None:
        """Take in what has changed since the last look."""
        self._look_at_window()
        output = self._tracker.outputs.latest()
        if output is not None and output.seq != self._taken:
            self._taken = output.seq
            self._look_at_minimap(output)
        if not self.has_window:
            self.ready, self.player = False, None  # whatever the tracker last made

    def _look_at_window(self) -> None:
        now = self._clock.now()
        if self._capture.backend_name != NO_BACKEND:
            self._window_seen_at = now
        seen_at = self._window_seen_at
        self.has_window = seen_at is not None and now - seen_at < self._settings.window_gone_s
        geometry = self._capture.geometry if self.has_window else None
        size = None if geometry is None else (geometry.width, geometry.height)
        if size is None:
            self.window = None
        elif self.window is None or size != (self.window.width, self.window.height):
            self.window = ClientBox(x1=0, y1=0, x2=size[0], y2=size[1])

    def _look_at_minimap(self, output: TrackerOutput) -> None:
        calibration = output.calibration
        self.ready = is_calibrated(calibration)
        if calibration is None or not self.ready:
            self.player = None
            self._player_seen_at = self._asked_at = output.captured_at  # not missing: nothing to look for it on
            return
        if output.position is not None:
            self._player_seen_at = output.captured_at
            x, y = calibration.box.left + output.position.x_px, calibration.box.top + output.position.y_px
            self._put_player(round(x), round(y))
            return
        if output.captured_at - self._player_seen_at >= self._settings.player_lost_s:
            self.player = None
        self._look_again(output.captured_at)

    def _put_player(self, x: int, y: int) -> None:
        if self.player is None or (x, y) != (self.player.x, self.player.y):
            self.player = ClientPoint(x=x, y=y)

    def _look_again(self, now: float) -> None:
        """Have the minimap measured anew when the player has not been on it for a while.

        Nobody tells the agent yet that the character is on another map, and a box that was measured
        in game stands until somebody asks.
        """
        if now - max(self._player_seen_at, self._asked_at) >= self._settings.recalibrate_s:
            self._asked_at = now
            self._tracker.calibrator.request("player_missing", fresh=True)
