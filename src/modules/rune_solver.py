"""
Rune solver module providing two solver backends:
- API solver: sends the rune crop to the external rune solver service
- Local solver: the service's YOLO network run inside the bot
  (src/detection/rune_model.py)

The active solver is selected via GUI config (Automation > Rune Solver Mode).
Each backs the other up: API mode falls back to the local model when the
service gives fewer than four arrows, and local mode uses the API when the
bot has no model file.
"""

import base64
import json
import threading

import cv2
import requests

from src.common import config
from src.common.local_settings import local_settings
from src.detection.rune_model import RuneModel

ARROWS_WANTED = 4
API_TIMEOUT_S = (3.0, 10.0)     # to connect, to answer: a service that is not there fails fast

_model = None
_model_lock = threading.Lock()


def solve_rune():
    """
    Dispatch to the configured rune solver backend.

    Reads 'Rune Solver Mode' from automation settings:
    - 'api': sends the crop to the external solver API (falls back to the local model)
    - 'local': the local model (the API when there is no model)

    Returns:
        list[str]: Arrow directions (e.g. ['up', 'down', 'left', 'right']),
                   or empty list on failure.
    """
    if _get_solver_mode() == 'local':
        return _solve_local()

    # API mode with automatic local fallback
    result = _solve_api()
    if len(result) >= ARROWS_WANTED:
        return result

    print("[Rune] API returned insufficient results, falling back to the local model")
    # A fresh crop for the model. What the API did find is kept when the model
    # finds nothing, so the caller still sees that a rune is on screen.
    return _solve_model() or result


def preload():
    """Load the local model in the background, so the first rune does not wait for it."""
    thread = threading.Thread(target=local_model, name='rune-model-load', daemon=True)
    thread.start()
    return thread


def local_model():
    """The local model, loaded on first use (once; a failed load is not retried)."""
    global _model
    with _model_lock:
        if _model is None:
            _model = RuneModel()
        return _model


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
        link = local_settings.get_rune_solver_url() + '/predict'
        r = requests.post(url=link, json=payload, timeout=API_TIMEOUT_S)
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
# Local solver: the YOLO network inside the bot
# ---------------------------------------------------------------------------

def _solve_local():
    """
    Local mode: the model, or the API when the bot has no model.

    Returns:
        list[str]: Arrow directions left to right, or empty list on failure.
    """
    model = local_model()
    if model.available:
        return _solve_model()
    print(f"[Rune] No local model ({model.problem}), using the API")
    return _solve_api()


def _solve_model():
    """
    Read the rune crop with the local model.

    Returns:
        list[str]: Arrow directions left to right, or empty list on failure.
    """
    model = local_model()
    if not model.available:
        print(f"[Rune] No local model ({model.problem})")
        return []
    crop = _capture_rune_region()
    if crop is None:
        return []
    try:
        directions = model.read(crop)
    except cv2.error as e:
        print(f"[Rune] Local model failed: {e}")
        return []
    print(f"[Rune] Local model found {len(directions)} arrows: {directions}")
    return directions
