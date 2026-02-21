"""
Rune solver module providing two solver backends:
- API solver: sends screenshot to external rune solver service
- Local solver: multi-strategy OpenCV detection (hue gradient, brightness
  gradient, contour moment, edge hull)

The active solver is selected via GUI config (Automation > Rune Solver Mode).
When API mode fails, automatically falls back to local solver.
"""

import base64
import json
import os

import cv2
import numpy as np
import requests

from src.common import config

RUNE_SOLVER_BASE_URL = os.getenv('RUNE_SOLVER_BASE_URL', "http://127.0.0.1:8001")


def solve_rune():
    """
    Dispatch to the configured rune solver backend.

    Reads 'Rune Solver Mode' from automation settings:
    - 'api': sends screenshot to external solver API (falls back to local)
    - 'local': uses local OpenCV detection

    Returns:
        list[str]: Arrow directions (e.g. ['up', 'down', 'left', 'right']),
                   or empty list on failure.
    """
    mode = _get_solver_mode()

    if mode == 'local':
        return _solve_local()

    # API mode with automatic local fallback
    result = _solve_api()
    if len(result) >= 4:
        return result

    print("[Rune] API returned insufficient results, falling back to local solver")
    return _solve_local()


def _get_solver_mode():
    """Read rune solver mode from GUI settings, defaulting to 'api'."""
    try:
        return config.gui.settings.auto.auto_change_settings.get('Rune Solver Mode')
    except (AttributeError, KeyError):
        return 'api'


# Rune region coordinates relative to the game window (1366x768 resolution)
_RUNE_Y1 = 143
_RUNE_Y2 = 371
_RUNE_X1 = 381
_RUNE_X2 = 957


def _capture_rune_region():
    """
    Crop the rune puzzle region from the existing capture frame.

    Uses config.capture.frame instead of a separate PIL ImageGrab call,
    eliminating a redundant GDI BitBlt (~3-6ms) and the PIL dependency.

    Returns:
        numpy.ndarray or None: BGR rune region, or None on failure.
    """
    try:
        frame = config.capture.frame
        if frame is None:
            print("[Rune] No capture frame available")
            return None
        return frame[_RUNE_Y1:_RUNE_Y2, _RUNE_X1:_RUNE_X2].copy()
    except Exception as e:
        print(f"[Rune] Failed to capture rune region: {e}")
        return None


# ---------------------------------------------------------------------------
# API solver
# ---------------------------------------------------------------------------

def _solve_api():
    """
    Capture a screenshot and send it to the external rune solver API.

    Sends the image as base64-encoded PNG for compact payloads (~50-100x
    smaller than raw array format) and improved latency (~2s faster).

    Returns:
        list[str]: Arrow directions, or empty list on failure.
    """
    screenshot = _capture_rune_region()
    if screenshot is None:
        return []

    # Encode as base64 PNG for efficient transmission
    try:
        # Convert BGR frame to RGB for API compatibility
        img = cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB)

        # Encode to PNG and then base64
        success, png_buffer = cv2.imencode('.png', img)
        if not success:
            print("[Rune] Failed to encode image to PNG")
            return []

        base64_image = base64.b64encode(png_buffer).decode('utf-8')
        payload = {'image': base64_image}
    except Exception as e:
        print(f"[Rune] Failed to prepare payload: {e}")
        return []

    # Send request
    r = None
    try:
        link = RUNE_SOLVER_BASE_URL + '/predict'
        r = requests.post(url=link, json=payload, timeout=10)
        r.raise_for_status()
    except requests.exceptions.Timeout:
        print("[Rune] Request to rune solver timed out")
        return []
    except requests.exceptions.ConnectionError:
        print("[Rune] Failed to connect to rune solver API")
        return []
    except requests.exceptions.HTTPError as e:
        print(f"[Rune] HTTP error from rune solver API: {e}")
        return []
    except Exception as e:
        print(f"[Rune] Request to rune solver failed: {e}")
        return []

    # Parse response
    try:
        json_data = json.loads(r.text)
        if 'prediction' not in json_data:
            print("[Rune] Invalid response format from rune solver")
            return []

        sms = json_data['prediction']
        print(json_data['prediction'])

        if not sms:
            print("[Rune] Empty prediction received")
            return []
    except json.JSONDecodeError as e:
        print(f"[Rune] Failed to parse JSON response: {e}")
        return []
    except Exception as e:
        print(f"[Rune] Failed to process API response: {e}")
        return []
    finally:
        if r is not None:
            r.close()
            del r

    direction_map = {'u': 'up', 'd': 'down', 'l': 'left', 'r': 'right'}
    return [direction_map[c] for c in sms if c in direction_map]


# ---------------------------------------------------------------------------
# Local CV solver — multi-strategy
# ---------------------------------------------------------------------------

def _solve_local():
    """
    Capture a screenshot and solve locally via multi-strategy CV detection.

    Strategies (in priority order):
    1. Hue gradient tracing — traces signed hue changes along arrow bodies
    2. Brightness gradient tracing — traces V-channel gradients (color-agnostic)
    3. Contour moment analysis — centroid offset from bounding box center
    4. Edge hull analysis — Canny edges + convex hull tip detection

    Returns:
        list[str]: Arrow directions sorted left-to-right, or empty list on failure.
    """
    img_bgr = _capture_rune_region()
    if img_bgr is None:
        return []

    results = _find_arrow_directions(img_bgr)
    dirs = [direction for direction, _pos in results]
    if len(dirs) >= 4:
        print(f"[Rune] Local solver found {len(dirs)} arrows: {dirs[:4]}")
    else:
        print(f"[Rune] Local solver found only {len(dirs)} arrows: {dirs}")
    return dirs


def _find_arrow_directions(img):
    """
    Detect arrow directions using multiple strategies for robustness.

    Arrows have randomized colors, semi-transparent gradients, and dithering.
    No single strategy handles all cases, so we try multiple approaches and
    pick the one that finds the most arrows (preferring >= 4).

    Args:
        img: numpy array in BGR format.

    Returns:
        list[tuple[str, tuple[int, int]]]: Directions with pixel positions,
            sorted left-to-right by column coordinate.
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    rows, cols = h.shape

    # Strategy 1: Hue gradient tracing
    results = _trace_hue_gradients(h, s, v, rows, cols)
    if len(results) >= 4:
        return results[:4]

    # Strategy 2: Brightness gradient tracing (color-agnostic)
    bright_results = _trace_brightness_gradients(s, v, rows, cols)
    if len(bright_results) >= 4:
        return bright_results[:4]

    # Strategy 3: Contour moment analysis
    contour_results = _detect_arrows_by_contour(hsv, rows, cols)
    if len(contour_results) >= 4:
        return contour_results[:4]

    # Strategy 4: Edge hull analysis
    edge_results = _detect_arrows_by_edges(img, s, v, rows, cols)
    if len(edge_results) >= 4:
        return edge_results[:4]

    # Return whichever found the most arrows
    all_strategies = [results, bright_results, contour_results, edge_results]
    best = max(all_strategies, key=len)
    return best


# ---------------------------------------------------------------------------
# Strategy 1: Hue gradient tracing
# ---------------------------------------------------------------------------

def _trace_hue_gradients(h, s, v, rows, cols):
    """
    Detect arrows by tracing smooth hue gradients in each cardinal direction.

    Scans for saturated, bright pixels and traces from each candidate in
    all 4 directions looking for a monotonic hue gradient spanning ~20+
    pixels. Arrow direction is inferred from whether hue increases or
    decreases along the trace.

    Args:
        h, s, v: Split HSV channel arrays.
        rows, cols: Image dimensions.

    Returns:
        list[tuple[str, tuple[int, int]]]: Detected arrow directions sorted
            left-to-right by column coordinate.
    """
    valid_gradient = []
    directions = []

    margin = 10
    r_start = min(margin, rows)
    r_end = max(margin, rows - margin)
    c_start = min(margin, cols)
    c_end = max(margin, cols - margin)

    def near_gradient(r, c):
        for i, j in valid_gradient:
            if abs(i - r) < 15 and abs(c - j) < 15:
                return True
        return False

    def signed_hue_diff(h1, h2):
        """Signed circular hue difference (h2 - h1), range -90 to +90."""
        d = int(h2) - int(h1)
        if d > 90:
            d -= 180
        elif d < -90:
            d += 180
        return d

    def trace_gradient(r1, c1, dr, dc):
        if near_gradient(r1, c1):
            return 0, 0

        tr, tc = r1, c1
        net_change = 0
        steps = 0

        for _ in range(35):
            nr, nc = tr + dr, tc + dc
            if not (0 <= nr < rows and 0 <= nc < cols):
                break

            sd = signed_hue_diff(h[tr][tc], h[nr][nc])
            if abs(sd) > 12:
                break
            if s[nr][nc] < 40 or v[nr][nc] < 70:
                break

            net_change += sd
            tr, tc = nr, nc
            steps += 1

        return steps, net_change

    trace_dirs = [
        (0, -1, "right", "left"),   # Trace LEFT
        (0,  1, "left", "right"),   # Trace RIGHT
        (-1, 0, "down", "up"),      # Trace UP
        (1,  0, "up", "down"),      # Trace DOWN
    ]

    def find_direction(r, c):
        for dr, dc, dir_pos, dir_neg in trace_dirs:
            steps, net = trace_gradient(r, c, dr, dc)
            if steps >= 18 and abs(net) >= 15:
                valid_gradient.append((r, c))
                return dir_pos if net > 0 else dir_neg
        return None

    for r in range(r_start, r_end, 2):
        for c in range(c_start, c_end, 2):
            if s[r][c] >= 60 and v[r][c] >= 100 and not near_gradient(r, c):
                direction = find_direction(r, c)
                if direction:
                    directions.append((direction, (r, c)))
                    if len(directions) >= 4:
                        return sorted(directions, key=lambda x: x[1][1])

    return sorted(directions, key=lambda x: x[1][1])


# ---------------------------------------------------------------------------
# Strategy 2: Brightness gradient tracing (color-agnostic)
# ---------------------------------------------------------------------------

def _trace_brightness_gradients(s, v, rows, cols):
    """
    Detect arrows by tracing brightness (V-channel) gradients.

    Works when hue gradients are ambiguous (e.g., monochromatic arrows or
    arrows where hue variation is minimal but brightness varies). Arrow
    bodies typically have a brightness gradient from tip to tail.

    The approach: find saturated pixels and trace the V-channel gradient
    in cardinal directions. A consistent brightness change over 15+ pixels
    indicates an arrow body. Direction is inferred from whether brightness
    increases or decreases along the trace.

    Args:
        s, v: Saturation and Value channel arrays.
        rows, cols: Image dimensions.

    Returns:
        list[tuple[str, tuple[int, int]]]: Detected arrow directions sorted
            left-to-right by column coordinate.
    """
    found = []
    found_positions = []

    margin = 10
    r_start = min(margin, rows)
    r_end = max(margin, rows - margin)
    c_start = min(margin, cols)
    c_end = max(margin, cols - margin)

    def near_found(r, c):
        for pr, pc in found_positions:
            if abs(pr - r) < 20 and abs(pc - c) < 20:
                return True
        return False

    def trace_brightness(r1, c1, dr, dc):
        """Trace V-channel gradient. Returns (steps, net_brightness_change)."""
        if near_found(r1, c1):
            return 0, 0

        tr, tc = r1, c1
        net_change = 0
        steps = 0

        for _ in range(30):
            nr, nc = tr + dr, tc + dc
            if not (0 <= nr < rows and 0 <= nc < cols):
                break

            dv = int(v[nr][nc]) - int(v[tr][tc])
            # Allow moderate per-step change but reject big jumps (edge of arrow)
            if abs(dv) > 20:
                break
            # Must still be on a colored pixel
            if s[nr][nc] < 30 or v[nr][nc] < 50:
                break

            net_change += dv
            tr, tc = nr, nc
            steps += 1

        return steps, net_change

    # Brightness increases along trace → tip is brighter → arrow opposes trace
    # Brightness decreases along trace → tail is brighter → arrow follows trace
    trace_dirs = [
        (0, -1, "right", "left"),   # Trace LEFT
        (0,  1, "left", "right"),   # Trace RIGHT
        (-1, 0, "down", "up"),      # Trace UP
        (1,  0, "up", "down"),      # Trace DOWN
    ]

    for r in range(r_start, r_end, 3):
        for c in range(c_start, c_end, 3):
            if s[r][c] >= 40 and v[r][c] >= 80 and not near_found(r, c):
                for dr, dc, dir_pos, dir_neg in trace_dirs:
                    steps, net = trace_brightness(r, c, dr, dc)
                    if steps >= 15 and abs(net) >= 25:
                        found_positions.append((r, c))
                        direction = dir_pos if net > 0 else dir_neg
                        found.append((direction, (r, c)))
                        if len(found) >= 4:
                            return sorted(found, key=lambda x: x[1][1])
                        break

    return sorted(found, key=lambda x: x[1][1])


# ---------------------------------------------------------------------------
# Strategy 3: Contour moment analysis
# ---------------------------------------------------------------------------

def _detect_arrows_by_contour(hsv, rows, cols):
    """
    Detect arrows using saturation masking and contour moment analysis.

    Isolates arrow pixels (any color with sufficient saturation and brightness),
    cleans noise with morphological operations, finds contours, and determines
    direction from the centroid offset relative to the bounding box center.

    The centroid of an asymmetric arrow shape is pulled toward the heavier
    body/tail side, away from the pointed tip.

    Args:
        hsv: HSV image array.
        rows, cols: Image dimensions.

    Returns:
        list[tuple[str, tuple[int, int]]]: Detected arrow directions sorted
            left-to-right by column coordinate.
    """
    # Isolate any sufficiently saturated and bright pixels (color-agnostic)
    mask = cv2.inRange(hsv, (0, 70, 100), (180, 255, 255))

    # Morphological cleanup for dithering and noise
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    arrows = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 200 or area > 10000:
            continue

        m = cv2.moments(cnt)
        if m["m00"] < 1:
            continue

        # Centroid (center of mass)
        cx = m["m10"] / m["m00"]
        cy = m["m01"] / m["m00"]

        # Bounding box center
        x, y, w, bh = cv2.boundingRect(cnt)
        bcx = x + w / 2.0
        bcy = y + bh / 2.0

        # Centroid is pulled toward the heavier tail side.
        # Arrow tip is opposite the centroid offset.
        dx = cx - bcx
        dy = cy - bcy

        if max(abs(dx), abs(dy)) < 1.5:
            continue

        if abs(dx) > abs(dy):
            direction = "right" if dx < 0 else "left"
        else:
            direction = "down" if dy < 0 else "up"

        arrows.append((direction, (int(cx), int(cy))))

    return sorted(arrows, key=lambda x: x[1][0])


# ---------------------------------------------------------------------------
# Strategy 4: Edge hull analysis
# ---------------------------------------------------------------------------

def _detect_arrows_by_edges(img, s, v, rows, cols):
    """
    Detect arrows using Canny edge detection and convex hull tip finding.

    Isolates arrow regions via saturation masking, applies Canny edge
    detection, finds contours of edge regions, computes convex hulls, and
    identifies the arrow tip as the hull vertex farthest from the centroid.
    Direction is from centroid toward tip.

    This approach works even with dithered/noisy arrows where gradient
    tracing fails, since edges are more robust to pixel noise.

    Args:
        img: BGR image array.
        s, v: Saturation and Value channel arrays.
        rows, cols: Image dimensions.

    Returns:
        list[tuple[str, tuple[int, int]]]: Detected arrow directions sorted
            left-to-right by column coordinate.
    """
    # Create mask for colored pixels
    mask = np.zeros((rows, cols), dtype=np.uint8)
    mask[(s >= 50) & (v >= 80)] = 255

    # Morphological cleanup
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)

    # Apply mask to get isolated arrow regions
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    masked_gray = cv2.bitwise_and(gray, gray, mask=mask)

    # Canny edge detection
    edges = cv2.Canny(masked_gray, 50, 150)

    # Dilate edges slightly to connect nearby edge fragments
    edges = cv2.dilate(edges, kernel, iterations=1)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    arrows = []
    used_positions = []

    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 150 or area > 12000:
            continue

        # Get convex hull
        hull = cv2.convexHull(cnt)
        hull_area = cv2.contourArea(hull)
        if hull_area < 200:
            continue

        # Compute centroid
        m = cv2.moments(cnt)
        if m["m00"] < 1:
            continue
        cx = m["m10"] / m["m00"]
        cy = m["m01"] / m["m00"]

        # Skip if too close to an already-found arrow
        too_close = False
        for px, py in used_positions:
            if abs(cx - px) < 30 and abs(cy - py) < 30:
                too_close = True
                break
        if too_close:
            continue

        # Find hull vertex farthest from centroid (likely the tip)
        max_dist = 0
        tip_x, tip_y = cx, cy
        for pt in hull:
            px, py = pt[0]
            dist = (px - cx) ** 2 + (py - cy) ** 2
            if dist > max_dist:
                max_dist = dist
                tip_x, tip_y = px, py

        # Direction from centroid to tip
        dx = tip_x - cx
        dy = tip_y - cy

        min_dist = 8
        if abs(dx) < min_dist and abs(dy) < min_dist:
            continue

        if abs(dx) > abs(dy):
            direction = "right" if dx > 0 else "left"
        else:
            direction = "down" if dy > 0 else "up"

        used_positions.append((cx, cy))
        arrows.append((direction, (int(cx), int(cy))))

    return sorted(arrows, key=lambda x: x[1][1])
