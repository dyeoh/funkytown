"""A collection of functions and classes used across multiple modules."""

import math
import queue
import threading
from random import random

import cv2
import numpy as np
from maple_vision.matching import fingerprint
from maple_vision.matching.gray import GrayCache
from maple_vision.matching.region import crop, named_region
from maple_vision.matching.scale import TemplateScaler
from maple_vision.matching.scale import scale_offset as offset_at_scale
from maple_vision.matching.search import find_all, fits, score_map
from maple_vision.minimap.box import Box

from src.common import config, settings
from src.common.bot_state import BotState

# Template matching is maple_vision.matching (ADR-0009). The functions below keep the legacy
# names, arguments and return values; they only add the client's scale, read from the capture.
# The grayscale cache holds the frame itself, not its id() (#44): see GrayCache.
_gray_cache = GrayCache()
_scaler = TemplateScaler()


def get_gray_frame(frame):
    """
    Returns a cached grayscale version of the frame.
    Avoids redundant cv2.cvtColor calls when multiple template matches
    are performed on the same frame.

    :param frame:   The BGR frame to convert.
    :return:        Grayscale version of the frame.
    """
    if frame is None and _gray_cache.empty:
        return None  # legacy's empty cache held (None, None): None came back as the gray of None
    return _gray_cache.gray(frame)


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


def _client_scale():
    """(scale_x, scale_y) of the capture's window, or None while there is no capture."""
    capture = config.capture
    if capture is None:
        return None
    window = capture.window
    return window.get('scale_x', 1.0), window.get('scale_y', 1.0)


def _legacy_hit(index, hit):
    """A hit as legacy gave it: the best one (first) between pixels, the others in whole int pixels."""
    if index == 0:
        return hit.x, hit.y, hit.score
    return int(hit.x), int(hit.y), hit.score


def _match_gray(gray, template):
    """TM_CCOEFF_NORMED of TEMPLATE over the grayscale frame.

    A 4-channel template is a game sprite (assets/game, from the WZ data): its
    alpha becomes the match mask, so only the sprite's own pixels are scored
    and whatever the game draws behind it is ignored.
    """
    return score_map(gray, template)


def _multi_match_scored(frame, template, threshold=0.95, gray=None, nms_threshold=20,
                        scale=True, interpolation=None):
    """
    Core of multi_match() that also returns each match's correlation score.

    Same matching/NMS/sub-pixel-refinement behavior as multi_match(), but
    returns (x, y, score) tuples instead of (x, y), so callers that need the
    real confidence (not just the position) don't have to re-run the match.

    Scaling is ON by default: a raw template only matches a reference-sized
    client (1366x768), and the failure mode off-reference is a silent
    zero-match, so the safe default is the scaling one.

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

    if not fits(template, frame):
        return []
    if gray is None:
        gray = get_gray_frame(frame)
    hits = find_all(gray, template, threshold, nms_threshold)
    return [_legacy_hit(index, hit) for index, hit in enumerate(hits)]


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


def scale_template(template, interpolation=None):
    """
    Resize TEMPLATE to the capture client's actual size.

    Templates are authored against the reference client (1366x768). Matching
    an unscaled template against a client of any other size silently finds
    nothing, so every template match must go through this first. Each resize
    is kept for the next call (maple_vision TemplateScaler).

    :param template:        Template authored at the reference size.
    :param interpolation:   cv2 interpolation flag. Defaults to INTER_AREA when
                            shrinking and INTER_LINEAR when growing.
    :return:                Template resized to the current client, or the
                            original if the client is at reference size (or no
                            capture exists yet).
    """
    if template is None:
        return template  # before the window is read: legacy never touched it for no template
    client_scale = _client_scale()
    if client_scale is None:
        return template
    return _scaler.scaled(template, client_scale, interpolation)


def scale_offset(offset_x, offset_y):
    """
    Scale a pixel offset authored at the reference client size.

    Companion to scale_template(): a template match gives the right anchor,
    but an offset from that anchor (to an OK button, a list slot) is still in
    reference pixels and lands off-target unless scaled the same way.

    :return: (offset_x, offset_y) scaled to the current client, as ints.
    """
    client_scale = _client_scale()
    if client_scale is None:
        return round(offset_x), round(offset_y)
    return offset_at_scale(offset_x, offset_y, client_scale)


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
    Compute a difference hash (dHash) for a grayscale image: a compact
    fingerprint from comparing neighbouring pixels of a tiny copy of it.

    :param image:       Grayscale numpy array.
    :param hash_size:   Side length of the hash grid (default 8 → 64-bit hash).
    :return:            Integer hash value.
    """
    return fingerprint.dhash(image, hash_size)


def hash_match(roi_gray, template_hash, hash_size=8, max_distance=10):
    """
    Check if a grayscale ROI matches a pre-computed template hash, by the
    Hamming distance between dHash values: a fast presence check before a
    full template match.

    :param roi_gray:        Grayscale ROI to check.
    :param template_hash:   Pre-computed dHash of the template.
    :param hash_size:       Must match the hash_size used for template_hash.
    :param max_distance:    Maximum Hamming distance to consider a match (0-64).
    :return:                True if the ROI matches the template hash.
    """
    return fingerprint.resembles(roi_gray, template_hash, hash_size, max_distance)


def get_roi(frame, region, gray=None):
    """
    Extract a Region of Interest from frame.

    :param frame:   The full frame
    :param region:  Tuple (y1, y2, x1, x2) defining the region, or string shortcut
                    ('top_left', 'top_right', 'bottom_left', 'bottom_right',
                     'top_half', 'bottom_half', 'left_half', 'right_half',
                     'top_quarter', 'minimap_area'); an unknown one is the whole frame
    :param gray:    Optional grayscale frame for ROI extraction
    :return:        Tuple (roi_frame, roi_gray, offset) where offset is (x_offset, y_offset)
    """
    if frame is None:
        return None, None, (0, 0)

    if isinstance(region, str):
        height, width = frame.shape[:2]
        box = named_region(region, height, width)
    else:
        y1, y2, x1, x2 = region
        box = Box(left=x1, top=y1, right=x2, bottom=y2)

    roi_gray = None
    if gray is not None:
        roi_gray = crop(gray, box)

    return crop(frame, box), roi_gray, (box.left, box.top)


def multi_match_roi(frame, template, region, threshold=0.95, gray=None):
    """
    Template matching in a specific region of interest.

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
