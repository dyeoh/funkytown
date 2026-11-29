"""A module for tracking useful in-game information."""

import atexit
import ctypes
import os
import threading
import time
from ctypes import wintypes

import cv2
import numpy as np

from src.common import config, utils
from src.common.bot_state import BotState
from src.login.launcher_screen import launcher_screen
from src.modules import capture_bench
from src.modules.capture_stats import CaptureStats
from src.modules.map_cache import MapCache

# Capture backend priority: windows-capture (WGC) → bettercam (DXGI DD) → mss (GDI)
# WGC uses the DWM compositor API, which has proven the most reliable across
# both bare metal and Hyper-V GPU-PV VMs (bettercam's DXGI Desktop Duplication
# has repeatedly failed on GPU-PV — see the retry/recovery patches below,
# which stay in place for when bettercam is explicitly selected as a fallback
# or forced via FUNKYTOWN_CAPTURE_BACKEND).
# mss is the universal GDI BitBlt fallback (~75 FPS max).
_CAPTURE_BACKEND = None
try:
    from windows_capture import Frame, InternalCaptureControl, WindowsCapture
    _CAPTURE_BACKEND = 'wgc'
    print('[Capture] Using windows-capture (WGC Desktop Compositor)')
except (ImportError, OSError):
    try:
        import bettercam
        import comtypes
        _CAPTURE_BACKEND = 'bettercam'
        print('[Capture] Using bettercam (DXGI Desktop Duplication)')

        # Patch BetterCam.__del__ to suppress AttributeError.
        # If BetterCam.__init__ throws before 'is_capturing' is assigned
        # (e.g. StageSurface/Duplicator creation fails on VMs), or if
        # interpreter shutdown clears instance attrs before __del__ fires,
        # the unpatched __del__ raises AttributeError on 'is_capturing'.
        _BetterCam = bettercam.bettercam.BetterCam
        _original_del = _BetterCam.__del__
        def _safe_del(self):
            try:
                _original_del(self)
            except AttributeError:
                pass
        _BetterCam.__del__ = _safe_del
        del _BetterCam

        # E_INVALIDARG constant — returned by DuplicateOutput and AcquireNextFrame
        # on Hyper-V GPU-PV VMs when the DXGI duplicator state is stale.
        _E_INVALIDARG = -2147024809  # 0x80070057
        _MAX_DXGI_RETRIES = 5

        # Patch Duplicator.__post_init__ to retry DuplicateOutput on VMs.
        # DuplicateOutput can throw E_INVALIDARG during construction when the
        # DXGI output duplicator state is stale (GPU-PV driver transition,
        # display mode change after VM resume). Retrying with a delay lets
        # the DXGI subsystem settle.
        _Duplicator = bettercam.core.duplicator.Duplicator
        def _patched_post_init(self, output, device,
                               _retries=_MAX_DXGI_RETRIES,
                               _e_inv=_E_INVALIDARG):
            import time as _time
            self.duplicator = __import__('ctypes').POINTER(
                bettercam._libs.dxgi.IDXGIOutputDuplication
            )()
            for attempt in range(_retries):
                try:
                    output.output.DuplicateOutput(
                        device.device, __import__('ctypes').byref(self.duplicator)
                    )
                    return
                except comtypes.COMError as ce:
                    if ce.args[0] != _e_inv or attempt == _retries - 1:
                        raise
                    _time.sleep(0.3)
                    output.update_desc()
        _Duplicator.__post_init__ = _patched_post_init
        del _Duplicator

        # Patch Duplicator.update_frame to handle E_INVALIDARG during grabs.
        # AcquireNextFrame can also return E_INVALIDARG when the duplicator
        # goes stale mid-session. Treating it like ACCESS_LOST triggers
        # bettercam's _on_output_change recovery (rebuild duplicator + stage surface).
        _Duplicator2 = bettercam.core.duplicator.Duplicator
        _orig_update = _Duplicator2.update_frame
        def _patched_update_frame(self, _orig=_orig_update, _e_inv=_E_INVALIDARG):
            try:
                return _orig(self)
            except comtypes.COMError as ce:
                if ce.args[0] == _e_inv:
                    return False  # Trigger _on_output_change recovery
                raise
        _Duplicator2.update_frame = _patched_update_frame
        del _Duplicator2, _orig_update

        # Patch _on_output_change to add a max retry limit.
        # The upstream code loops forever if DuplicateOutput keeps failing.
        # Cap retries so we fail fast and fall through to mss.
        def _patched_on_output_change(self, _retries=_MAX_DXGI_RETRIES):
            import time as _time
            _time.sleep(0.1)
            self._duplicator.release()
            self._stagesurf.release()
            self._output.update_desc()
            self.width, self.height = self._output.resolution
            if self.region is None or not self._region_set_by_user:
                self.region = (0, 0, self.width, self.height)
            self._validate_region(self.region)
            if self.is_capturing:
                self._rebuild_frame_buffer(self.region)
            self.rotation_angle = self._output.rotation_angle
            from bettercam.core.duplicator import Duplicator as _Dup
            last_err = None
            for _ in range(_retries):
                try:
                    self._stagesurf.rebuild(output=self._output, device=self._device)
                    self._duplicator = _Dup(output=self._output, device=self._device)
                    return
                except comtypes.COMError as ce:
                    last_err = ce
                    _time.sleep(0.3)
            raise last_err
        bettercam.bettercam.BetterCam._on_output_change = _patched_on_output_change
        del _E_INVALIDARG, _MAX_DXGI_RETRIES
    except Exception:
        # COMError, ValueError, OSError, ImportError — any bettercam init
        # failure falls through to mss.
        _CAPTURE_BACKEND = 'mss'
        print('[Capture] Using mss (GDI BitBlt fallback)')

# GPU-PV override: on Hyper-V partitioned GPUs, WGC monitor capture returns an
# all-black frame for DirectX game surfaces (a GDI window like the launcher
# captures fine; the game does not). mss (GDI BitBlt of the composited desktop)
# reads it correctly. Set FUNKYTOWN_CAPTURE_BACKEND=mss on such VMs to force it.
_forced_backend = os.environ.get('FUNKYTOWN_CAPTURE_BACKEND', '').strip().lower()
if _forced_backend in ('mss', 'wgc', 'bettercam'):
    _CAPTURE_BACKEND = _forced_backend
    print(f'[Capture] Backend OVERRIDDEN to {_forced_backend} via FUNKYTOWN_CAPTURE_BACKEND')

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


class _WGCCamera:
    """Adapter wrapping windows-capture's WGC API to match bettercam's grab() interface.

    Uses monitor capture (not window capture) so the coordinate system matches
    bettercam exactly — the caller provides a screen-space region to crop.
    Frames arrive via callback on a dedicated thread and are stored for
    synchronous retrieval via grab().
    """

    def __init__(self):
        self._frame = None
        self._frame_id = 0          # bumps once per image WGC delivers
        self._frame_at = None       # perf_counter() when that image arrived
        self._lock = threading.Lock()
        self._control = None

        capture = WindowsCapture(
            cursor_capture=False,
            draw_border=False,
            monitor_index=1,  # Primary monitor
        )

        @capture.event
        def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl):
            # frame.frame_buffer is a view onto a Rust-owned buffer that is
            # invalidated after this callback returns, so we must copy.
            copied = frame.frame_buffer.copy()
            with self._lock:
                self._frame = copied
                self._frame_id += 1
                self._frame_at = time.perf_counter()

        @capture.event
        def on_closed():
            pass

        self._capture = capture

    def start(self):
        """Start the WGC capture on a background thread."""
        if self._control is None:
            self._control = self._capture.start_free_threaded()

    def frame_info(self):
        """(id, arrival perf_counter) of the latest image; the id changes only on a new image."""
        with self._lock:
            return self._frame_id, self._frame_at

    def grab(self, region=None):
        """Return the latest frame, optionally cropped to *region*.

        Args:
            region: (left, top, right, bottom) in screen-space pixels,
                    matching bettercam's region format.

        Returns:
            numpy.ndarray (BGRA uint8) or None if no frame captured yet.
        """
        with self._lock:
            frame = self._frame
        if frame is None:
            return None
        if region:
            left, top, right, bottom = region
            return frame[top:bottom, left:right]
        return frame

    def release(self):
        """Stop the capture session."""
        if self._control is not None:
            try:
                self._control.stop()
            except Exception:
                pass
            self._control = None


# The distance between the top of the minimap and the top of the screen
MINIMAP_TOP_BORDER = 3

# The thickness of the other three borders of the minimap
MINIMAP_BOTTOM_BORDER = 3

# Offset in pixels to adjust for windowed mode
WINDOWED_OFFSET_TOP = 36
WINDOWED_OFFSET_LEFT = 10

# --- Structural minimap panel detection ---
# The minimap panel is a rounded-rectangle border (light gray/white stroke)
# enclosing a dark interior. Detected via brightness threshold + contour
# hierarchy (the border is a "hollow" contour with a child contour inside
# it) rather than fixed-pixel corner templates — templates matched the
# wrong UI element after a game client update (e.g. the world-map thumbnail
# icon, which has a similar small hollow-square shape but is much smaller
# in area, correctly filtered out below by picking the largest candidate).
_MINIMAP_BORDER_BRIGHTNESS_MIN = 190
_MINIMAP_BORDER_MIN_EXTENT = 0.9   # contour area / bounding-box area
_MINIMAP_BORDER_MIN_SIZE = 30      # px, rejects icon-sized false positives
_MINIMAP_BORDER_ASPECT_RANGE = (0.1, 10.0)  # reject only degenerate matches;
                                             # wide enough for legitimately
                                             # long/thin corridor-map minimaps

# The player's symbol on the minimap
PLAYER_TEMPLATE = cv2.imread('assets/detection/minimap/player.png', 0)
PT_HEIGHT, PT_WIDTH = PLAYER_TEMPLATE.shape

# Resolution the login/UI template set (login_button.png, fixed-pixel field
# offsets in login_screen.py, etc.) is captured/measured against — and, per
# live GetClientRect measurement, the game's actual constant render size.
# scale_x/scale_y (computed against this reference in
# _refresh_window_geometry) should be ~1.0 on any machine now that geometry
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


# A minimap (inside its border) is never smaller than this; real ones measure
# 166x71 px and up. A smaller box is an icon or a window covering the corner
# (Maple2 cached a 30x30 box right after login, 2026-11-29).
MINIMAP_MIN_W, MINIMAP_MIN_H = 120, 50
# The minimap sits under the map-name header (its top is at y 68-71); a box
# reaching the top of the screen is a login panel or another window.
MINIMAP_MIN_TOP, MINIMAP_MAX_H = 40, 220
# Search the top-left of the client: wide maps (Henesys, 368 px) do not fit
# in a quarter of the width, and a cut-off border is never a closed box.
MINIMAP_SEARCH_H_DIV, MINIMAP_SEARCH_W_DIV = 3, 2
IMPLAUSIBLE_RETRY_S = 5.0  # keep frames flowing on a doubtful box; look again this often
# After reaching the game, let the map finish drawing before re-measuring.
IN_GAME_SETTLE_S = 3.0
CALIBRATION_RETRY_S = 1.0


def plausible_minimap(mm_tl, mm_br):
    """True if the box has a minimap's size and place."""
    width, height = mm_br[0] - mm_tl[0], mm_br[1] - mm_tl[1]
    if width < MINIMAP_MIN_W or not MINIMAP_MIN_H <= height <= MINIMAP_MAX_H:
        return False
    return mm_tl[1] >= MINIMAP_MIN_TOP


def farming():
    """True while the bot runs its routine, so the character is on the routine's map.

    The cache is keyed by the routine's map: a box measured anywhere else
    (town, a window being moved) must not be saved under it.
    """
    manager = config.state_manager
    return manager is not None and manager.state is BotState.ENABLED


def in_game():
    """True once the character is in game (the minimap is on screen)."""
    manager = config.state_manager
    return manager is not None and manager.state not in PRE_GAME_STATES


def _detect_minimap_bounds(search_area):
    """Locate the minimap panel's border within SEARCH_AREA.

    The minimap is a rounded-rectangle border (light gray/white stroke)
    enclosing a dark interior — detected structurally rather than by
    matching fixed-pixel corner templates, since a small/generic template
    can silently latch onto the wrong UI element (confirmed live: matched
    the world-map thumbnail icon instead of the minimap after a game
    client update).

    :param search_area: BGR image region to search (typically the
                         top-left quarter of the captured frame).
    :return:             (top_left, bottom_right) pixel coordinates of the
                          minimap's bordered panel (outer edge, not yet
                          inset for border thickness), or None if no
                          plausible candidate is found.
    """
    gray = cv2.cvtColor(search_area, cv2.COLOR_BGR2GRAY)
    mask = cv2.inRange(gray, _MINIMAP_BORDER_BRIGHTNESS_MIN, 255)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)

    contours, hierarchy = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hierarchy = hierarchy[0]

    best = None
    best_area = 0
    for i, contour in enumerate(contours):
        has_child = hierarchy[i][2] != -1
        if not has_child:
            continue

        x, y, w, h = cv2.boundingRect(contour)
        if w < _MINIMAP_BORDER_MIN_SIZE or h < _MINIMAP_BORDER_MIN_SIZE:
            continue

        aspect = w / h
        min_aspect, max_aspect = _MINIMAP_BORDER_ASPECT_RANGE
        if aspect < min_aspect or aspect > max_aspect:
            continue

        bbox_area = w * h
        extent = cv2.contourArea(contour) / bbox_area if bbox_area > 0 else 0
        if extent < _MINIMAP_BORDER_MIN_EXTENT:
            continue

        if bbox_area > best_area:
            best_area = bbox_area
            best = (x, y, w, h)

    if best is None:
        return None

    x, y, w, h = best
    return (x, y), (x + w, y + h)


class Capture:
    """
    A class that tracks player position and various in-game events. It constantly updates
    the config module with information regarding these events. It also annotates and
    displays the minimap in a pop-up window.
    """

    # Target FPS for capture (reduces CPU when bot is idle)
    TARGET_FPS_ACTIVE = 60   # When bot is running
    TARGET_FPS_IDLE = 15     # When bot is paused

    # Consecutive screenshot failures before switching to the next backend
    MAX_SCREENSHOT_FAILURES = 3

    def __init__(self):
        """Initializes this Capture object's main thread."""

        config.capture = self

        self.frame = None
        self.minimap = {}
        self.minimap_ratio = 1
        self.minimap_sample = None
        self.camera = None
        self.window = {
            'left': 0,
            'top': 0,
            'width': REFERENCE_WIDTH,
            'height': REFERENCE_HEIGHT,
            'scale_x': 1.0,
            'scale_y': 1.0,
        }

        # Performance tracking
        self._last_frame_time = 0
        self._frame_count = 0
        self._sample_seq = 0
        self._last_image_id = None  # camera image id of the previous grab (WGC)
        self.image_time = None      # arrival time of the current image (WGC), else None
        self._screenshot_failures = 0
        self.stats = CaptureStats()  # per-minute images/s and image age (logged, /status 'capture')

        self.ready = False
        self.calibrated = False
        self.mm_tl = None
        self.mm_br = None
        self.force_recalibrate = False
        self._map_cache = MapCache()
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        # Release camera before interpreter shutdown to prevent
        # bettercam __del__ AttributeError ('is_capturing')
        atexit.register(self._release_camera)

    def _release_camera(self):
        """Explicitly release the capture backend camera.

        Registered with atexit so the camera is released cleanly before
        Python's interpreter shutdown tears down object attributes.
        Forces immediate GC so __del__ runs while interpreter is alive.
        """
        import gc
        camera = self.camera
        self.camera = None
        if camera is None:
            return
        try:
            camera.release()
        except Exception:
            pass
        del camera
        gc.collect()

    def start(self):
        """Starts this Capture's thread."""

        print('\n[~] Started video capture')
        self.thread.start()

    @staticmethod
    def get_map_name(routine_path=None):
        """Get map name from routine path (see MapCache.get_map_name)."""
        return MapCache.get_map_name(routine_path)

    def load_map_cache(self):
        """Load cached minimap borders for the current map.

        Returns:
            Tuple of (mm_tl, mm_br) if cache exists and is valid, None otherwise.
        """
        return self._map_cache.load(self.window)

    def save_map_cache(self, mm_tl, mm_br, minimap_img=None):
        """Save minimap borders and screenshot to cache for the current map."""
        self._map_cache.save(mm_tl, mm_br, self.window, minimap_img)

    def _fallback_to_mss(self):
        """Fall back to mss (GDI BitBlt) capture backend."""
        global _CAPTURE_BACKEND
        import mss as _mss
        self.camera = _mss.mss()
        _CAPTURE_BACKEND = 'mss'
        print('[Capture] Using mss (GDI BitBlt fallback)')

    def _next_backend(self):
        """Switch to the next capture backend after repeated screenshot failures.

        Chain: bettercam → WGC → mss.  Returns True if a new backend was
        activated, False if there is nothing left to fall back to.
        """
        global _CAPTURE_BACKEND

        if _CAPTURE_BACKEND == 'bettercam':
            # Release bettercam handle
            try:
                self.camera.release()
            except Exception:
                pass
            # Try WGC
            try:
                import windows_capture as _wc
                global WindowsCapture, Frame, InternalCaptureControl
                WindowsCapture = _wc.WindowsCapture
                Frame = _wc.Frame
                InternalCaptureControl = _wc.InternalCaptureControl
                camera = _WGCCamera()
                camera.start()
                self.camera = camera
                _CAPTURE_BACKEND = 'wgc'
                print('[Capture] bettercam failed — switched to windows-capture (WGC)')
                return True
            except Exception:
                pass
            # WGC unavailable, fall to mss
            self._fallback_to_mss()
            print('[Capture] bettercam failed — switched to mss (GDI BitBlt)')
            return True

        if _CAPTURE_BACKEND == 'wgc':
            try:
                self.camera.release()
            except Exception:
                pass
            self._fallback_to_mss()
            print('[Capture] WGC failed — switched to mss (GDI BitBlt)')
            return True

        # Already on mss, nowhere left to go
        return False

    # Max retries for bettercam runtime test on VMs (duplicator recovery)
    BETTERCAM_TEST_RETRIES = 3
    BETTERCAM_TEST_DELAY = 1.0  # seconds between retries

    def _create_backend(self):
        """Create and validate capture backend with runtime fallback.

        bettercam may import successfully but fail at runtime on some
        Hyper-V VMs (e.g. Windows 10 build 19045). E_INVALIDARG can occur
        at two points:
        1. During bettercam.create() — DuplicateOutput in Duplicator.__post_init__
        2. During camera.grab() — AcquireNextFrame in Duplicator.update_frame

        Both are patched with retries, but we also retry the full create+grab
        cycle since the DXFactory singleton may need a fresh attempt after
        DXGI state settles.
        """
        global _CAPTURE_BACKEND

        if _CAPTURE_BACKEND == 'bettercam':
            for attempt in range(self.BETTERCAM_TEST_RETRIES):
                camera = None
                try:
                    camera = bettercam.create(output_color="BGRA")
                    # Runtime validation: test grab + cvtColor
                    test_frame = camera.grab()
                    if test_frame is not None:
                        cv2.cvtColor(test_frame, cv2.COLOR_BGRA2BGR)
                    self.camera = camera
                    if attempt > 0:
                        print(f'[Capture] bettercam recovered after {attempt + 1} attempts')
                    return
                except Exception as e:
                    print(f'[Capture] bettercam attempt {attempt + 1}/{self.BETTERCAM_TEST_RETRIES} '
                          f'failed: {e}')
                    # Release failed camera and clear factory cache for next attempt
                    if camera is not None:
                        try:
                            camera.release()
                        except Exception:
                            pass
                    try:
                        # Recreate the DXFactory singleton from scratch so the
                        # next attempt gets fresh DXGI adapters, D3D devices,
                        # and IDXGIOutput1 pointers. On GPU-PV VMs the COM
                        # interfaces cached at import time can go permanently
                        # stale — clearing just _camera_instances reuses the
                        # same broken output pointers.
                        _factory = getattr(bettercam, '__factory')
                        _factory._camera_instances.clear()
                        _DXF = type(_factory)
                        _DXF._instances.pop(_DXF, None)
                        setattr(bettercam, '__factory', _DXF())
                    except Exception:
                        pass
                    if attempt < self.BETTERCAM_TEST_RETRIES - 1:
                        time.sleep(self.BETTERCAM_TEST_DELAY)

            print('[Capture] bettercam failed after all retries')
            print('[Capture] Falling back to next backend...')

            # Try WGC fallback — inject into module globals so _WGCCamera can use them
            try:
                import windows_capture as _wc
                global WindowsCapture, Frame, InternalCaptureControl
                WindowsCapture = _wc.WindowsCapture
                Frame = _wc.Frame
                InternalCaptureControl = _wc.InternalCaptureControl
                camera = _WGCCamera()
                camera.start()
                self.camera = camera
                _CAPTURE_BACKEND = 'wgc'
                print('[Capture] Using windows-capture (WGC Desktop Compositor)')
                return
            except Exception as e:
                print(f'[Capture] WGC fallback failed: {e}')

            # mss fallback
            self._fallback_to_mss()

        elif _CAPTURE_BACKEND == 'wgc':
            try:
                self.camera = _WGCCamera()
                self.camera.start()
            except Exception as e:
                print(f'[Capture] WGC runtime failed: {e}')
                self._fallback_to_mss()

        else:
            self._fallback_to_mss()

    def _refresh_window_geometry(self, handle) -> bool | None:
        """Re-measure the live window's client area and update self.window.

        Uses GetClientRect (the actual render area) + ClientToScreen for
        the origin, NOT GetWindowRect — GetWindowRect includes the title
        bar and borders, which vary in thickness independently of the
        game's actual render resolution. Confirmed live: GetWindowRect
        reported 1392x839 on this host while GetClientRect reported
        exactly 1366x768 (the game's real, constant render size) — the
        "resolution drift" chased earlier this session was largely this
        measurement bug, not the game actually rendering at different
        sizes. The window's screen *position* can still change mid-session
        (user drags it), so left/top are re-measured every call regardless.

        Returns:
            True if width/height changed since the last measurement
            (callers should treat cached minimap corners as stale and
            re-calibrate), False if unchanged, None if the window is gone
            (degenerate rect — caller should not trust self.window and
            should fall back to waiting for the window again).
        """
        client_rect = wintypes.RECT()
        if not user32.GetClientRect(handle, ctypes.pointer(client_rect)):
            return None
        width = client_rect.right - client_rect.left
        height = client_rect.bottom - client_rect.top
        if width <= 0 or height <= 0:
            return None

        origin = wintypes.POINT(0, 0)
        if not user32.ClientToScreen(handle, ctypes.pointer(origin)):
            return None
        left = max(0, origin.x)
        top = max(0, origin.y)

        width = max(width, _MINIMAP_BORDER_MIN_SIZE)
        height = max(height, _MINIMAP_BORDER_MIN_SIZE)
        size_changed = (width != self.window['width']
                         or height != self.window['height'])

        self.window['left'] = left
        self.window['top'] = top
        self.window['width'] = width
        self.window['height'] = height
        self.window['scale_x'] = width / REFERENCE_WIDTH
        self.window['scale_y'] = height / REFERENCE_HEIGHT

        return size_changed

    def _main(self):
        """Constantly monitors the player's position and in-game events."""

        # Create capture backend with runtime validation
        self._create_backend()

        while True:
            # Wait for the MapleStory game window (not its same-titled error boxes)
            handle = launcher_screen.find_client_window()
            if not handle:
                time.sleep(1)
                continue

            # Calibrate screen capture
            if self._refresh_window_geometry(handle) is None:
                time.sleep(1)
                continue

            # Calibrate by finding the minimap corners
            self.frame = self.screenshot()
            if self.frame is None:
                continue

            # Not in game yet: calibrate provisionally (capture must run for
            # login) without touching the map cache; redo it once in game.
            provisional = not in_game()

            # Try loading cached minimap borders (skip if force recalibrating)
            cached = None
            if not self.force_recalibrate and not provisional:
                cached = self.load_map_cache()

            if cached and not plausible_minimap(*cached):
                print(f"[Capture] Ignoring an implausible cached minimap {cached}")
                cached = None

            if cached:
                mm_tl, mm_br = cached
            else:
                # Detect the minimap panel's bordered rectangle structurally
                frame_height, frame_width = self.frame.shape[:2]
                search_area = self.frame[:frame_height // MINIMAP_SEARCH_H_DIV, :frame_width // MINIMAP_SEARCH_W_DIV]

                bounds = _detect_minimap_bounds(search_area)
                if bounds is None:
                    self.force_recalibrate = False
                    time.sleep(CALIBRATION_RETRY_S)  # not a busy loop while the window is moved/covered
                    continue
                border_tl, border_br = bounds

                mm_tl = (
                    border_tl[0] + MINIMAP_BOTTOM_BORDER,
                    border_tl[1] + MINIMAP_TOP_BORDER
                )
                mm_br = (
                    max(mm_tl[0] + PT_WIDTH, border_br[0] - MINIMAP_BOTTOM_BORDER),
                    max(mm_tl[1] + PT_HEIGHT, border_br[1] - MINIMAP_BOTTOM_BORDER)
                )

            self.force_recalibrate = False

            # Validate coordinates create a valid rectangle
            if (mm_tl[0] >= mm_br[0] or mm_tl[1] >= mm_br[1]):
                continue
            # In game, a box that cannot be a minimap (a window or menu covers
            # the corner) is used only so frames keep flowing: never cached,
            # and measured again every IMPLAUSIBLE_RETRY_S.
            doubtful = not provisional and not plausible_minimap(mm_tl, mm_br)
            if doubtful:
                print(f"[Capture] Minimap box {tuple(mm_tl)}-{tuple(mm_br)} implausible; "
                      f"using it for now, measuring again in {IMPLAUSIBLE_RETRY_S:.0f} s")

            # Extract and validate minimap sample
            minimap_sample = self.frame[mm_tl[1]:mm_br[1], mm_tl[0]:mm_br[0]]
            if minimap_sample.size == 0:
                continue

            # Save to cache only if freshly measured while farming the routine's
            # map; measured elsewhere it is used now and re-measured on start.
            unsaved = not cached and not provisional and (doubtful or not farming())
            if not cached and not provisional and not unsaved:
                self.save_map_cache(mm_tl, mm_br, minimap_sample)

            self.mm_tl = mm_tl
            self.mm_br = mm_br
            self.minimap_ratio = (mm_br[0] - mm_tl[0]) / (mm_br[1] - mm_tl[1])
            self.minimap_sample = minimap_sample
            self.calibrated = True
            print(f"[Capture] Minimap calibrated: tl={tuple(mm_tl)} br={tuple(mm_br)}"
                  f"{' (from cache)' if cached else ''}{' (provisional: not in game)' if provisional else ''}"
                  f"{' (not cached: not farming yet)' if unsaved else ''}")

            in_game_since = None
            calibrated_at = time.perf_counter()
            while True:
                if not self.calibrated:
                    break
                self.stats.tick()
                self.stats.maybe_report(_CAPTURE_BACKEND)
                if not provisional:
                    capture_bench.launch_once_if_requested()  # FUNKYTOWN_CAPTURE_BENCH=<seconds>
                if provisional and in_game():
                    in_game_since = in_game_since or time.perf_counter()
                    if time.perf_counter() - in_game_since >= IN_GAME_SETTLE_S:
                        print("[Capture] In game — recalibrating the minimap")
                        self.calibrated = False
                        break
                if doubtful and time.perf_counter() - calibrated_at >= IMPLAUSIBLE_RETRY_S:
                    self.force_recalibrate = True
                    self.calibrated = False
                    break
                if unsaved and not doubtful and farming():
                    print("[Capture] Farming — measuring the minimap for the routine's map")
                    self.force_recalibrate = True
                    self.calibrated = False
                    break

                # Adaptive frame rate based on bot state (CPU optimization)
                # Use perf_counter (100ns resolution) instead of time.time
                # (15.6ms resolution) for precise frame pacing.
                now = time.perf_counter()
                if config.state_manager.is_active():
                    target_interval = 1.0 / self.TARGET_FPS_ACTIVE
                else:
                    target_interval = 1.0 / self.TARGET_FPS_IDLE

                elapsed = now - self._last_frame_time
                if elapsed < target_interval:
                    time.sleep(target_interval - elapsed)
                self._last_frame_time = time.perf_counter()

                # Re-measure window geometry every tick (not just at
                # calibration) so a dragged/closed window is never stale.
                size_changed = self._refresh_window_geometry(handle)
                if size_changed is None:
                    # Window is gone — fall back to the outer loop, which
                    # waits for it to reappear.
                    self.calibrated = False
                    break
                if size_changed:
                    # Cached minimap corners are pixel coordinates from the
                    # old size and no longer apply — re-run calibration.
                    self.calibrated = False
                    break

                # Take screenshot (bettercam hands back the previous frame
                # object when nothing new arrived; that is not a new sample)
                previous_frame = self.frame
                grabbed_at = time.perf_counter()
                self.frame = self.screenshot()
                if _CAPTURE_BACKEND == 'wgc' and self.image_time is not None:
                    grabbed_at = self.image_time  # when the image arrived, not when we polled
                if self.frame is None:
                    continue
                new_frame = self.frame is not previous_frame
                if new_frame:
                    self.stats.image(grabbed_at)

                # Crop the frame to only show the minimap
                minimap = self.frame[mm_tl[1]:mm_br[1], mm_tl[0]:mm_br[0]]
                if minimap.size == 0:
                    continue

                # Determine the player's position
                player = utils.multi_match(minimap, PLAYER_TEMPLATE, threshold=0.8)
                if player:
                    config.player_pos = utils.convert_to_relative(player[0], minimap)
                    if new_frame:
                        self.stats.sample()
                        self._sample_seq += 1
                        config.player_sample = (float(player[0][0]), float(player[0][1]),
                                                self._sample_seq, grabbed_at, minimap.shape[1])

                # Package display information to be polled by GUI
                self.minimap = {
                    'minimap': minimap,
                    'rune_active': config.bot.rune_active,
                    'rune_pos': config.bot.rune_pos,
                    'player_pos': config.player_pos
                }

                if not self.ready:
                    self.ready = True
                self._frame_count += 1

    def screenshot(self, delay=1):
        try:
            if _CAPTURE_BACKEND in ('bettercam', 'wgc'):
                region = (
                    self.window['left'],
                    self.window['top'],
                    self.window['left'] + self.window['width'],
                    self.window['top'] + self.window['height']
                )
                frame = self.camera.grab(region=region)
                if frame is None:
                    # No new frame since the last grab — usually harmless
                    # (nothing changed on screen). But on some Hyper-V
                    # GPU-PV VMs, DXGI/WGC duplication silently never
                    # produces a real frame at all: grab() keeps returning
                    # None forever without ever raising, so it was never
                    # caught by the exception-based failure counting below
                    # and the bettercam -> WGC -> mss fallback chain never
                    # triggered. Track empty grabs the same way as
                    # exceptions so a genuinely broken backend still falls
                    # back instead of hanging indefinitely.
                    self._screenshot_failures += 1
                    if self._screenshot_failures >= self.MAX_SCREENSHOT_FAILURES:
                        print(f'\n[!] {self._screenshot_failures} consecutive empty '
                              f'grabs on {_CAPTURE_BACKEND}, switching backend...')
                        if self._next_backend():
                            self._screenshot_failures = 0
                        return None
                    return self.frame
                if self._same_image_as_last_grab():
                    # WGC has not delivered a new image: hand back the frame
                    # already converted, so "new frame" checks (identity) and
                    # position timestamps stay honest. Converting again made
                    # a new array every tick: ~60 "new" samples a second of a
                    # ~16 fps image, and the walker read repeats as standstill.
                    return self.frame
            else:
                frame = np.asarray(self.camera.grab(self.window))
            # Convert BGRA→BGR for bettercam/wgc backends so all downstream
            # cv2 calls (COLOR_BGR2GRAY, COLOR_BGR2HSV, etc.) work correctly
            if len(frame.shape) == 3 and frame.shape[2] == 4:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
            self._screenshot_failures = 0
            return frame
        except Exception as e:
            self._screenshot_failures += 1
            if self._screenshot_failures >= self.MAX_SCREENSHOT_FAILURES:
                print(f'\n[!] {self._screenshot_failures} consecutive screenshot '
                      f'failures on {_CAPTURE_BACKEND} ({e})')
                if self._next_backend():
                    self._screenshot_failures = 0
                    return None
            print(f'\n[!] Error while taking screenshot ({e}), '
                  f'retrying in {delay} second' + ('s' if delay != 1 else ''))
            time.sleep(delay)
            return None

    def _same_image_as_last_grab(self):
        """True if the camera reports no new image since the previous grab (WGC only)."""
        info = getattr(self.camera, 'frame_info', None)
        if info is None:
            return False
        frame_id, arrived_at = info()
        if frame_id == self._last_image_id and self.frame is not None:
            return True
        self._last_image_id = frame_id
        self.image_time = arrived_at
        return False

    def get_fresh_player_pos(self):
        """Detect the player's position against a brand-new frame.

        config.player_pos is only updated by the capture loop when the
        player template actually matches that tick — if a frame's match
        fails (mid-animation, momentarily occluded), it silently keeps its
        previous value with no staleness flag. Callers that need the
        player's *current* position for a one-off action (e.g. recording a
        routine point) should use this instead of reading config.player_pos
        directly, since that field can lag behind by one or more frames.

        Returns:
            (x, y) in relative [0, 1] coordinates, or None if the player
            isn't calibrated yet or couldn't be matched in a fresh frame
            (caller should fall back to config.player_pos in that case).
        """
        if not self.calibrated or self.mm_tl is None or self.mm_br is None:
            return None

        frame = self.screenshot()
        if frame is None:
            return None

        minimap = frame[self.mm_tl[1]:self.mm_br[1], self.mm_tl[0]:self.mm_br[0]]
        if minimap.size == 0:
            return None

        player = utils.multi_match(minimap, PLAYER_TEMPLATE, threshold=0.8)
        if not player:
            return None

        return utils.convert_to_relative(player[0], minimap)
