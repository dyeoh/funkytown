"""The legacy bot's view of the screen: an adapter over ``maple_vision`` (ADR-0009)."""

import atexit
import ctypes
import threading
from pathlib import Path

import cv2
from maple_core.timing import Deadline
from maple_vision.capture.service import CaptureService
from maple_vision.capture.wgc import WgcWindowBackend
from maple_vision.frames import FrameBuffer
from maple_vision.minimap.cache import MapBoxStore
from maple_vision.minimap.calibration import CalibrationSettings, GamePhase, MinimapCalibrator
from maple_vision.minimap.finder import DEFAULT_SETTINGS, find_border, picture_box, search_area
from maple_vision.minimap.player import PlayerMatcher
from maple_vision.minimap.tracker import MinimapTracker, TrackContext

from src.common import config
from src.common.bot_state import BotState
from src.login.launcher_screen import launcher_screen

# Everything that looks at the screen is done by maple_vision. Its capture service (WGC
# window capture, ADR-0004) drops unwritten images, converts to BGR and publishes
# read-only frames into a FrameBuffer. On the same worker thread its minimap tracker
# decides which box is the minimap (the calibration rules, the per-map cache) and finds
# the player's marker on every frame. The Capture class below only copies what the
# tracker says into the names the rest of the legacy bot reads.
#
# Why WGC window capture only, measured 2026-11-30 on Maple2 (Hyper-V GPU-PV):
#   WGC window   30 images/s (all that DWM composes, ~32 Hz), ~3 ms capture->us,
#                1.2 ms copy, lowest CPU (9%)            <- kept
#   WGC monitor  26 images/s, copied the whole monitor per image (2.1 ms, 19% CPU)
#   GDI (mss)    ~30-34 ms per BitBlt even for the 240x72 minimap: too slow
#   DXGI dup     fails on GPU-PV ("access lost")
_CAPTURE_BACKEND = 'wgc_window'  # the name the per-minute report has always used
OUTPUT_WAIT_S = 0.1   # the loop waits this long for the tracker, then refreshes the window anyway

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


FRESH_POS_TIMEOUT_S = 0.5

MAPS_FOLDER = Path('resources', 'maps')   # one cached minimap box per map
# The player's minimap marker, the game's own sprite (Map/MapHelper.img/minimap/user, BGRA)
PLAYER_SPRITE_PATH = Path('assets', 'game', 'map.minimap.user.png')
_WINDOW_MIN_PX = 30   # a client area is never reported smaller than this

# Resolution the login/UI template set (login_button.png, fixed-pixel field
# offsets in login_screen.py, etc.) is captured/measured against — and, per
# live GetClientRect measurement, the game's actual constant render size.
# scale_x/scale_y (computed against this reference in
# _refresh_window) should be ~1.0 on any machine now that geometry
# is measured from the client area rather than the outer window rect; they
# stay in place as a safety net for genuine differences (e.g. an actual
# different render resolution on another machine) rather than the window
# chrome measurement bug that caused the apparent "drift" this session.
REFERENCE_WIDTH = 1366
REFERENCE_HEIGHT = 768


# Before the character is in game the top-left of the screen is a login,
# channel or character-select panel, not the minimap: a box found there must
# never be cached for the routine's map (Maple2 cached the login panel as
# pathtocastlegate3's minimap, 2026-11-29).
PRE_GAME_STATES = frozenset({
    BotState.CLIENT_CLOSED,
    BotState.CLIENT_PATCHING,
    BotState.LAUNCHING,
    BotState.CLIENT_LAUNCHED,
    BotState.LOGIN,
    BotState.LOGIN_CHANNEL_SELECT,
    BotState.LOGIN_CHARACTER_SELECT,
})


def farming():
    """True while the bot runs its routine, so the character is on the routine's map.

    The cache is keyed by the routine's map: a box measured anywhere else
    (town, a window being moved) must not be saved under it. A bot that was
    started in town does not farm there: Henesys' minimap was saved as the
    farming map's (Maple, 2026-12-16).
    """
    from src.game import location   # the game package is built on the capture's config

    manager = config.state_manager
    return manager is not None and manager.state is BotState.ENABLED and not location.town_showing()


def in_game():
    """True once the character is in game (the minimap is on screen)."""
    manager = config.state_manager
    return manager is not None and manager.state not in PRE_GAME_STATES


def game_phase():
    """How far into the game the bot is, as the minimap calibration needs to know it."""
    if farming():
        return GamePhase.FARMING
    if in_game():
        return GamePhase.IN_GAME
    return GamePhase.PRE_GAME


def map_name(routine_path):
    """The map a routine is for: its file name without the 'loot' and 'vac' endings, or None.

    Examples:
        'royallib2loot.csv' -> 'royallib2'
        'royallib2vac.csv'  -> 'royallib2'
        'wavesofthevoid1.csv' -> 'wavesofthevoid1'
    """
    if not routine_path:
        return None
    name = Path(routine_path).stem
    while name.endswith(('loot', 'vac')):
        name = name[:-4] if name.endswith('loot') else name[:-3]
    return name or None


class CaptureReport:
    """The last finished minute of capture and tracking, in the shape /status has always served."""

    def __init__(self, service, tracker):
        self._service = service
        self._tracker = tracker

    @property
    def snapshot(self):
        """{'backend', 'window_s', 'images_per_s', 'samples_per_s', 'age_ms_p50', 'age_ms_p95', 'torn'} or {}.

        'torn' keeps its two keys; the black-tile rule is no longer run per image, so
        'tiles' stays 0. The old 'ticks_per_s' is gone with the polling loop it counted.
        """
        capture, minimap = self._service.snapshot, self._tracker.snapshot
        if capture is None:
            return {}
        return {
            'backend': _CAPTURE_BACKEND,
            'window_s': capture.window_s,
            'images_per_s': capture.images_per_s,
            'samples_per_s': minimap.samples_per_s if minimap else 0.0,
            'age_ms_p50': capture.age_ms_p50,
            'age_ms_p95': capture.age_ms_p95,
            'torn': {'alpha': capture.unwritten, 'tiles': 0},
        }


class Capture:
    """
    What the legacy bot reads about the screen: the current frame, the window, the
    minimap and the player's position. It constantly updates the config module with
    the position; the finding is done by maple_vision's tracker.
    """

    def __init__(self):
        """Builds the capture service and the minimap tracker, and this object's thread."""

        config.capture = self

        sprite = cv2.imread(str(PLAYER_SPRITE_PATH), cv2.IMREAD_UNCHANGED)
        if sprite is None:
            raise FileNotFoundError(f"the player's minimap marker is missing: {PLAYER_SPRITE_PATH}")

        self.frame = None
        self.minimap = {}
        self.minimap_ratio = 1
        self.minimap_sample = None
        self.frames = FrameBuffer()  # every frame: wait on it for the next one instead of polling
        self._boxes = MapBoxStore(MAPS_FOLDER, DEFAULT_SETTINGS.fingerprint())
        self.calibrator = MinimapCalibrator(self._boxes)
        self.tracker = MinimapTracker(self.calibrator, PlayerMatcher(sprite), self._track_context)
        self.service = CaptureService(self._open_backend, self.frames, trackers=[self.tracker])
        self.stats = CaptureReport(self.service, self.tracker)  # /status 'capture'
        self.window = {
            'left': 0,
            'top': 0,
            'width': REFERENCE_WIDTH,
            'height': REFERENCE_HEIGHT,
            'scale_x': 1.0,
            'scale_y': 1.0,
        }
        self.image_time = None      # capture time of the current image (the bot's clock), else None

        self.ready = False
        self.mm_tl = None
        self.mm_br = None
        # The routine about to be loaded (a character swap, a reload): until it is, the
        # map cache is read and written under ITS map, not under the one still loaded.
        self.pending_routine = None

        self._seq = 0                # seq of the tracker output last taken
        self._calibration = None     # the calibration the names above were last filled from
        self._lock = threading.Lock()   # calibrated and the request it answers change together
        self._calibrated = False
        self._wanted = 0             # a calibration counts only if it answers this request
        self._fresh = False          # the next request asks for a measurement, not the cached box

        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        # End the capture session before interpreter shutdown
        atexit.register(self.service.stop)

    # --- asking for a new calibration ---------------------------------------------------------

    @property
    def calibrated(self):
        """True while a minimap calibration is in force that answers the last request for one."""
        return self._calibrated

    @calibrated.setter
    def calibrated(self, value):
        """``calibrated = False`` asks for a new calibration; wait until it reads True again."""
        if value:
            return
        with self._lock:
            self._wanted = self.calibrator.request('legacy_request', fresh=self._fresh)
            self._fresh = False
            self._calibrated = False

    @property
    def force_recalibrate(self):
        """True if the next ``calibrated = False`` will measure the screen instead of reading the cache."""
        return self._fresh

    @force_recalibrate.setter
    def force_recalibrate(self, value):
        with self._lock:
            self._fresh = bool(value)

    # --- what maple_vision asks of the legacy bot ---------------------------------------------

    def _open_backend(self):
        """A capture of the game window for the service, or None while there is no game window."""
        handle = launcher_screen.find_client_window()  # not its same-titled error boxes
        if not handle:
            return None
        return WgcWindowBackend(handle)

    def _track_context(self):
        """The game phase and the map on screen, for the tracker (called on the capture worker)."""
        return TrackContext(game_phase(), self._map_key())

    def _map_key(self):
        """The map of the routine that is loaded or about to be, or None."""
        routine = config.routine
        loaded = routine.path if routine is not None else None
        return map_name(self.pending_routine or loaded)

    def minimap_is_saved_one(self):
        """Does the minimap on screen fit the one saved for the routine's map? None: nothing saved or measurable."""
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        saved = self._boxes.load(self._map_key(), (width, height))
        border = find_border(search_area(frame), plausible_only=True) if saved is not None else None
        return None if border is None else picture_box(border).same_as(saved, CalibrationSettings().same_px)

    def torn_counts(self):
        """{'alpha': unwritten images dropped so far, 'tiles': 0}.

        The keys are the per-minute report's. The black-tile rule is no longer run per
        image (it misjudged 45% of normal images), so 'tiles' stays 0.
        """
        return {'alpha': self.service.unwritten_dropped, 'tiles': 0}

    def start(self):
        """Starts the capture service and this Capture's thread."""

        print('\n[~] Started video capture')
        self.service.start()
        self.thread.start()

    @staticmethod
    def get_map_name(routine_path=None):
        """The map of a routine (see map_name); of the loaded routine when no path is given."""
        if routine_path is None and config.routine is not None:
            routine_path = config.routine.path
        return map_name(routine_path)

    def _refresh_window(self) -> bool:
        """Update self.window from the capture service's measurement of the client area.

        The service measures the client area itself (GetClientRect + ClientToScreen,
        never the outer window rect, whose borders vary). The window's screen
        position can change mid-session (the user drags it), so it is taken anew
        on every call. self.window is replaced as a whole, never changed key by
        key: other threads read it.

        Returns:
            False while there is no client area (window gone or minimised; the
            last window is kept), else True.
        """
        geometry = self.service.geometry
        if geometry is None:
            return False
        width = max(geometry.width, _WINDOW_MIN_PX)
        height = max(geometry.height, _WINDOW_MIN_PX)
        self.window = {
            'left': max(0, geometry.screen_left),
            'top': max(0, geometry.screen_top),
            'width': width,
            'height': height,
            'scale_x': width / REFERENCE_WIDTH,
            'scale_y': height / REFERENCE_HEIGHT,
        }
        return True

    # --- the loop -------------------------------------------------------------------------

    def _main(self):
        """Copies each tracker output into the names the legacy bot reads."""

        while True:
            self._turn()

    def _turn(self):
        """Wait up to OUTPUT_WAIT_S for the tracker's next output and apply it.

        On a timeout the window is still refreshed: a minimised or static window
        delivers no frames, and the user may be dragging it meanwhile.
        """
        output = self.tracker.outputs.wait_newer(self._seq, Deadline.after(OUTPUT_WAIT_S))
        self._refresh_window()
        if output is not None:
            self._apply(output)

    def _apply(self, output):
        """Make OUTPUT what the legacy bot sees."""
        self._seq = output.seq
        calibration = output.calibration
        if output.frame is not None:
            # The same array object until the next new frame; shared and read-only.
            self.frame = output.frame.image
            self.image_time = output.frame.captured_at
        if calibration is not None and output.picture is not None:
            self._show(output, calibration)
        with self._lock:   # last: whoever waits for it then finds everything above in place
            self._calibrated = calibration is not None and calibration.generation >= self._wanted

    def _show(self, output, calibration):
        """The minimap and the player's position of a calibrated OUTPUT."""
        if calibration is not self._calibration:
            self._calibration = calibration
            self.mm_tl, self.mm_br = calibration.box.corners
            self.minimap_ratio = calibration.box.width / calibration.box.height
            self.minimap_sample = output.picture

        position = output.position
        if position is not None:
            config.player_pos = (position.rel_x, position.rel_y)
            config.player_sample = (position.x_px, position.y_px, output.found_count,
                                    output.captured_at, position.minimap_width)

        # Package display information to be polled by GUI
        self.minimap = {
            'minimap': output.picture,
            'rune_active': config.bot.rune_active,
            'rune_pos': config.bot.rune_pos,
            'player_pos': config.player_pos
        }
        self.ready = True

    def screenshot(self, delay=1):
        """The latest client image as BGR, or None before the first image.

        The array is shared and read-only: copy it before drawing on it. It is the
        same object until the capture publishes a new image.
        """
        frame = self.frames.latest()
        if frame is None:
            return None
        return frame.image

    def get_fresh_player_pos(self, timeout_s=FRESH_POS_TIMEOUT_S):
        """The player's position on an image newer than the newest one tracked so far.

        config.player_pos keeps its last value when a match fails; callers
        that need the *current* position for a one-off action (recording a
        routine point) use this. It waits for the tracker's next output.

        Returns:
            (x, y) in relative [0, 1] coordinates, or None if not calibrated,
            no newer image arrived within ``timeout_s``, or no match.
        """
        if not self.calibrated:
            return None
        deadline = Deadline.after(timeout_s)
        latest = self.tracker.outputs.latest()
        seq = latest.seq if latest is not None else 0
        while True:
            output = self.tracker.outputs.wait_newer(seq, deadline)
            if output is None:
                return None
            if output.frame is not None:
                break
            seq = output.seq   # made without a frame (the window went away): keep waiting
        if output.position is None:
            return None
        return output.position.rel_x, output.position.rel_y
