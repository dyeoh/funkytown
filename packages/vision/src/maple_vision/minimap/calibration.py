"""Deciding which box on the screen is the minimap, and when to decide again.

``MinimapCalibrator`` has no thread and never waits: the capture worker gives
it each frame with a ``CalibrationContext`` and gets the calibration in force.
Every rule here answers a wrong box that was once used or saved:

- **Before the character is in game** the top-left of the screen is a login,
  channel or character panel. Any box is taken so that frames keep flowing,
  marked provisional, and the map cache is neither read nor written. Once in
  game, the minimap is measured after the map has had time to draw.
- **In game** the box saved for the map is used, unless a minimap measured on
  the screen disagrees with it: then the screen wins for this calibration.
- **Nothing that can be a minimap** (a window or menu covers the corner): any
  box is used, marked doubtful, never saved, and measured again every few
  seconds. No box at all: try again shortly.
- **A fresh measurement is saved** only while the bot farms (so the character
  is on the map the cache is keyed by) and only once a second measurement,
  taken later, agrees with it: one covered or torn frame is never saved.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import StrEnum

from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock

from ..frames import Frame
from .box import Box
from .cache import ClientSize, MapBoxStore
from .finder import DEFAULT_SETTINGS, FinderSettings, find_border, picture_box, plausible, search_area

log = get_logger(__name__)


class GamePhase(StrEnum):
    """How far the character is into the game, as far as the minimap is concerned."""

    PRE_GAME = "pre_game"  # launcher, login, channel or character select: no minimap on screen
    IN_GAME = "in_game"  # a minimap is on screen, but the character may be on any map
    FARMING = "farming"  # the routine is running, so the character is on the routine's map


class Source(StrEnum):
    """Where a calibration's box came from."""

    CACHED = "cached"
    MEASURED = "measured"
    PROVISIONAL = "provisional"  # measured before the game: not a minimap
    DOUBTFUL = "doubtful"  # measured in game but it cannot be a minimap


@dataclass(frozen=True, slots=True)
class CalibrationSettings:
    """Timings and tolerances of the calibration rules."""

    settle_s: float = 3.0  # after reaching the game, let the map finish drawing before measuring
    doubtful_retry_s: float = 5.0  # a doubtful box is measured again this often
    confirm_s: float = 1.0  # a fresh box is saved once a measurement this much later agrees
    retry_s: float = 1.0  # no box at all (window moved or covered): look again after this
    same_px: int = 3  # two boxes agree when every side is within this


@dataclass(frozen=True, slots=True)
class CalibrationContext:
    """What the calibrator needs to know about the moment a frame was taken, read in one go."""

    phase: GamePhase
    map_key: str | None  # the map now on screen, as the cache names it; None if unknown
    session: int  # the capture session the frame came from


@dataclass(frozen=True, slots=True)
class Calibration:
    """The minimap picture's box, and what is known about it."""

    box: Box
    source: Source
    generation: int  # the last request (``MinimapCalibrator.request``) made before this calibration
    frame_seq: int  # the frame it was decided on
    session: int
    client_size: ClientSize
    saved: bool  # the box is in the map cache (it was read from it or has been written to it)


class MinimapCalibrator:
    """Holds the calibration in force and applies the rules above. ``step`` belongs to one thread."""

    def __init__(
        self,
        store: MapBoxStore | None = None,
        *,
        finder: FinderSettings = DEFAULT_SETTINGS,
        settings: CalibrationSettings | None = None,
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._store = store
        self._finder = finder
        self._settings = settings or CalibrationSettings()
        self._clock = clock
        self._lock = threading.Lock()
        self._requested: int = 0  # how many requests have been made
        self._request_fresh = False  # a pending request asked for a measurement, not the cache
        self._request_reason = ""
        self._served: int = 0  # the request count the calibration in force answers
        self._current: Calibration | None = None
        self._skip_cache = False  # the next calibration measures the screen
        self._fresh_box: Box | None = None  # the last fresh measurement, saved once a second one agrees
        self._unconfirmed = False  # the box in force was measured in game and no second measurement has agreed yet
        self._calibrated_at = 0.0
        self._in_game_since: float | None = None
        self._retry_at = 0.0
        self.count = 0  # calibrations made so far

    # --- from any thread ------------------------------------------------------------------

    @property
    def current(self) -> Calibration | None:
        """The calibration in force, or None while there is none."""
        return self._current

    def request(self, reason: str, *, fresh: bool = False) -> int:
        """Ask for a new calibration on the next frame; returns the generation it will carry.

        With ``fresh`` the screen is measured even if the map has a saved box.
        The map comes from the ``CalibrationContext`` of that frame, so ask
        only once the screen shows the map the context will name.
        """
        with self._lock:
            self._requested += 1
            self._request_fresh = self._request_fresh or fresh
            self._request_reason = reason
            return self._requested

    # --- from the capture worker ----------------------------------------------------------

    def drop(self, reason: str) -> None:
        """There is nothing to calibrate on (the window is gone or minimised)."""
        if self._current is not None:
            log.info("minimap.calibration_dropped", reason=reason)
        self._current = None
        self._retry_at = 0.0

    def step(self, frame: Frame, context: CalibrationContext) -> Calibration | None:
        """The calibration in force for ``frame``, made anew on it if one is due; None while there is none."""
        now = self._clock.now()
        current = self._current
        if current is not None:
            reason = self._due(current, frame, context, now)
            if reason is None:
                return current
            log.info("minimap.recalibrating", reason=reason)
            self._current = None
            self._retry_at = 0.0
        elif self._take_request() is not None:
            self._retry_at = 0.0  # asked for: do not sit out a retry pause
        if now < self._retry_at:
            return None
        self._current = self._calibrate(frame, context, now)
        return self._current

    # --- when to calibrate again ----------------------------------------------------------

    def _due(self, current: Calibration, frame: Frame, context: CalibrationContext, now: float) -> str | None:
        """Why the calibration in force must be made again, or None if it stands."""
        asked = self._take_request()
        if asked is not None:
            return asked
        if frame.client_size != current.client_size:
            return "client_resized"  # the box is in pixels of the old size
        if context.session != current.session:
            return "session_restarted"
        return self._timer_due(current, context, now)

    def _timer_due(self, current: Calibration, context: CalibrationContext, now: float) -> str | None:
        waited = now - self._calibrated_at
        if current.source is Source.PROVISIONAL and context.phase is not GamePhase.PRE_GAME:
            if self._in_game_since is None:
                self._in_game_since = now
            if now - self._in_game_since >= self._settings.settle_s:
                return "in_game"
        if current.source is Source.DOUBTFUL and waited >= self._settings.doubtful_retry_s:
            self._skip_cache = True
            return "doubtful_retry"
        if self._unconfirmed and context.phase is GamePhase.FARMING and waited >= self._settings.confirm_s:
            self._skip_cache = True
            return "confirming"
        return None

    def _take_request(self) -> str | None:
        """The reason of a request not yet answered (and note that it is being answered), else None."""
        with self._lock:
            if self._requested == self._served:
                return None
            self._served = self._requested
            self._skip_cache = self._skip_cache or self._request_fresh
            self._request_fresh = False
            return self._request_reason or "requested"

    # --- calibrating ----------------------------------------------------------------------

    def _calibrate(self, frame: Frame, context: CalibrationContext, now: float) -> Calibration | None:
        provisional = context.phase is GamePhase.PRE_GAME
        skip_cache, self._skip_cache = self._skip_cache, False
        cached = None if skip_cache or provisional else self._cached(frame, context)
        border = None if cached else self._border(frame, provisional=provisional)
        box = picture_box(border, self._finder) if border else cached
        if box is None or box.crop(frame.image).size == 0:
            self._retry_at = now + self._settings.retry_s
            return None
        doubtful = not provisional and not plausible(box, self._finder)
        fresh = cached is None and not provisional and not doubtful and context.phase is GamePhase.FARMING
        confirmed = fresh and box.same_as(self._fresh_box, self._settings.same_px)
        self._fresh_box = box if fresh else None
        self._unconfirmed = cached is None and not provisional and not doubtful and not confirmed
        saved = cached is not None or (confirmed and self._save(frame, context, box, border))
        calibration = Calibration(
            box,
            _source(cached, provisional=provisional, doubtful=doubtful),
            self._served,
            frame.seq,
            context.session,
            frame.client_size,
            saved,
        )
        self._calibrated_at, self._in_game_since = now, None
        self.count += 1
        _log_calibrated(calibration, waiting_to_confirm=fresh and not confirmed)
        return calibration

    def _cached(self, frame: Frame, context: CalibrationContext) -> Box | None:
        """The map's saved box, unless it cannot be a minimap or the screen shows another one."""
        if self._store is None:
            return None
        cached = self._store.load(context.map_key, frame.client_size)
        if cached is None:
            return None
        if not plausible(cached, self._finder):
            log.info("minimap.cache_rejected", map_key=context.map_key, reason="implausible")
            return None
        border = find_border(search_area(frame.image, self._finder), self._finder, plausible_only=True)
        if border is None:
            return cached  # nothing measurable on screen (covered): keep the saved box
        if picture_box(border, self._finder).same_as(cached, self._settings.same_px):
            return cached
        log.info("minimap.cache_rejected", map_key=context.map_key, reason="screen_differs")
        return None

    def _border(self, frame: Frame, *, provisional: bool) -> Box | None:
        """The border measured on ``frame``: one that can be a minimap if there is one, else any."""
        area = search_area(frame.image, self._finder)
        border = None if provisional else find_border(area, self._finder, plausible_only=True)
        return border or find_border(area, self._finder)

    def _save(self, frame: Frame, context: CalibrationContext, box: Box, border: Box | None) -> bool:
        if self._store is None:
            return False
        return self._store.save(context.map_key, box, frame.client_size, border=border, picture=box.crop(frame.image))


def _source(cached: Box | None, *, provisional: bool, doubtful: bool) -> Source:
    if cached is not None:
        return Source.CACHED
    if provisional:
        return Source.PROVISIONAL
    if doubtful:
        return Source.DOUBTFUL
    return Source.MEASURED


def _log_calibrated(calibration: Calibration, *, waiting_to_confirm: bool) -> None:
    box = calibration.box
    if calibration.source is Source.DOUBTFUL:
        log.warning("minimap.box_doubtful", left_px=box.left, top_px=box.top, right_px=box.right, bottom_px=box.bottom)
    log.info(
        "minimap.calibrated",
        left_px=box.left,
        top_px=box.top,
        right_px=box.right,
        bottom_px=box.bottom,
        source=calibration.source.value,
        saved=calibration.saved,
        confirming=waiting_to_confirm,
    )
