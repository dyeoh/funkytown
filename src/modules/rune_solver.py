"""
Rune solver module providing two solver backends:
- API solver: sends screenshot to external rune solver service
- Local solver: uses OpenCV gradient analysis to detect arrow directions

The active solver is selected via GUI config (Automation > Rune Solver Mode).
"""

import base64
import ctypes
import io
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
    
    Returns:
        list[str]: Arrow directions, or empty list on failure.
    """
    screenshot = _capture_rune_region()
    if screenshot is None:
        return []

    # Encode as base64 PNG
    try:
        buf = io.BytesIO()
        screenshot.save(buf, format='PNG')
        payload = {'image': base64.b64encode(buf.getvalue()).decode()}
        buf.close()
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
    Detect arrow directions in a BGRA image via HSV gradient analysis.
    
    Arrows are identified by finding red starting pixels and tracing
    gradients that end at green-ish hue values (~30 pixels long).
    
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
    valid_gradient = []
    directions = []

    def hue_is_red(r, c):
        return 5 <= h[r][c] <= 12 and s[r][c] >= 65 and v[r][c] >= 128

    def hue_is_valid(r1, c1, r2, c2, diff):
        return (abs(int(h[r1][c1]) - int(h[r2][c2])) <= diff
                and s[r2][c2] >= 150 and v[r2][c2] >= 150
                and h[r2][c2] <= 70)

    def near_gradient(r, c):
        for i, j in valid_gradient:
            if abs(i - r) < 15 and abs(c - j) < 15:
                return True
        return False

    def gradient_exists(r1, c1, delta_r, delta_c):
        if near_gradient(r1, c1):
            return False
        tmp_r, tmp_c = r1, c1
        for _ in range(30):
            r2 = tmp_r + delta_r
            c2 = tmp_c + delta_c
            if not (0 <= r2 < rows and 0 <= c2 < cols):
                break
            if not hue_is_valid(tmp_r, tmp_c, r2, c2, 10):
                break
            if 50 <= h[r2][c2] <= 70:
                valid_gradient.append((r1, c1))
                return True
            tmp_r, tmp_c = r2, c2
        return False

    def find_direction(r, c):
        if gradient_exists(r, c, 0, -1):
            return "right"
        if gradient_exists(r, c, 0, 1):
            return "left"
        if gradient_exists(r, c, -1, 0):
            return "down"
        if gradient_exists(r, c, 1, 0):
            return "up"
        return None

    # Scan the rune captcha region for arrow gradients
    for r in range(150, min(575, rows)):
        for c in range(150, min(950, cols)):
            if hue_is_red(r, c) and not near_gradient(r, c):
                direction = find_direction(r, c)
                if direction:
                    directions.append((direction, (r, c)))

    return sorted(directions, key=lambda x: x[1][1])
