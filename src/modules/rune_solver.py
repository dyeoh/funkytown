"""Rune solver for the legacy bot: an adapter over maple_solver.rune (ADR-0009).

The solving is done by maple_solver: the rune service's YOLO network inside the
bot (checked against assets/models.toml before it loads) and the service's
HTTP API, each the other's fallback. API mode falls back to the local model
when the service gives fewer than four arrows; local mode uses the API when
the bot has no model.

This module keeps what is legacy-only:

* the names the bot calls (``solve_rune``, ``preload``) and ``local_model``;
* where the crop comes from (the capture's frame, cut to the rune area), the
  mode (GUI: Automation > Rune Solver Mode) and the API's address
  (``rune_solver.base_url``), read on every rune as before;
* the lines legacy printed, from each step the solver reports as it happens.
"""

import threading
from pathlib import Path

from maple_solver.loading import ModelSlot
from maple_solver.manifest import NoModel
from maple_solver.rune.api import ApiFailure, ApiReading, RuneApiClient, RuneApiSettings
from maple_solver.rune.network import RUNE_MODEL_ID, load_rune_network
from maple_solver.rune.solver import Fallback, FallbackReason, ModelFailure, RuneMode, RuneSolver

from src.common import config
from src.common.local_settings import local_settings

API_TIMEOUT_S = (3.0, 10.0)     # to connect, to answer: a service that is not there fails fast
MODELS_FILE = Path(__file__).resolve().parents[2] / 'assets' / 'models.toml'

_solver = None
_solver_lock = threading.Lock()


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
    mode = RuneMode.LOCAL if _get_solver_mode() == 'local' else RuneMode.API
    answer = solver().solve(_capture_rune_region, mode=mode, on_step=_print_step)
    return list(answer.directions)


def preload():
    """Load the local model in the background, so the first rune does not wait for it."""
    return solver().model.preload()


def local_model():
    """The local model (a maple_solver RuneNetwork), or NoModel with the reason; loaded once."""
    return solver().network()


def solver():
    """The bot's one RuneSolver, made on first use."""
    global _solver
    with _solver_lock:
        if _solver is None:
            _solver = _make_solver()
        return _solver


def _make_solver():
    api = RuneApiClient(RuneApiSettings(
        base_url=local_settings.get_rune_solver_url,
        connect_timeout_s=API_TIMEOUT_S[0],
        read_timeout_s=API_TIMEOUT_S[1],
    ))
    model = ModelSlot(RUNE_MODEL_ID, lambda: load_rune_network(MODELS_FILE, RUNE_MODEL_ID), on_load=_print_load)
    return RuneSolver(model, api)


def _print_load(result, load_s):
    if isinstance(result, NoModel):
        print(f"[Rune] Local model not usable: {result.detail}")
        return
    print(f"[Rune] Local model ready in {load_s:.1f} s")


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
# What legacy printed for each step
# ---------------------------------------------------------------------------

_API_LINES = {
    ApiFailure.ENCODE_FAILED: "[Rune] Failed to encode image to PNG",
    ApiFailure.PAYLOAD_FAILED: "[Rune] Failed to prepare payload: {detail}",
    ApiFailure.TIMEOUT: "[Rune] Request to rune solver timed out",
    ApiFailure.CONNECTION_FAILED: "[Rune] Failed to connect to rune solver API",
    ApiFailure.HTTP_ERROR: "[Rune] HTTP error from rune solver API: {detail}",
    ApiFailure.REQUEST_FAILED: "[Rune] Request to rune solver failed: {detail}",
    ApiFailure.NO_PREDICTION: "[Rune] Invalid response format from rune solver",
    ApiFailure.EMPTY_PREDICTION: "[Rune] Empty prediction received",
    ApiFailure.NOT_JSON: "[Rune] Failed to parse JSON response: {detail}",
    ApiFailure.BAD_REPLY: "[Rune] Failed to process API response: {detail}",
}


def _print_step(step):
    if isinstance(step, ApiReading):
        _print_api(step)
    elif isinstance(step, Fallback):
        _print_fallback(step)
    else:
        _print_model(step)


def _print_api(reading):
    if reading.prediction is not None:
        print(reading.prediction)
    line = _API_LINES.get(reading.failure)
    if line is not None:
        print(line.format(detail=reading.detail))


def _print_fallback(fallback):
    if fallback.reason is FallbackReason.API_TOO_FEW:
        print("[Rune] API returned insufficient results, falling back to the local model")
        return
    print(f"[Rune] No local model ({fallback.detail}), using the API")


def _print_model(reading):
    if reading.failure is ModelFailure.NO_MODEL:
        print(f"[Rune] No local model ({reading.detail})")
    elif reading.failure is ModelFailure.READ_FAILED:
        print(f"[Rune] Local model failed: {reading.detail}")
    elif reading.failure is None:
        directions = list(reading.directions)
        print(f"[Rune] Local model found {len(directions)} arrows: {directions}")
