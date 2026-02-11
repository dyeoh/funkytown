"""
Rune solver module providing two solver backends:
- API solver: sends screenshot to external rune solver service
- Local solver: uses OpenCV gradient analysis to detect arrow directions

The active solver is selected via GUI config (Automation > Rune Solver Mode).
"""

import ctypes
import json
import os
from ctypes import wintypes

import cv2
import numpy as np
import requests
import win32gui
from PIL import ImageGrab

from src.common import config

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

RUNE_SOLVER_BASE_URL = os.getenv('RUNE_SOLVER_BASE_URL', "http://127.0.0.1:8001")


def solve_rune():
    """
    Dispatch to the configured rune solver backend.
    
    Reads 'Rune Solver Mode' from automation settings:
    - 'api': sends screenshot to external solver API
    - 'local': uses local OpenCV gradient detection
    
    Returns:
        list[str]: Arrow directions (e.g. ['up', 'down', 'left', 'right']),
                   or empty list on failure.
    """
    mode = _get_solver_mode()
    
    if mode == 'local':
        return _solve_local()
    return _solve_api()


def _get_solver_mode():
    """Read rune solver mode from GUI settings, defaulting to 'api'."""
    try:
        return config.gui.settings.auto.auto_change_settings.get('Rune Solver Mode')
    except (AttributeError, KeyError):
        return 'api'


def _capture_rune_region():
    """
    Capture the rune puzzle region from the game window.
    
    Returns:
        PIL.Image or None: Screenshot of the rune region, or None on failure.
    """
    try:
        handle = user32.FindWindowW(None, 'MapleStory')
        rect = wintypes.RECT()
        user32.GetWindowRect(handle, ctypes.pointer(rect))
        position = win32gui.GetWindowRect(handle)
        x, y, w, h = position
        rune_region = (x + 381, y + 143, x + 957, y + 371)  # 1366x768
        return ImageGrab.grab(rune_region, all_screens=True)
    except Exception as e:
        print(f"[Rune] Failed to capture rune region: {e}")
        return None


# ---------------------------------------------------------------------------
# API solver
# ---------------------------------------------------------------------------

def _solve_api():
    """
    Capture a screenshot and send it to the external rune solver API.
    
    Sends the image as a raw numpy array (img.tolist()) for compatibility
    with the current API server. TODO: migrate API server to accept base64
    PNG for ~50-100x smaller payloads and ~2s latency improvement.
    
    Returns:
        list[str]: Arrow directions, or empty list on failure.
    """
    screenshot = _capture_rune_region()
    if screenshot is None:
        return []

    # Send as raw numpy array (API server expects nested list format)
    try:
        img = np.array(screenshot)
        payload = {'image': img.tolist()}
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
# Local CV solver
# ---------------------------------------------------------------------------

def _solve_local():
    """
    Capture a screenshot and solve locally via OpenCV gradient analysis.
    
    Returns:
        list[str]: Arrow directions sorted left-to-right, or empty list on failure.
    """
    screenshot = _capture_rune_region()
    if screenshot is None:
        return []

    # Convert PIL image to BGRA numpy array for OpenCV processing
    img_array = np.array(screenshot)
    if img_array.shape[2] == 3:
        img_bgra = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGRA)
    else:
        img_bgra = cv2.cvtColor(img_array, cv2.COLOR_RGBA2BGRA)

    results = _find_arrow_directions(img_bgra)
    return [direction for direction, _pos in results]


def _find_arrow_directions(img):
    """
    Detect arrow directions in a BGRA image using color-agnostic gradient analysis.

    Uses two strategies to handle arrows of any color:
    1. Generalized HSV gradient tracing — scans for saturated, bright pixels
       and traces smooth hue gradients in 4 directions. Uses the signed
       direction of hue change to determine arrow orientation.
    2. Contour-based fallback — isolates arrow pixels via saturation/brightness
       masking, finds contours, and uses moment-based centroid offset to
       infer direction when gradient tracing finds fewer than 4 arrows.

    Based on the approach from qlvbrknp/maple-bot, generalized to detect
    gradients of any color instead of only red→green.

    Args:
        img: numpy array in BGRA format.

    Returns:
        list[tuple[str, tuple[int, int]]]: Directions with pixel positions,
            sorted left-to-right by column coordinate.
    """
    bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    rows, cols = h.shape

    # Strategy 1: Generalized gradient tracing (any color)
    results = _trace_hue_gradients(h, s, v, rows, cols)
    if len(results) >= 4:
        return results[:4]

    # Strategy 2: Contour-based moment analysis (fallback)
    fallback = _detect_arrows_by_contour(hsv, rows, cols)
    if len(fallback) >= 4:
        return fallback[:4]

    # Return whichever found more arrows
    return results if len(results) >= len(fallback) else fallback


def _trace_hue_gradients(h, s, v, rows, cols):
    """
    Detect arrows by tracing smooth hue gradients in each cardinal direction.

    Scans for saturated, bright pixels and traces from each candidate in
    all 4 directions looking for a monotonic hue gradient spanning ~20+
    pixels. Arrow direction is inferred from whether hue increases or
    decreases along the trace:
    - Hue increasing along trace → started at warm (tip) end → arrow points
      opposite to trace direction.
    - Hue decreasing → started at cool (tail) end → arrow points in the
      same direction as trace.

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
        """
        Trace a gradient from (r1, c1) in direction (dr, dc).

        Returns:
            tuple[int, int]: (steps, net_hue_change) where net_hue_change
                is positive if hue increases along the trace.
        """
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

    # Direction lookup: (dr, dc) → (dir_if_hue_increasing, dir_if_hue_decreasing)
    # Hue increases along trace → we started at warm/tip end → arrow is opposite
    # Hue decreases along trace → we started at cool/tail end → arrow follows trace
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

    # Scan with step=2 for performance (arrows are ~30px, won't be missed)
    for r in range(r_start, r_end, 2):
        for c in range(c_start, c_end, 2):
            if s[r][c] >= 60 and v[r][c] >= 100 and not near_gradient(r, c):
                direction = find_direction(r, c)
                if direction:
                    directions.append((direction, (r, c)))
                    if len(directions) >= 4:
                        return sorted(directions, key=lambda x: x[1][1])

    return sorted(directions, key=lambda x: x[1][1])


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
