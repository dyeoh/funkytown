# ruff: noqa: E501 (verbatim legacy lines)
"""Frozen copy of the legacy minimap code, for parity tests only.

Copied from ``legacy-baseline`` (main @ c59e09e6): the border finder, the plausibility
rules and ``find_player`` of ``src/modules/capture.py``, ``_subpixel_refine`` of
``src/common/utils.py`` and the map cache of ``src/modules/map_cache.py``. The legacy
copies were deleted when the legacy bot adopted ``maple_vision.minimap`` (ADR-0009);
this file keeps what they did, so ``test_minimap_parity.py`` can go on comparing the
new code with it. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except where a line is marked ``# reference:``: the marker sprite is loaded
from a path given by the test (legacy read it relative to the working directory and
scaled it to the client; here the client is always the reference size), and the map
cache takes its folder and map name as arguments (legacy took them from globals).

``CalibrationLoop`` is not a copy but a transcription: the calibration part of
``Capture._main``, which ran as two nested loops on its own thread, written as one
call per frame with the same statements in the same order. Where the legacy loop slept
or waited for a frame, the transcription returns and is called again.
"""

import json
import os

import cv2
import numpy as np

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

PLAYER_SPRITE = None  # reference: set by load_sprite()
PT_HEIGHT, PT_WIDTH = 10, 10  # reference: the size of the grey template assets/detection/minimap/player.png
PLAYER_MATCH_MIN = 0.93
PLAYER_ERROR_MAX = 1.7e8     # masked squared difference per masked value


def load_sprite(path):
    """reference: legacy read 'assets/game/map.minimap.user.png' at import."""
    global PLAYER_SPRITE
    PLAYER_SPRITE = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    _PLAYER_SPRITE_CACHE.clear()
    return PLAYER_SPRITE


_PLAYER_SPRITE_CACHE = {}


def _player_sprite():
    """(BGR float32, 3-channel mask float32) of the marker at the client's scale (built once per scale)."""
    sprite = PLAYER_SPRITE  # reference: was utils.scale_template(PLAYER_SPRITE), the identity at the reference size
    key = (id(sprite), sprite.shape)
    if key not in _PLAYER_SPRITE_CACHE:
        bgr = np.ascontiguousarray(sprite[..., :3]).astype(np.float32)
        mask = cv2.merge([sprite[..., 3]] * 3).astype(np.float32)
        _PLAYER_SPRITE_CACHE.clear()
        _PLAYER_SPRITE_CACHE[key] = (bgr, mask, sprite)   # keep the sprite: its id stays valid
    return _PLAYER_SPRITE_CACHE[key][:2]


def _subpixel_refine(result, py, px):
    """
    Parabolic sub-pixel refinement around a correlation peak.
    Fits a parabola to the 3-point neighborhood in X and Y independently,
    returning the sub-pixel offset of the true peak.

    This is a standard CV technique (used in optical flow, stereo, feature detection)
    that costs ~6 float ops and yields ~0.1-0.3 pixel accuracy.

    :param result:  The correlation matrix from cv2.matchTemplate.
    :param py:      The integer Y coordinate of the peak.
    :param px:      The integer X coordinate of the peak.
    :return:        (sub_x, sub_y) — refined floating-point coordinates.
    """
    h, w = result.shape
    sub_x, sub_y = float(px), float(py)

    # Refine X: fit parabola to (px-1, px, px+1)
    if 0 < px < w - 1:
        left = float(result[py, px - 1])
        center = float(result[py, px])
        right = float(result[py, px + 1])
        denom = 2.0 * (left - 2.0 * center + right)
        if abs(denom) > 1e-7:
            sub_x = px - (left - right) / denom

    # Refine Y: fit parabola to (py-1, py, py+1)
    if 0 < py < h - 1:
        top = float(result[py - 1, px])
        center = float(result[py, px])
        bottom = float(result[py + 1, px])
        denom = 2.0 * (top - 2.0 * center + bottom)
        if abs(denom) > 1e-7:
            sub_y = py - (top - bottom) / denom

    return sub_x, sub_y


def find_player(minimap):
    """(x, y) centre of the player's marker in the minimap image, or None."""
    bgr, mask = _player_sprite()  # reference: the grey-template fallback for a missing sprite is left out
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
    sub_x, sub_y = _subpixel_refine(corr, y, x)
    return sub_x + w // 2, sub_y + h // 2



def convert_to_relative(point, frame, minimap_ratio):
    """reference: src/common/utils.py, with config.capture.minimap_ratio as an argument."""
    x = float(point[0]) / frame.shape[1]
    y = float(point[1]) / minimap_ratio / frame.shape[0]
    return x, y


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


# --- src/modules/map_cache.py -------------------------------------------------------------

DETECTOR_VERSION = 5  # 5: docked at the left edge, two agreeing measurements (Maple cached scenery)


class MapCache:
    """Loads/saves cached minimap corner coordinates, one file per map."""

    def __init__(self, maps_dir):  # reference: legacy used os.path.join('resources', 'maps')
        self.maps_dir = str(maps_dir)

    def load(self, window: dict, map_name):  # reference: legacy derived map_name from the routine path
        if not map_name:
            return None

        cache_path = os.path.join(self.maps_dir, f'{map_name}.json')
        if not os.path.exists(cache_path):
            return None

        try:
            with open(cache_path) as f:
                data = json.load(f)

            if data.get('detector_version') != DETECTOR_VERSION:
                return None

            mm_tl = tuple(data['mm_tl'])
            mm_br = tuple(data['mm_br'])

            # Invalidate if window dimensions changed
            cached_w = data.get('window_width')
            cached_h = data.get('window_height')
            if cached_w and cached_h and (
                cached_w != window['width'] or cached_h != window['height']
            ):
                return None

            if mm_tl[0] >= mm_br[0] or mm_tl[1] >= mm_br[1]:
                return None

            return mm_tl, mm_br
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    def save(self, mm_tl, mm_br, window: dict, map_name, minimap_img=None):
        if not map_name:
            return

        maps_dir = self.maps_dir
        os.makedirs(maps_dir, exist_ok=True)

        cache_path = os.path.join(maps_dir, f'{map_name}.json')
        data = {
            'detector_version': DETECTOR_VERSION,
            'mm_tl': list(mm_tl),
            'mm_br': list(mm_br),
            'window_width': window['width'],
            'window_height': window['height']
        }

        with open(cache_path, 'w') as f:
            json.dump(data, f, indent=2)

        if minimap_img is not None:
            screenshot_path = os.path.join(maps_dir, f'{map_name}_minimap.png')
            cv2.imwrite(screenshot_path, minimap_img)


# --- Capture._main, the calibration part, as one call per frame ----------------------------


class CalibrationLoop:
    """What ``Capture._main`` decided about the minimap, frame by frame.

    ``step`` is given the newest frame and what the legacy loop read from globals at
    that moment (``in_game()``, ``farming()``, the map name, the clock). It returns the
    calibration in force afterwards as ``(mm_tl, mm_br, kind)`` or None, where kind is
    'cached', 'provisional', 'doubtful' or 'measured'.
    """

    def __init__(self, map_cache):
        self._map_cache = map_cache
        self.calibrated = False
        self.force_recalibrate = False
        self._fresh_box = None
        self.mm_tl = self.mm_br = None
        self.kind = None
        self.saves = 0
        self._retry_at = 0.0  # reference: stands for time.sleep(CALIBRATION_RETRY_S) before the next attempt

    def step(self, frame, in_game, farming, map_name, now):
        if self.calibrated:
            self._timers(in_game, farming, now)
        if not self.calibrated:
            if now < self._retry_at:
                return None
            self._calibrate(frame, in_game, farming, map_name, now)
        if not self.calibrated:
            return None
        return self.mm_tl, self.mm_br, self.kind

    def _timers(self, in_game, farming, now):
        """The top of the inner loop."""
        provisional, doubtful, unsaved = self._provisional, self._doubtful, self._unsaved
        if provisional and in_game:
            self._in_game_since = self._in_game_since or now
            if now - self._in_game_since >= IN_GAME_SETTLE_S:
                self.calibrated = False
                return
        if doubtful and now - self._calibrated_at >= IMPLAUSIBLE_RETRY_S:
            self.force_recalibrate = True
            self.calibrated = False
            return
        if unsaved and not doubtful and farming and now - self._calibrated_at >= MINIMAP_CONFIRM_S:
            self.force_recalibrate = True
            self.calibrated = False
            return

    def _calibrate(self, frame, in_game, farming, map_name, now):
        """One pass of the outer loop."""
        window = {'width': frame.shape[1], 'height': frame.shape[0]}

        # Not in game yet: calibrate provisionally (capture must run for
        # login) without touching the map cache; redo it once in game.
        provisional = not in_game

        # Try loading cached minimap borders (skip if force recalibrating)
        cached = None
        if not self.force_recalibrate and not provisional:
            cached = self._map_cache.load(window, map_name)

        if cached and not plausible_minimap(*cached):
            cached = None
        cached = self._cache_on_screen(cached, frame)

        if cached:
            mm_tl, mm_br = cached
        else:
            # Detect the minimap panel's bordered rectangle structurally
            frame_height, frame_width = frame.shape[:2]
            search_area = frame[:frame_height // MINIMAP_SEARCH_H_DIV, :frame_width // MINIMAP_SEARCH_W_DIV]

            bounds = None
            if not provisional:
                bounds = _detect_minimap_bounds(search_area, accept=plausible_minimap)
            if bounds is None:
                # Nothing plausible (covered, or not in game): any box keeps
                # frames flowing; in game it is doubtful (never cached).
                bounds = _detect_minimap_bounds(search_area)
            if bounds is None:
                self.force_recalibrate = False
                self._retry_at = now + CALIBRATION_RETRY_S
                return
            mm_tl, mm_br = _inside_border(*bounds)

        self.force_recalibrate = False

        # Validate coordinates create a valid rectangle
        if (mm_tl[0] >= mm_br[0] or mm_tl[1] >= mm_br[1]):
            return
        # In game, a box that cannot be a minimap (a window or menu covers
        # the corner) is used only so frames keep flowing: never cached,
        # and measured again every IMPLAUSIBLE_RETRY_S.
        doubtful = not provisional and not plausible_minimap(mm_tl, mm_br)

        # Extract and validate minimap sample
        minimap_sample = frame[mm_tl[1]:mm_br[1], mm_tl[0]:mm_br[0]]
        if minimap_sample.size == 0:
            return

        # Save to cache only if freshly measured while farming the routine's
        # map and a second measurement agrees; measured elsewhere it is
        # used now and re-measured on start.
        fresh = not cached and not provisional and not doubtful and farming
        confirmed = fresh and same_box(self._fresh_box, (mm_tl, mm_br))
        self._fresh_box = (tuple(mm_tl), tuple(mm_br)) if fresh else None
        unsaved = not cached and not provisional and not confirmed
        if confirmed:
            self._map_cache.save(mm_tl, mm_br, window, map_name, minimap_sample)
            self.saves += 1

        self.mm_tl = tuple(mm_tl)
        self.mm_br = tuple(mm_br)
        self.calibrated = True
        self.kind = 'cached' if cached else 'provisional' if provisional else 'doubtful' if doubtful else 'measured'
        self._provisional, self._doubtful, self._unsaved = provisional, doubtful, unsaved

        self._in_game_since = None
        self._calibrated_at = now

    def _cache_on_screen(self, cached, frame):
        """CACHED (a box or None) if the screen does not show another minimap, else None."""
        if not cached or frame is None:
            return cached
        measured = self._measured_minimap(frame)
        if measured is None or same_box(measured, cached):
            return cached
        return None

    def _measured_minimap(self, frame):
        """The minimap box (inside its border) measured on FRAME, only if it can be a minimap; else None."""
        frame_height, frame_width = frame.shape[:2]
        search_area = frame[:frame_height // MINIMAP_SEARCH_H_DIV, :frame_width // MINIMAP_SEARCH_W_DIV]
        bounds = _detect_minimap_bounds(search_area, accept=plausible_minimap)
        if bounds is None:
            return None
        return _inside_border(*bounds)
