"""A collection of functions and classes used across multiple modules."""

import math
import queue
import threading
from random import random

import cv2
import numpy as np

from src.common import config, settings
from src.common.bot_state import BotState

# Cache for grayscale frame conversion to avoid redundant conversions
_gray_cache = {
    'frame_id': None,  # id() of the last frame processed
    'gray': None       # cached grayscale version
}


def get_gray_frame(frame):
    """
    Returns a cached grayscale version of the frame.
    Avoids redundant cv2.cvtColor calls when multiple template matches
    are performed on the same frame.

    :param frame:   The BGR frame to convert.
    :return:        Grayscale version of the frame.
    """
    frame_id = id(frame)
    if _gray_cache['frame_id'] != frame_id:
        _gray_cache['frame_id'] = frame_id
        _gray_cache['gray'] = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return _gray_cache['gray']


def run_if_enabled(function):
    """
    Decorator for functions that should only run if the bot is enabled.
    :param function:    The function to decorate.
    :return:            The decorated function.
    """

    def helper(*args, **kwargs):
        if config.state_manager.state == BotState.ENABLED:
            return function(*args, **kwargs)
    return helper


def run_if_disabled(message=''):
    """
    Decorator for functions that should only run while the bot is disabled. If MESSAGE
    is not empty, it will also print that message if its function attempts to run when
    it is not supposed to.
    """

    def decorator(function):
        def helper(*args, **kwargs):
            if config.state_manager.state != BotState.ENABLED:
                return function(*args, **kwargs)
            elif message:
                print(message)
        return helper
    return decorator


def distance(a, b):
    """
    Applies the distance formula to two points.
    :param a:   The first point.
    :param b:   The second point.
    :return:    The distance between the two points.
    """

    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def separate_args(arguments):
    """
    Separates a given array ARGUMENTS into an array of normal arguments and a
    dictionary of keyword arguments.
    :param arguments:    The array of arguments to separate.
    :return:             An array of normal arguments and a dictionary of keyword arguments.
    """

    args = []
    kwargs = {}
    for a in arguments:
        a = a.strip()
        index = a.find('=')
        if index > -1:
            key = a[:index].strip()
            value = a[index+1:].strip()
            kwargs[key] = value
        else:
            args.append(a)
    return args, kwargs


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


def _match_gray(gray, template):
    """TM_CCOEFF_NORMED of TEMPLATE over the grayscale frame.

    A 4-channel template is a game sprite (assets/game, from the WZ data): its
    alpha becomes the match mask, so only the sprite's own pixels are scored
    and whatever the game draws behind it is ignored.
    """
    if template.ndim == 2:
        return cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    sprite = cv2.cvtColor(template[:, :, :3], cv2.COLOR_BGR2GRAY)
    mask = (template[:, :, 3] > 0).astype(np.uint8) * 255
    result = cv2.matchTemplate(gray, sprite, cv2.TM_CCOEFF_NORMED, mask=mask)
    # masked CCOEFF is undefined (inf/nan) where the frame patch is flat
    return np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)


def _multi_match_scored(frame, template, threshold=0.95, gray=None, nms_threshold=20,
                        scale=True, interpolation=None):
    """
    Core of multi_match() that also returns each match's correlation score.

    Same matching/NMS/sub-pixel-refinement behavior as multi_match(), but
    returns (x, y, score) tuples instead of (x, y), so callers that need the
    real confidence (not just the position) don't have to re-run
    cv2.matchTemplate a second time. See multi_match() for parameter docs.

    This is the single place cv2.matchTemplate is called — every match in the
    codebase funnels through here — so it is also where the template is scaled
    to the live client. Scaling is ON by default: a raw template only matches a
    reference-sized client (1366x768), and the failure mode off-reference is a
    silent zero-match, so the safe default is the scaling one.

    :param scale:           Resize TEMPLATE to the client first (see
                            scale_template). Pass False only when the caller has
                            already scaled it, or double-scaling will result.
    :param interpolation:   Override the cv2 interpolation for the resize.
                            The default (see scale_template) is what measured
                            best, including for the tiny minimap masks — don't
                            override it without re-measuring.
    :return: A list of (x, y, score) tuples, best-first.
    """
    if template is None or frame is None:
        return []

    # Scale before the size guards below — resizing changes template.shape.
    if scale:
        template = scale_template(template, interpolation)

    if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
        return []
    if gray is None:
        gray = get_gray_frame(frame)

    if template.shape[0] > gray.shape[0] or template.shape[1] > gray.shape[1]:
        return []

    result = _match_gray(gray, template)
    locations = np.where(result >= threshold)

    if len(locations[0]) == 0:
        return []

    # Convert to center coordinates
    half_w = template.shape[1] // 2
    half_h = template.shape[0] // 2

    # Use numpy operations instead of loops for speed
    xs = locations[1] + half_w
    ys = locations[0] + half_h

    if len(xs) == 0:
        return []

    scores = result[locations]

    # Apply Non-Maximum Suppression to reduce redundant matches
    if len(xs) > 1 and nms_threshold > 0:
        points = np.column_stack((xs, ys, scores))
        # Sort by score descending
        points = points[points[:, 2].argsort()[::-1]]

        kept = []
        for i, p in enumerate(points):
            px, py, score = p[0], p[1], p[2]
            # Check if this point is too close to any kept point
            is_duplicate = False
            for kp in kept:
                if abs(px - kp[0]) < nms_threshold and abs(py - kp[1]) < nms_threshold:
                    is_duplicate = True
                    break
            if not is_duplicate:
                if i == 0:
                    # Best match: apply sub-pixel refinement for higher precision
                    raw_x = int(p[0]) - half_w
                    raw_y = int(p[1]) - half_h
                    sub_x, sub_y = _subpixel_refine(result, raw_y, raw_x)
                    kept.append((sub_x + half_w, sub_y + half_h, float(score)))
                else:
                    kept.append((int(px), int(py), float(score)))
        return kept

    # Single match: apply sub-pixel refinement
    raw_x = int(xs[0]) - half_w
    raw_y = int(ys[0]) - half_h
    sub_x, sub_y = _subpixel_refine(result, raw_y, raw_x)
    return [(sub_x + half_w, sub_y + half_h, float(scores[0]))]


def multi_match(frame, template, threshold=0.95, gray=None, nms_threshold=20,
                scale=True, interpolation=None):
    """
    Finds all matches in FRAME that are similar to TEMPLATE by at least THRESHOLD.
    Uses Non-Maximum Suppression to eliminate redundant overlapping matches.
    Applies parabolic sub-pixel refinement to the best match for higher precision.

    TEMPLATE is scaled to the live client by default — see _multi_match_scored.

    :param frame:           The image in which to search.
    :param template:        The template to match with.
    :param threshold:       The minimum percentage of TEMPLATE that each result must match.
    :param gray:            Optional pre-computed grayscale frame (for batch matching).
    :param nms_threshold:   Distance threshold for NMS (pixels). Matches closer than this are merged.
    :param scale:           Scale TEMPLATE to the client first. False only if already scaled.
    :param interpolation:   cv2 interpolation for the resize (INTER_NEAREST for tiny masks).
    :return:                An array of matches that exceed THRESHOLD, best-first.
                            The first (best) match uses sub-pixel refinement and returns floats;
                            subsequent matches use integer coordinates.
    """
    return [(x, y) for x, y, _score in
            _multi_match_scored(frame, template, threshold, gray, nms_threshold,
                                scale, interpolation)]


# Resized templates, keyed by (id, shape, scale_x, scale_y, interpolation).
# Scaling now runs on every match — including the 60fps capture loop — and the
# inputs are a handful of module-level templates against one client size, so the
# resize result is worth holding onto. Templates are module-level and never
# freed, so id() is stable for the process lifetime; shape is in the key as a
# guard in case one ever isn't.
_SCALED_CACHE: dict = {}
_SCALE_EPSILON = 0.01


def scale_template(template, interpolation=None):
    """
    Resize TEMPLATE to the capture client's actual size.

    Templates are authored against the reference client (1366x768, see
    REFERENCE_WIDTH/HEIGHT in capture.py). Matching an unscaled template
    against a client of any other size — a VM, a resized window — silently
    finds nothing, so every template match must go through this first.

    :param template:        Template authored at the reference size.
    :param interpolation:   cv2 interpolation flag. Defaults to INTER_AREA when
                            shrinking and INTER_LINEAR when growing.

                            INTER_NEAREST looks tempting for the tiny near-binary
                            minimap masks (no bilinear smearing), but measurement
                            says otherwise: across a 0.85x-1.35x sweep its
                            worst-case true-positive score was *worse* than
                            bilinear's — player 0.582 vs 0.794, rune 0.745 vs
                            0.820. Interpolating the mask edges apparently helps
                            TM_CCOEFF_NORMED more than the sharp edges do. Leave
                            the default alone unless you re-measure.
    :return:                Template resized to the current client, or the
                            original if the client is at reference size (or no
                            capture exists yet).
    """
    capture = config.capture
    if capture is None or template is None:
        return template

    window = capture.window
    scale_x = window.get('scale_x', 1.0)
    scale_y = window.get('scale_y', 1.0)
    if abs(scale_x - 1.0) <= _SCALE_EPSILON and abs(scale_y - 1.0) <= _SCALE_EPSILON:
        return template

    key = (id(template), template.shape, scale_x, scale_y, interpolation)
    cached = _SCALED_CACHE.get(key)
    if cached is not None:
        return cached

    if interpolation is None:
        shrinking = scale_x < 1.0 or scale_y < 1.0
        interpolation = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR

    scaled = cv2.resize(template, None, fx=scale_x, fy=scale_y,
                        interpolation=interpolation)
    _SCALED_CACHE[key] = scaled
    return scaled


def scale_offset(offset_x, offset_y):
    """
    Scale a pixel offset authored at the reference client size.

    Companion to scale_template(): a template match gives the right anchor,
    but an offset from that anchor (to an OK button, a list slot) is still in
    reference pixels and lands off-target unless scaled the same way.

    :return: (offset_x, offset_y) scaled to the current client, as ints.
    """
    capture = config.capture
    if capture is None:
        return round(offset_x), round(offset_y)

    window = capture.window
    return (round(offset_x * window.get('scale_x', 1.0)),
            round(offset_y * window.get('scale_y', 1.0)))


def _masked_match_result(frame, template, mask, gray, scale):
    """Shared body for masked TM_CCORR_NORMED matching.

    Runs the scaling/size guards once and returns the peak score plus its
    top-left location, so callers can either threshold it (match_masked) or
    use the location for temporal/positional confirmation (match_masked_loc).

    :return: (best_score, best_loc) where best_loc is (x, y) in ROI coords,
             or (0.0, None) if FRAME/TEMPLATE/MASK are missing or too small.
    """
    if frame is None or template is None or mask is None:
        return 0.0, None

    if scale:
        template = scale_template(template)
        # Nearest keeps the mask binary — bilinear would blend edge pixels to
        # fractional weights and let background bleed into the score.
        mask = scale_template(mask, interpolation=cv2.INTER_NEAREST)

    if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
        return 0.0, None
    if gray is None:
        gray = get_gray_frame(frame)
    if template.shape[0] > gray.shape[0] or template.shape[1] > gray.shape[1]:
        return 0.0, None

    result = cv2.matchTemplate(gray, template, cv2.TM_CCORR_NORMED, mask=mask)
    # Masked CCORR_NORMED emits inf/nan where the mask lands on a flat region;
    # those aren't matches, so scrub them before taking the max.
    result[~np.isfinite(result)] = 0.0
    _, max_val, _, max_loc = cv2.minMaxLoc(result)
    return max_val, max_loc


def match_masked(frame, template, mask, threshold=0.90, gray=None, scale=True):
    """Test for TEMPLATE in FRAME while ignoring background pixels via MASK.

    Uses TM_CCORR_NORMED — the correlation method that honors a per-pixel mask —
    so only masked-in pixels (nonzero in MASK) contribute to the score. This is
    the fix for templates whose baked-in background varies live, e.g. a floating
    system message drawn over the game world: plain TM_CCOEFF_NORMED scores the
    whole patch and drifts below threshold as the scene behind the text changes.

    TEMPLATE and MASK are scaled to the client together (see scale_template), so
    pass both authored at the reference size.

    :param mask:        uint8 array, same HxW as TEMPLATE. Nonzero = compared, 0 = ignored.
    :param threshold:   Minimum masked correlation for a hit (true hits score ~1.0).
    :param gray:        Optional pre-computed grayscale frame.
    :param scale:       Scale TEMPLATE and MASK to the client first. False if already scaled.
    :return:            True if any location scores >= THRESHOLD, else False.
    """
    score, loc = _masked_match_result(frame, template, mask, gray, scale)
    if loc is None:
        return False
    return score >= threshold


def match_masked_loc(frame, template, mask, gray=None, scale=True):
    """Like match_masked, but returns the peak score and its location instead
    of thresholding.

    Callers that need more than a single-frame yes/no — e.g. confirming a
    banner is stationary across several frames before acting on it — use the
    location to check positional stability alongside the score. See
    src.detection.meso_cap.MesoCapDetector for that use.

    :param mask:  uint8 array, same HxW as TEMPLATE. Nonzero = compared, 0 = ignored.
    :param gray:  Optional pre-computed grayscale frame.
    :param scale: Scale TEMPLATE and MASK to the client first. False if already scaled.
    :return:      (best_score, best_loc) where best_loc is (x, y) top-left in ROI
                  coordinates, or (0.0, None) if not matchable.
    """
    return _masked_match_result(frame, template, mask, gray, scale)


def multi_match_scaled(frame, template, threshold=0.95, gray=None, nms_threshold=20):
    """
    Deprecated alias for multi_match(), which now scales by default.

    Kept so the call sites introduced in 9320b0a keep working. It must NOT
    pre-scale any more — multi_match() does that itself, and scaling twice
    would square the scale factor.
    """
    return multi_match(frame, template, threshold, gray, nms_threshold)


def fit_aspect_ratio(ratio, max_width, max_height):
    """
    Returns the largest (width, height) with width/height == ratio that
    fits within max_width x max_height.

    :param ratio:       Target width/height ratio to preserve.
    :param max_width:   Maximum allowed width.
    :param max_height:  Maximum allowed height.
    :return:            (width, height) tuple, each at least 1px.
    """
    if max_width / max_height > ratio:
        height = max_height
        width = int(height * ratio)
    else:
        width = max_width
        height = int(width / ratio)
    return max(width, 1), max(height, 1)


def convert_to_relative(point, frame):
    """
    Converts POINT into relative coordinates in the range [0, 1] based on FRAME.
    Normalizes the units of the vertical axis to equal those of the horizontal
    axis by using config.mm_ratio.
    Accepts both integer and float (sub-pixel) coordinates.
    :param point:   The point in absolute coordinates (int or float).
    :param frame:   The image to use as a reference.
    :return:        The given point in relative coordinates.
    """

    x = float(point[0]) / frame.shape[1]
    y = float(point[1]) / config.capture.minimap_ratio / frame.shape[0]
    return x, y


def convert_to_absolute(point, frame):
    """
    Converts POINT into absolute coordinates (in pixels) based on FRAME.
    Normalizes the units of the vertical axis to equal those of the horizontal
    axis by using config.mm_ratio.
    :param point:   The point in relative coordinates.
    :param frame:   The image to use as a reference.
    :return:        The given point in absolute coordinates.
    """

    x = int(round(point[0] * frame.shape[1]))
    y = int(round(point[1] * config.capture.minimap_ratio * frame.shape[0]))
    return x, y


def filter_color(img, ranges):
    """
    Returns a filtered copy of IMG that only contains pixels within the given RANGES.
    on the HSV scale.
    :param img:     The image to filter.
    :param ranges:  A list of tuples, each of which is a pair upper and lower HSV bounds.
    :return:        A filtered copy of IMG.
    """

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, ranges[0][0], ranges[0][1])
    for i in range(1, len(ranges)):
        mask = cv2.bitwise_or(mask, cv2.inRange(hsv, ranges[i][0], ranges[i][1]))

    # Mask the image
    color_mask = mask > 0
    result = np.zeros_like(img, np.uint8)
    result[color_mask] = img[color_mask]
    return result


def draw_location(minimap, pos, color):
    """
    Draws a visual representation of POINT onto MINIMAP. The radius of the circle represents
    the allowed error when moving towards POINT.
    :param minimap:     The image on which to draw.
    :param pos:         The location (as a tuple) to depict.
    :param color:       The color of the circle.
    :return:            None
    """

    center = convert_to_absolute(pos, minimap)
    cv2.circle(minimap,
               center,
               round(minimap.shape[1] * settings.move_tolerance),
               color,
               1)


def print_separator():
    """Prints a 3 blank lines for visual clarity."""

    print('\n\n')


def print_state():
    """Prints whether Auto Maple is currently enabled or disabled."""

    print_separator()
    print('#' * 18)
    print(f"#    {'ENABLED ' if config.state_manager.state == BotState.ENABLED else 'DISABLED'}    #")
    print('#' * 18)


def bernoulli(p):
    """
    Returns the value of a Bernoulli random variable with probability P.
    :param p:   The random variable's probability of being True.
    :return:    True or False.
    """

    return random() < p


def rand_float(start, end):
    """Returns a random float value in the interval [START, END)."""

    assert start < end, 'START must be less than END'
    return (end - start) * random() + start


#############################
#    ROI Helper Functions   #
#############################

# ---------------------------------------------------------------------------
# Frame Differencing Pre-Screen
# ---------------------------------------------------------------------------
# Caches the previous minimap frame to skip expensive template matching
# when the minimap hasn't changed between frames.

_diff_cache = {
    'prev_minimap': None,   # Previous minimap numpy array
}

# Minimum pixel-sum threshold to consider a minimap "changed".
# Below this, frame noise / compression artifacts are ignored.
_DIFF_THRESHOLD = 500


def minimap_changed(minimap):
    """
    Fast check whether the minimap has changed since the last call.
    Uses numpy absdiff + sum (~0.01ms) to avoid expensive template
    matching on static frames.

    :param minimap:  The current minimap crop (BGR or grayscale).
    :return:         True if the minimap changed or on first call, False if identical.
    """
    prev = _diff_cache['prev_minimap']

    if prev is None or prev.shape != minimap.shape:
        _diff_cache['prev_minimap'] = minimap.copy()
        return True

    diff = cv2.absdiff(minimap, prev)
    total = int(np.sum(diff))
    _diff_cache['prev_minimap'] = minimap.copy()
    return total > _DIFF_THRESHOLD


# ---------------------------------------------------------------------------
# Perceptual Hash (dHash) for UI Presence Detection
# ---------------------------------------------------------------------------

def dhash(image, hash_size=8):
    """
    Compute a difference hash (dHash) for an image.
    Resizes to (hash_size+1, hash_size) grayscale, then compares adjacent
    horizontal pixel intensities to produce a compact binary fingerprint.

    :param image:       Grayscale numpy array.
    :param hash_size:   Side length of the hash grid (default 8 → 64-bit hash).
    :return:            Integer hash value.
    """
    resized = cv2.resize(image, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    # Compare each pixel to its right neighbour
    diff = resized[:, 1:] > resized[:, :-1]
    # Pack into a single integer
    return sum(1 << i for i, v in enumerate(diff.flatten()) if v)


def hash_match(roi_gray, template_hash, hash_size=8, max_distance=10):
    """
    Check if a grayscale ROI matches a pre-computed template hash.
    Uses Hamming distance between dHash values for fast presence detection.

    ~0.05ms vs ~0.3-0.5ms for full template matching — 10-20x faster
    for binary "is this UI element present?" checks.

    :param roi_gray:        Grayscale ROI to check.
    :param template_hash:   Pre-computed dHash of the template.
    :param hash_size:       Must match the hash_size used for template_hash.
    :param max_distance:    Maximum Hamming distance to consider a match (0-64).
                            Lower = stricter. 10 is a good default for UI elements.
    :return:                True if the ROI matches the template hash.
    """
    roi_hash = dhash(roi_gray, hash_size)
    # Hamming distance = number of differing bits
    hamming = bin(roi_hash ^ template_hash).count('1')
    return hamming <= max_distance


def get_roi(frame, region, gray=None):
    """
    Extract a Region of Interest from frame efficiently.
    Caches ROI for repeated access within same frame.

    :param frame:   The full frame
    :param region:  Tuple (y1, y2, x1, x2) defining the region, or string shortcut
                    ('top_left', 'top_right', 'bottom_left', 'bottom_right',
                     'top_half', 'bottom_half', 'left_half', 'right_half')
    :param gray:    Optional grayscale frame for ROI extraction
    :return:        Tuple (roi_frame, roi_gray, offset) where offset is (x_offset, y_offset)
    """
    if frame is None:
        return None, None, (0, 0)

    h, w = frame.shape[:2]

    # Handle string shortcuts
    if isinstance(region, str):
        region_map = {
            'top_left': (0, h//2, 0, w//2),
            'top_right': (0, h//2, w//2, w),
            'bottom_left': (h//2, h, 0, w//2),
            'bottom_right': (h//2, h, w//2, w),
            'top_half': (0, h//2, 0, w),
            'bottom_half': (h//2, h, 0, w),
            'left_half': (0, h, 0, w//2),
            'right_half': (0, h, w//2, w),
            'top_quarter': (0, h//4, 0, w),
            'minimap_area': (0, h//4, 0, w//4),  # Common minimap location
        }
        region = region_map.get(region, (0, h, 0, w))

    y1, y2, x1, x2 = region
    roi_frame = frame[y1:y2, x1:x2]

    roi_gray = None
    if gray is not None:
        roi_gray = gray[y1:y2, x1:x2]

    return roi_frame, roi_gray, (x1, y1)


def multi_match_roi(frame, template, region, threshold=0.95, gray=None):
    """
    Optimized template matching in a specific region of interest.
    Reduces computation by only processing relevant area.

    :param frame:       Full frame
    :param template:    Template to find
    :param region:      ROI definition (tuple or string shortcut)
    :param threshold:   Match threshold
    :param gray:        Optional pre-computed grayscale
    :return:            List of match positions in FULL FRAME coordinates

    TEMPLATE is scaled to the client by the multi_match() call below. REGION is
    already resolution-independent: get_roi() derives it from the live frame's
    own dimensions, not from reference pixels.
    """
    roi_frame, roi_gray, (x_off, y_off) = get_roi(frame, region, gray)

    if roi_frame is None or roi_frame.size == 0:
        return []

    # Get matches in ROI coordinates
    matches = multi_match(roi_frame, template, threshold=threshold, gray=roi_gray)

    # Convert to full frame coordinates
    return [(x + x_off, y + y_off) for x, y in matches]


##########################
#       Threading        #
##########################
class Async(threading.Thread):
    def __init__(self, function, *args, **kwargs):
        super().__init__()
        self.queue = queue.Queue()
        self.function = function
        self.args = args
        self.kwargs = kwargs

    def run(self):
        self.function(*self.args, **self.kwargs)
        self.queue.put('x')

    def process_queue(self, root):
        def f():
            try:
                self.queue.get_nowait()
            except queue.Empty:
                root.after(100, self.process_queue(root))
        return f


def async_callback(context, function, *args, **kwargs):
    """Returns a callback function that can be run asynchronously by the GUI."""

    def f():
        task = Async(function, *args, **kwargs)
        task.start()
        context.after(100, task.process_queue(context))
    return f
