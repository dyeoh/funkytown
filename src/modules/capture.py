"""A module for tracking useful in-game information."""

import atexit
import ctypes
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

# Capture backend: WGC window capture only (windows-capture, CreateForWindow).
#
# Measured 2026-11-30 with src/modules/capture_bench.py on Maple2 (Hyper-V
# GPU-PV, headless 1920x1080) — the other backends were removed:
#   WGC window   30 images/s (all that DWM composes, ~32 Hz), ~3 ms capture->us,
#                1.2 ms copy, lowest CPU (9%)            <- kept
#   WGC monitor  26 images/s, copied the whole monitor per image (2.1 ms, 19% CPU)
#                and put the game at a screen offset (monitor_index, DPI, origins)
#   GDI (mss)    ~30-34 ms per BitBlt even for the 240x72 minimap: too slow
#   DXGI dup     fails on GPU-PV ("access lost"); bettercam crashed there before
# Frames are the game's client area in client pixels, cropped in the callback.
from windows_capture import Frame, InternalCaptureControl, WindowsCapture

_CAPTURE_BACKEND = 'wgc_window'
QPC_TICKS_PER_S = 10_000_000  # Frame.timespan: SystemRelativeTime (QPC) in 100 ns units

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()
dwmapi = ctypes.windll.dwmapi
DWMWA_EXTENDED_FRAME_BOUNDS = 9

# Torn images: on GPU-PV (Maple, Maple2) ~15% of WGC images arrive with 16x8
# tiles of black (on the window image's own grid) — the buffer is read before
# the cross-adapter copy filled it. They broke the menu icon match (stray-window
# ESC presses) and the Lie Detector panel score. Two kinds were seen on Maple
# (2026-11-30): tiles with zero alpha (unwritten memory; a composed window is
# opaque) and opaque (0,0,0) tiles. A tile is torn when it is exactly black now
# but had content in the last accepted image: dark maps stay black in both. If
# most of the image went black at once it is a fade, not a torn copy.
TORN_STRIDE = 4          # alpha check: every 4th pixel in x and y
TILE_W, TILE_H = 16, 8   # GPU tile, aligned to the window image's top-left
TILE_CONTENT_MIN = 16    # brightest channel in a tile that counts as content
FADE_SHARE = 0.5         # more than this share of content tiles black at once: a fade, keep it
TORN_MAX_STREAK = 10     # this many dropped in a row: let one through (never starve the bot)
# The black-tile rule also fired on ~45% of normal farming images on Maple
# (2026-11-30, 15 images/s left): count only, and save samples to logs/debug/torn
# (the flagged image and the one before it) until the rule is narrowed down.
DROP_BLACK_TILES = False
TORN_SAMPLE_EVERY_S = 20.0


def has_unwritten_pixels(client):
    """True if some, not all, pixels of the BGRA image have zero alpha."""
    grid = client[::TORN_STRIDE, ::TORN_STRIDE]
    if grid.size == 0:
        return False
    unwritten = (grid[..., 3] == 0).mean()
    return 0 < unwritten < 1  # all-zero alpha is the window's own convention, not a torn copy


def tile_centres(client, x, y):
    """Brightest channel at the centre pixel of each whole TILE_W x TILE_H tile (rows x cols).

    The tiles sit on the window image's grid; the client starts at (x, y) in it.
    A torn tile is black all over, so its centre is too: only those are checked in full.
    """
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    rows = (client.shape[0] - oy) // TILE_H
    cols = (client.shape[1] - ox) // TILE_W
    centres = client[oy + TILE_H // 2:oy + rows * TILE_H:TILE_H, ox + TILE_W // 2:ox + cols * TILE_W:TILE_W, :3]
    return centres.max(axis=2)


def torn_tiles(client, x, y, centres, previous):
    """Number of tiles exactly black now that had content in ``previous`` (0 for a fade or no history)."""
    if previous is None or previous.shape != centres.shape:
        return 0
    had_content = previous > TILE_CONTENT_MIN
    candidates = np.argwhere((centres == 0) & had_content)
    if len(candidates) > FADE_SHARE * max(1, int(had_content.sum())):
        return 0
    ox, oy = (-x) % TILE_W, (-y) % TILE_H
    went_black = 0
    for row, col in candidates:
        top, left = oy + row * TILE_H, ox + col * TILE_W
        if not client[top:top + TILE_H, left:left + TILE_W, :3].any():
            went_black += 1
    return went_black


class _WGCWindowCamera:
    """WGC capture of one game window (CreateForWindow).

    WGC delivers an image whenever DWM composes the window. The callback crops
    the client area out of the window image (the frame includes the title bar
    and borders) and keeps it with an id and its capture time
    (``Frame.timespan``, the same QPC clock as ``time.perf_counter``).
    ``latest()`` hands back all three under one lock, so an image can never be
    paired with another image's id or time.
    """

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.closed = False
        self._lock = threading.Lock()
        self._frame = None
        self._frame_id = 0
        self._frame_at = None
        self._client = (0, 0, 0, 0)  # x, y, width, height of the client inside the window image
        self._control = None
        self.torn = {'alpha': 0, 'tiles': 0}  # zero-alpha images (dropped) / tiles gone black (counted)
        self._torn_streak = 0
        self._tiles = None  # tile_centres of the last accepted image
        self._last_client = None
        self._last_torn_sample = {}

        capture = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd)

        @capture.event
        def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl):
            x, y, w, h = self._client
            buf = frame.frame_buffer
            if w <= 0 or h <= 0 or buf.shape[0] < y + h or buf.shape[1] < x + w:
                return  # window mid-resize/move: wait for geometry and the next image
            # the buffer is only valid during this callback: copy the client area only
            client = buf[y:y + h, x:x + w].copy()
            if self._skip_torn(client, x, y):
                return  # unwritten tiles: keep the previous image, wait for the next one
            with self._lock:
                self._frame = client
                self._frame_id += 1
                self._frame_at = frame.timespan / QPC_TICKS_PER_S

        @capture.event
        def on_closed():
            self.closed = True

        self._capture = capture

    def _skip_torn(self, client, x, y):
        """True if the image is torn and should be dropped (counted in ``torn``)."""
        tiles = tile_centres(client, x, y)
        kind = None
        if has_unwritten_pixels(client):
            kind = 'alpha'
            self._sample_torn(client, 'torn_alpha')
        elif torn_tiles(client, x, y, tiles, self._tiles):
            kind = 'tiles'
        if kind == 'tiles' and not DROP_BLACK_TILES:
            self.torn['tiles'] += 1
            self._sample_torn(client)
            kind = None
        if kind is not None and self._torn_streak < TORN_MAX_STREAK:
            self.torn[kind] += 1
            self._torn_streak += 1
            return True
        self._torn_streak = 0
        self._tiles = tiles
        self._last_client = client
        return False

    def _sample_torn(self, client, category='torn'):
        """Save a flagged image and the accepted one before it, at most every TORN_SAMPLE_EVERY_S per category.

        'torn': black tiles (count-only rule); 'torn_alpha': zero-alpha images, certainly
        torn, to compare the black-tile geometry of real tears against the flags.
        """
        now = time.perf_counter()
        if now - self._last_torn_sample.get(category, 0.0) < TORN_SAMPLE_EVERY_S or self._last_client is None:
            return
        self._last_torn_sample[category] = now
        from src.common import debug_shots
        stamp = int(now * 1000) % 100000
        debug_shots.save(category, f'{stamp}_b_flagged', np.ascontiguousarray(client[..., :3]), quiet=True)
        debug_shots.save(category, f'{stamp}_a_before', np.ascontiguousarray(self._last_client[..., :3]), quiet=True)

    def set_client(self, x, y, width, height):
        """Where the client area sits inside the window image (set from the window geometry)."""
        self._client = (max(0, x), max(0, y), width, height)

    def start(self):
        """Start the capture on its own thread."""
        if self._control is None:
            self._control = self._capture.start_free_threaded()

    def latest(self):
        """(client BGRA image or None, image id, capture time) as one consistent snapshot."""
        with self._lock:
            return self._frame, self._frame_id, self._frame_at

    def release(self):
        """Stop the capture session."""
        if self._control is not None:
            try:
                self._control.stop()
            except Exception:
                pass
            self._control = None



FRESH_POS_TIMEOUT_S = 0.5
FRESH_POS_POLL_S = 0.005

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

        # Release the capture session before interpreter shutdown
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
        self._cache_routine = self.pending_routine     # one map for this pass's read and write
        return self._map_cache.load(self.window, self._cache_routine)

    def save_map_cache(self, mm_tl, mm_br, minimap_img=None):
        """Save minimap borders and screenshot to cache, for the map load_map_cache last looked up."""
        self._map_cache.save(mm_tl, mm_br, self.window, minimap_img, getattr(self, '_cache_routine', None))

    def minimap_is_saved_one(self):
        """Does the minimap on screen fit the one saved for the routine's map? None: nothing saved or measurable."""
        frame = self.frame
        cached = self._map_cache.load(self.window, self.pending_routine) if frame is not None else None
        measured = self._measured_minimap(frame) if cached else None
        return None if measured is None else same_box(measured, cached)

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

    def _ensure_camera(self, handle):
        """A running window capture of ``handle``; (re)created for a new or closed window.

        Returns False if WGC could not start (retried on the next pass)."""
        camera = self.camera
        if camera is not None and camera.hwnd == handle and not camera.closed:
            return True
        self._release_camera()
        try:
            camera = _WGCWindowCamera(handle)
            self._set_camera_client(camera, handle)
            camera.start()
        except Exception as e:
            print(f'[Capture] WGC window capture could not start ({e}); retrying')
            return False
        self.camera = camera
        self._last_image_id = None
        print(f'[Capture] Using WGC window capture (hwnd {handle})')
        return True

    @staticmethod
    def _set_camera_client(camera, handle):
        """Tell the camera where the client area is inside the captured window image.

        WGC window capture covers the window's visible frame (DWM extended
        frame bounds); the client area starts at the client origin minus that
        frame's origin.
        """
        frame = wintypes.RECT()
        got = dwmapi.DwmGetWindowAttribute(handle, DWMWA_EXTENDED_FRAME_BOUNDS,
                                           ctypes.byref(frame), ctypes.sizeof(frame))
        if got != 0:
            user32.GetWindowRect(handle, ctypes.byref(frame))
        client = wintypes.RECT()
        user32.GetClientRect(handle, ctypes.byref(client))
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(handle, ctypes.byref(origin))
        camera.set_client(origin.x - frame.left, origin.y - frame.top,
                          client.right - client.left, client.bottom - client.top)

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
        if self.camera is not None and self.camera.hwnd == handle:
            self._set_camera_client(self.camera, handle)

        return size_changed

    def _main(self):
        """Constantly monitors the player's position and in-game events."""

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
            if not self._ensure_camera(handle):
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
                self.stats.maybe_report(_CAPTURE_BACKEND, torn=getattr(self.camera, 'torn', None))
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
                if unsaved and not doubtful and farming() and time.perf_counter() - calibrated_at >= MINIMAP_CONFIRM_S:
                    print("[Capture] Farming — measuring the minimap for the routine's map")
                    self.force_recalibrate = True
                    self.calibrated = False
                    break

                # Adaptive frame rate based on bot state (CPU optimization)
                # Use perf_counter (100ns resolution) instead of time.time
                # (15.6ms resolution) for precise frame pacing.
                # One rate in every state: the Lie Detector solve, login and
                # calibration need fresh frames as much as farming does. A tick
                # without a new image is cheap (no copy, no template match).
                now = time.perf_counter()
                target_interval = 1.0 / self.TARGET_FPS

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
                if self.camera is None or self.camera.closed or self.camera.hwnd != handle:
                    self.calibrated = False  # window recreated (client restart): new capture
                    break

                # Latest image (the same object while WGC has no new image: not a new sample)
                previous_frame = self.frame
                self.frame = self.screenshot()
                if self.frame is None:
                    continue
                new_frame = self.frame is not previous_frame
                if not new_frame:
                    continue  # same image as last tick: nothing new to find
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
                    if new_frame:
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

        Returns the same array object while WGC has no new image, so "new
        frame" checks (identity) and position timestamps stay honest; a new
        image is converted once and stamped with its capture time in
        ``self.image_time``.
        """
        if self.camera is None:
            return None
        frame, image_id, captured_at = self.camera.latest()
        if frame is None:
            return None
        if image_id == self._last_image_id and self.frame is not None:
            return self.frame
        self._last_image_id = image_id
        self.image_time = captured_at
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

    def get_fresh_player_pos(self, timeout_s=FRESH_POS_TIMEOUT_S):
        """The player's position on an image newer than the current one.

        config.player_pos keeps its last value when a match fails; callers
        that need the *current* position for a one-off action (recording a
        routine point) use this. It waits for the capture thread to publish
        a newer image instead of grabbing one itself from this thread (which
        used to consume image ids the capture loop then skipped).

        Returns:
            (x, y) in relative [0, 1] coordinates, or None if not calibrated,
            no newer image arrived within ``timeout_s``, or no match.
        """
        if not self.calibrated or self.mm_tl is None or self.mm_br is None:
            return None
        current = self.frame
        deadline = time.perf_counter() + timeout_s
        while self.frame is current and time.perf_counter() < deadline:
            time.sleep(FRESH_POS_POLL_S)
        frame = self.frame
        if frame is None or frame is current:
            return None

        minimap = frame[self.mm_tl[1]:self.mm_br[1], self.mm_tl[0]:self.mm_br[0]]
        if minimap.size == 0:
            return None

        player = find_player(minimap)
        if player is None:
            return None

        return utils.convert_to_relative(player, minimap)
