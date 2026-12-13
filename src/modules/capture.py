"""A module for tracking useful in-game information."""

import atexit
import ctypes
import threading
import time

import cv2
import numpy as np
from maple_core.timing import Deadline
from maple_vision.capture.service import CaptureService
from maple_vision.capture.wgc import WgcWindowBackend
from maple_vision.frames import FrameBuffer

from src.common import config, utils
from src.common.bot_state import BotState
from src.login.launcher_screen import launcher_screen
from src.modules.capture_stats import CaptureStats
from src.modules.map_cache import MapCache

# Capture is done by maple_vision's capture service (WGC window capture, ADR-0004):
# it finds nothing itself, drops unwritten images, converts to BGR and publishes
# read-only frames into a FrameBuffer. The Capture class below is the legacy bot's
# adapter over it (ADR-0009): it waits on that buffer and keeps what the rest of the
# legacy bot reads (frame, image_time, window, stats) plus the minimap calibration and
# the player match, which move to maple_vision in roadmap R2.
#
# Why WGC window capture only, measured 2026-11-30 on Maple2 (Hyper-V GPU-PV):
#   WGC window   30 images/s (all that DWM composes, ~32 Hz), ~3 ms capture->us,
#                1.2 ms copy, lowest CPU (9%)            <- kept
#   WGC monitor  26 images/s, copied the whole monitor per image (2.1 ms, 19% CPU)
#   GDI (mss)    ~30-34 ms per BitBlt even for the 240x72 minimap: too slow
#   DXGI dup     fails on GPU-PV ("access lost")
_CAPTURE_BACKEND = 'wgc_window'  # the name the per-minute report has always used
FRAME_WAIT_S = 0.1    # the loop waits this long for a new image, then runs its timers anyway
WINDOW_WAIT_S = 1.0   # pause while there is no game window (or it is minimised)

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


FRESH_POS_TIMEOUT_S = 0.5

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
# The border found from its straight sides, when it is not a closed ring: the
# mouse cursor parked at the top-left lies on its top line, and the cursor's
# dark outline cuts the line in two (Maple2 2026-12-13: no box found, and the
# bot farmed on the previous map's cached one).
_SIDE_MIN_PX = 40          # a left or right side: a bright column run this long
_SIDE_ALIGN_PX = 3         # the two sides end within this of each other ...
_SIDE_TOP_SLACK_PX = 20    # ... and start within this: the cursor may cover the top of one of them
_LINE_REACH_PX = 3         # the top/bottom line starts within this beyond the sides' ends (rounded corners)
_LINE_COVER_MIN = 0.6      # share of a top/bottom line that must be bright (the rest may be covered)

# The player's symbol on the minimap
PLAYER_TEMPLATE = cv2.imread('assets/detection/minimap/player.png', 0)
PT_HEIGHT, PT_WIDTH = PLAYER_TEMPLATE.shape

# The player's minimap marker, the game's own sprite (Map/MapHelper.img/minimap/user,
# BGRA). It is drawn on top of every other marker, but Kanna's summon diamonds next
# to it spoil the 10x10 grey template (which includes the pixels around the dot):
# Maple2 lost ~23% of position samples. Matching only the sprite's own pixels (its
# alpha as the mask) finds it in all 600 recorded minimaps (2026-11-30): true dot
# correlation >= 0.98 and error <= 6.8e7; anything else <= 0.865 and >= 4.5e8.
PLAYER_SPRITE = cv2.imread('assets/game/map.minimap.user.png', cv2.IMREAD_UNCHANGED)
PLAYER_MATCH_MIN = 0.93
PLAYER_ERROR_MAX = 1.7e8     # masked squared difference per masked value


_PLAYER_SPRITE_CACHE = {}


def _player_sprite():
    """(BGR float32, 3-channel mask float32) of the marker at the client's scale (built once per scale)."""
    sprite = utils.scale_template(PLAYER_SPRITE)
    key = (id(sprite), sprite.shape)
    if key not in _PLAYER_SPRITE_CACHE:
        bgr = np.ascontiguousarray(sprite[..., :3]).astype(np.float32)
        mask = cv2.merge([sprite[..., 3]] * 3).astype(np.float32)
        _PLAYER_SPRITE_CACHE.clear()
        _PLAYER_SPRITE_CACHE[key] = (bgr, mask, sprite)   # keep the sprite: its id stays valid
    return _PLAYER_SPRITE_CACHE[key][:2]


def find_player(minimap):
    """(x, y) centre of the player's marker in the minimap image, or None."""
    if PLAYER_SPRITE is None:
        found = utils.multi_match(minimap, PLAYER_TEMPLATE, threshold=0.8)
        return found[0] if found else None
    bgr, mask = _player_sprite()
    h, w = bgr.shape[:2]
    if minimap.shape[0] < h or minimap.shape[1] < w:
        return None
    image = minimap.astype(np.float32)
    corr = cv2.matchTemplate(image, bgr, cv2.TM_CCORR_NORMED, mask=mask)
    corr[~np.isfinite(corr)] = 0
    _, score, _, (x, y) = cv2.minMaxLoc(corr)
    if score < PLAYER_MATCH_MIN:
        return None
    error = cv2.matchTemplate(image[y:y + h, x:x + w], bgr, cv2.TM_SQDIFF, mask=mask)[0, 0]
    if not np.isfinite(error) or error / np.count_nonzero(mask) > PLAYER_ERROR_MAX:
        return None
    sub_x, sub_y = utils._subpixel_refine(corr, y, x)
    return sub_x + w // 2, sub_y + h // 2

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


# A minimap (inside its border) is never smaller than this; real ones measure
# 166x71 px and up. A smaller box is an icon or a window covering the corner
# (Maple2 cached a 30x30 box right after login, 2026-11-29).
MINIMAP_MIN_W, MINIMAP_MIN_H = 120, 50
# The minimap sits under the map-name header (its top is at y 68-71); a box
# reaching the top of the screen is a login panel or another window.
MINIMAP_MIN_TOP, MINIMAP_MAX_H = 40, 220
# It is docked at the left edge (outer border x ~7). Maple 2026-11-30 cached a
# 130x133 box of scenery at x 478 while the real border was covered.
MINIMAP_MAX_LEFT = 40
# A fresh box is cached only when a second measurement this much later agrees
# (within MINIMAP_SAME_PX): one covered or torn frame must not be saved.
MINIMAP_CONFIRM_S, MINIMAP_SAME_PX = 1.0, 3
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
    return mm_tl[1] >= MINIMAP_MIN_TOP and mm_tl[0] <= MINIMAP_MAX_LEFT


def same_box(a, b):
    """True if two (top_left, bottom_right) boxes agree within MINIMAP_SAME_PX."""
    if a is None or b is None:
        return False
    return all(abs(p - q) <= MINIMAP_SAME_PX for pa, pb in zip(a, b) for p, q in zip(pa, pb))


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


def _detect_minimap_bounds(search_area, accept=None):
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
    :param accept:       optional ``accept(top_left, bottom_right)`` filter;
                         in game only plausible minimap boxes are taken, so
                         the map emblem or scenery never wins when the real
                         border is covered for a frame.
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
        if accept is not None and not accept((x, y), (x + w, y + h)):
            continue

        if bbox_area > best_area:
            best_area = bbox_area
            best = (x, y, w, h)

    if best is None:
        return _bounds_by_sides(mask > 0, accept)

    x, y, w, h = best
    return (x, y), (x + w, y + h)


def _bounds_by_sides(bright, accept=None):
    """The largest box whose left and right sides and most of whose top and bottom lines are bright.

    For a border that is not a closed ring because something lies on one of
    its lines. Same outer-edge coordinates as the contour's bounding box.
    Only for the docked minimap: its left side is within MINIMAP_MAX_LEFT.
    A side covered in its middle (neither part _SIDE_MIN_PX long) is not found.
    """
    sides = [(x, top, bottom) for x in range(bright.shape[1])
             for top, bottom in _runs(bright[:, x]) if bottom - top >= _SIDE_MIN_PX]
    best, best_area = None, 0
    for left, left_top, left_bottom in sides:
        if left > MINIMAP_MAX_LEFT:
            break                              # sides are in x order: no docked left side further right
        for right, right_top, right_bottom in sides:
            if right - left < MINIMAP_MIN_W or abs(left_bottom - right_bottom) > _SIDE_ALIGN_PX:
                continue
            if abs(left_top - right_top) > _SIDE_TOP_SLACK_PX:
                continue
            box = _box_between(bright, left, right, min(left_top, right_top), max(left_bottom, right_bottom))
            if box is None or (accept is not None and not accept(*box)):
                continue
            area = (box[1][0] - box[0][0]) * (box[1][1] - box[0][1])
            if area > best_area:
                best, best_area = box, area
    return best


def _box_between(bright, left, right, top, bottom):
    """((left, top line), (right + 1, bottom line + 1)) for sides from TOP to BOTTOM (exclusive), or None.

    Each line is the bright rows that begin within _LINE_REACH_PX beyond
    the sides' ends, out to the last such row in a row: a bright row
    further out that is not part of the line is not taken.
    """
    top_line = _line_edge(bright, top - 1, -1, left, right)
    bottom_line = _line_edge(bright, bottom, 1, left, right)
    if top_line is None or bottom_line is None:
        return None
    return (left, top_line), (right + 1, bottom_line + 1)


def _line_edge(bright, start, step, left, right):
    """The outermost row of the bright line met going from START by STEP, or None if none begins in reach."""
    row = start
    for _ in range(_LINE_REACH_PX):
        if _covered(bright, row, left, right):
            break
        row += step
    else:
        return None
    while _covered(bright, row + step, left, right):
        row += step
    return row


def _covered(bright, row, left, right):
    if not 0 <= row < bright.shape[0]:
        return False
    return bright[row, left:right + 1].mean() >= _LINE_COVER_MIN


def _runs(line):
    """[(start, end)] of the runs of True in a 1-D array (end exclusive)."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))


def _inside_border(border_tl, border_br):
    """The minimap picture's box inside the border whose outer edge is BORDER_TL..BORDER_BR."""
    mm_tl = (border_tl[0] + MINIMAP_BOTTOM_BORDER, border_tl[1] + MINIMAP_TOP_BORDER)
    mm_br = (max(mm_tl[0] + PT_WIDTH, border_br[0] - MINIMAP_BOTTOM_BORDER),
             max(mm_tl[1] + PT_HEIGHT, border_br[1] - MINIMAP_BOTTOM_BORDER))
    return mm_tl, mm_br


def _unsaved_reason(unsaved, doubtful, fresh):
    if not unsaved:
        return ''
    if doubtful:
        return ' (not cached: implausible)'
    if fresh:
        return ' (not cached yet: confirming)'
    return ' (not cached: not farming yet)'


class Capture:
    """
    A class that tracks player position and various in-game events. It constantly updates
    the config module with information regarding these events. It also annotates and
    displays the minimap in a pop-up window.
    """

    # Target FPS for capture (reduces CPU when bot is idle)
    TARGET_FPS = 60  # loop rate; WGC delivers what DWM composes (~30/s on the GPU-PV VMs)

    # Consecutive screenshot failures before switching to the next backend

    def __init__(self):
        """Initializes this Capture object's main thread."""

        config.capture = self

        self.frame = None
        self.minimap = {}
        self.minimap_ratio = 1
        self.minimap_sample = None
        self._fresh_box = None  # last fresh in-game measurement, cached once a second one agrees
        self.frames = FrameBuffer()  # every frame: wait on it for the next one instead of polling
        self.service = CaptureService(self._open_backend, self.frames)
        self._seq = 0        # seq of the frame in self.frame
        self._stale_seq = 0  # frames up to this seq came from a capture session that has ended
        self._session = 0    # the capture session the current calibration was made in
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
        self.image_time = None      # capture time of the current image (the bot's clock), else None
        self.stats = CaptureStats()  # per-minute images/s and image age (logged, /status 'capture')

        self.ready = False
        self.calibrated = False
        self.mm_tl = None
        self.mm_br = None
        self.force_recalibrate = False
        self._map_cache = MapCache()
        # The routine about to be loaded (a character swap, a reload): until it is, the
        # map cache is read and written under ITS map, not under the one still loaded.
        self.pending_routine = None
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        # End the capture session before interpreter shutdown
        atexit.register(self.service.stop)

    def _open_backend(self):
        """A capture of the game window for the service, or None while there is no game window."""
        handle = launcher_screen.find_client_window()  # not its same-titled error boxes
        if not handle:
            return None
        return WgcWindowBackend(handle)

    def torn_counts(self):
        """{'alpha': unwritten images dropped so far, 'tiles': 0}.

        The keys are the per-minute report's. The black-tile rule is no longer run per
        image (it misjudged 45% of normal images), so 'tiles' stays 0.
        """
        return {'alpha': self.service.unwritten_dropped, 'tiles': 0}

    def _take(self, frame):
        """Make FRAME the current image: the same array object until the next new one."""
        self.frame = frame.image
        self.image_time = frame.captured_at
        self._seq = frame.seq

    def start(self):
        """Starts this Capture's thread."""

        print('\n[~] Started video capture')
        self.service.start()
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
        self._cache_routine = self.pending_routine     # one map for this pass's read and write
        return self._map_cache.load(self.window, self._cache_routine)

    def save_map_cache(self, mm_tl, mm_br, minimap_img=None):
        """Save minimap borders and screenshot to cache, for the map load_map_cache last looked up."""
        self._map_cache.save(mm_tl, mm_br, self.window, minimap_img, getattr(self, '_cache_routine', None))

    def _cache_on_screen(self, cached, frame):
        """CACHED (a box or None) if the screen does not show another minimap, else None.

        The cache is trusted only while the screen agrees: a box saved for
        another map, or from before the game changed the panel, shows here.
        A screen on which no minimap can be measured (covered) keeps it.
        """
        if not cached or frame is None:
            return cached
        measured = self._measured_minimap(frame)
        if measured is None or same_box(measured, cached):
            return cached
        print(f"[Capture] Cached minimap {cached} is not the one on screen {measured}: measuring anew")
        return None

    def _measured_minimap(self, frame):
        """The minimap box (inside its border) measured on FRAME, only if it can be a minimap; else None."""
        frame_height, frame_width = frame.shape[:2]
        search_area = frame[:frame_height // MINIMAP_SEARCH_H_DIV, :frame_width // MINIMAP_SEARCH_W_DIV]
        bounds = _detect_minimap_bounds(search_area, accept=plausible_minimap)
        if bounds is None:
            return None
        return _inside_border(*bounds)

    def _refresh_window(self) -> bool | None:
        """Update self.window from the capture service's measurement of the client area.

        The service measures the client area itself (GetClientRect + ClientToScreen,
        never the outer window rect, whose borders vary). The window's screen
        position can change mid-session (the user drags it), so it is taken anew
        on every call. self.window is replaced as a whole, never changed key by
        key: other threads read it.

        Returns:
            True if width/height changed since the last measurement
            (callers should treat cached minimap corners as stale and
            re-calibrate), False if unchanged, None while there is no client
            area (window gone or minimised: the caller should fall back to
            waiting for the window again).
        """
        geometry = self.service.geometry
        if geometry is None:
            return None
        width = max(geometry.width, _MINIMAP_BORDER_MIN_SIZE)
        height = max(geometry.height, _MINIMAP_BORDER_MIN_SIZE)
        size_changed = (width != self.window['width']
                        or height != self.window['height'])
        self.window = {
            'left': max(0, geometry.screen_left),
            'top': max(0, geometry.screen_top),
            'width': width,
            'height': height,
            'scale_x': width / REFERENCE_WIDTH,
            'scale_y': height / REFERENCE_HEIGHT,
        }
        return size_changed

    def _main(self):
        """Constantly monitors the player's position and in-game events."""

        while True:
            # Wait for the game window: the capture service looks for it and measures it
            if self._refresh_window() is None:
                time.sleep(WINDOW_WAIT_S)
                continue

            # Calibrate by finding the minimap corners, on an image of this capture session
            frame = self.frames.wait_newer(self._stale_seq, Deadline.after(WINDOW_WAIT_S))
            if frame is None:
                continue
            self._take(frame)
            self._session = self.service.sessions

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
            cached = self._cache_on_screen(cached, self.frame)

            if cached:
                mm_tl, mm_br = cached
            else:
                # Detect the minimap panel's bordered rectangle structurally
                frame_height, frame_width = self.frame.shape[:2]
                search_area = self.frame[:frame_height // MINIMAP_SEARCH_H_DIV, :frame_width // MINIMAP_SEARCH_W_DIV]

                bounds = None
                if not provisional:
                    bounds = _detect_minimap_bounds(search_area, accept=plausible_minimap)
                if bounds is None:
                    # Nothing plausible (covered, or not in game): any box keeps
                    # frames flowing; in game it is doubtful (never cached).
                    bounds = _detect_minimap_bounds(search_area)
                if bounds is None:
                    self.force_recalibrate = False
                    time.sleep(CALIBRATION_RETRY_S)  # not a busy loop while the window is moved/covered
                    continue
                mm_tl, mm_br = _inside_border(*bounds)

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
            # map and a second measurement agrees; measured elsewhere it is
            # used now and re-measured on start.
            fresh = not cached and not provisional and not doubtful and farming()
            confirmed = fresh and same_box(self._fresh_box, (mm_tl, mm_br))
            self._fresh_box = (tuple(mm_tl), tuple(mm_br)) if fresh else None
            unsaved = not cached and not provisional and not confirmed
            if confirmed:
                self.save_map_cache(mm_tl, mm_br, minimap_sample)

            self.mm_tl = mm_tl
            self.mm_br = mm_br
            self.minimap_ratio = (mm_br[0] - mm_tl[0]) / (mm_br[1] - mm_tl[1])
            self.minimap_sample = minimap_sample
            self.calibrated = True
            print(f"[Capture] Minimap calibrated: tl={tuple(mm_tl)} br={tuple(mm_br)}"
                  f"{' (from cache)' if cached else ''}{' (provisional: not in game)' if provisional else ''}"
                  f"{_unsaved_reason(unsaved, doubtful, fresh)}")

            in_game_since = None
            calibrated_at = time.perf_counter()
            while True:
                if not self.calibrated:
                    break
                self.stats.tick()
                self.stats.maybe_report(_CAPTURE_BACKEND, torn=self.torn_counts())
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
                if unsaved and not doubtful and farming() and time.perf_counter() - calibrated_at >= MINIMAP_CONFIRM_S:
                    print("[Capture] Farming — measuring the minimap for the routine's map")
                    self.force_recalibrate = True
                    self.calibrated = False
                    break

                # Wait for the next image. On a timeout the timers above have still run: a
                # minimised or covered window delivers nothing, and they must not stall.
                # One wait in every state: the Lie Detector solve, login and calibration
                # need fresh frames as much as farming does.
                frame = self.frames.wait_newer(self._seq, Deadline.after(FRAME_WAIT_S))

                # Window geometry on every turn (not just at calibration), so a
                # dragged or closed window is never stale.
                size_changed = self._refresh_window()
                if size_changed is None:
                    # Window is gone or minimised: fall back to the outer loop,
                    # which waits for it to reappear.
                    self.calibrated = False
                    break
                if size_changed:
                    # Cached minimap corners are pixel coordinates from the
                    # old size and no longer apply: re-run calibration.
                    self.calibrated = False
                    break
                if self.service.sessions != self._session:
                    self._stale_seq = self._seq  # window recreated (client restart): calibrate on the new capture
                    self.calibrated = False
                    break

                if frame is None:
                    continue  # no new image this turn: nothing new to find
                self._take(frame)
                grabbed_at = self.image_time  # when WGC captured it (QPC clock)
                self.stats.image(grabbed_at)

                # Crop the frame to only show the minimap
                minimap = self.frame[mm_tl[1]:mm_br[1], mm_tl[0]:mm_br[0]]
                if minimap.size == 0:
                    continue

                # Determine the player's position
                player = find_player(minimap)
                if player is not None:
                    config.player_pos = utils.convert_to_relative(player, minimap)
                    self.stats.sample()
                    self._sample_seq += 1
                    config.player_sample = (float(player[0]), float(player[1]),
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
        """The latest client image as BGR, or None before the first image.

        The array is shared and read-only: copy it before drawing on it. It is the
        same object until the capture publishes a new image.
        """
        frame = self.frames.latest()
        if frame is None:
            return None
        return frame.image

    def get_fresh_player_pos(self, timeout_s=FRESH_POS_TIMEOUT_S):
        """The player's position on an image newer than the current one.

        config.player_pos keeps its last value when a match fails; callers
        that need the *current* position for a one-off action (recording a
        routine point) use this. It waits for the capture thread to publish
        a newer image (FrameBuffer.wait_newer) instead of polling.

        Returns:
            (x, y) in relative [0, 1] coordinates, or None if not calibrated,
            no newer image arrived within ``timeout_s``, or no match.
        """
        if not self.calibrated or self.mm_tl is None or self.mm_br is None:
            return None
        newer = self.frames.wait_newer(self._seq, Deadline.after(timeout_s))
        if newer is None:
            return None
        frame = newer.image

        minimap = frame[self.mm_tl[1]:self.mm_br[1], self.mm_tl[0]:self.mm_br[0]]
        if minimap.size == 0:
            return None

        player = find_player(minimap)
        if player is None:
            return None

        return utils.convert_to_relative(player, minimap)
