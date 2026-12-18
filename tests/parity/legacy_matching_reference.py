# ruff: noqa: E501 (verbatim legacy lines)
"""Frozen copy of the legacy template matching, for parity tests only.

Copied from ``src/common/utils.py`` at ``develop`` @ 6bba31b5: ``legacy-baseline`` (main @
1d3b7a9b) plus the grayscale fix of #44 (``e06c40ca``), which ``docs/port-backlog.md``
asked R3 to carry over. The legacy copies were deleted when the legacy bot adopted
``maple_vision.matching`` (ADR-0009); this file keeps what they did, so
``test_matching_parity.py`` can go on comparing the new code with it. Do not edit it and do
not import it outside ``tests/parity`` and ``tests/live``.

Verbatim, except where a line is marked ``# reference:``: ``config`` is a stand-in whose
``capture`` a test sets (legacy read the capture thread's window from the global config).
``match_masked`` is not copied: nothing in the legacy bot called it, and it was deleted
without a replacement. ``_compute_dhash`` is the copy of ``dhash`` that
``src/common/templates.py`` kept for the hashes of its templates.
"""

import types

import cv2
import numpy as np

config = types.SimpleNamespace(capture=None)  # reference: legacy imported the global config


# The last frame converted and its grayscale, to avoid redundant conversions. It holds the frame
# itself, not its id(): the id of a freed frame is reused, and a new frame would get the old one's
# grayscale. One tuple, so a thread never sees the frame of one conversion with the gray of another.
_gray_cache = {'last': (None, None)}


def get_gray_frame(frame):
    """
    Returns a cached grayscale version of the frame.
    Avoids redundant cv2.cvtColor calls when multiple template matches
    are performed on the same frame.

    :param frame:   The BGR frame to convert.
    :return:        Grayscale version of the frame.
    """
    cached_frame, gray = _gray_cache['last']
    if cached_frame is not frame:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _gray_cache['last'] = (frame, gray)
    return gray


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


def multi_match_scaled(frame, template, threshold=0.95, gray=None, nms_threshold=20):
    """
    Deprecated alias for multi_match(), which now scales by default.

    Kept so the call sites introduced in 9320b0a keep working. It must NOT
    pre-scale any more — multi_match() does that itself, and scaling twice
    would square the scale factor.
    """
    return multi_match(frame, template, threshold, gray, nms_threshold)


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


# From src/common/templates.py (develop @ 6bba31b5).
def _compute_dhash(template, hash_size=8):
    """Compute dHash for a grayscale template. Returns None if template is None."""
    if template is None:
        return None
    resized = cv2.resize(template, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    return sum(1 << i for i, v in enumerate(diff.flatten()) if v)
