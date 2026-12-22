"""Violetta Lie Detector: which slot the made-up Violetta ends in. An adapter over maple_solver.violetta (ADR-0009).

What is seen in a frame and what is decided from it are in the package: the figure network's
input and output in ``maple_solver.violetta.figures``, the start slot in ``reveal``, the window
and its cyan buttons in ``window``, the shuffle in ``shuffle`` (the global fit, or ``two_pass``
when it has no answer), the turns in ``tracker``.

This module keeps the names legacy callers use (the solver, the tests and the research
repository's scripts) and does what the package may not:

* the sprites are read here, as legacy read them (``load_sprite``: they are not pinned in the
  asset manifest, docs/port-backlog.md);
* the network is read when an ``MseaFinder`` is made, once a round, as before, but only when it is
  the file ``assets/models.toml`` describes (``violetta_figures``);
* the ``[Violetta]`` lines legacy printed.
"""

import os
from dataclasses import replace
from pathlib import Path

import cv2
from maple_solver.manifest import read_manifest
from maple_solver.violetta.figures import (
    MAX_FIGURES,
    NET_CELL_PX,
    NET_SCALE,
    NET_STACK,
    NET_STRIP_Y,
    NET_WIDTH,
    PEAK_MIN,
    PEAK_NMS,
    STACK_GAP_S,
    VIOLETTA_MODEL_ID,
    FigureFinder,
    decode,
    load_figure_net,
)
from maple_solver.violetta.reveal import (
    ARROW_DOMINANCE,
    ARROW_HALF,
    ARROW_ROWS,
    REVEAL_HALF,
    REVEAL_STRIP,
    RevealReader,
)
from maple_solver.violetta.shuffle import MARGIN_CAP
from maple_solver.violetta.shuffle import pin_shuffle as _pin_shuffle
from maple_solver.violetta.stage import MIN_SCORE, MOTION_PAD_S, REST_Y, SLOT_CENTRES, SLOTS, STILL_PX, STILL_Y_PX
from maple_solver.violetta.stage import motion_only as _motion_only  # the research repository's round scripts use it
from maple_solver.violetta.tracker import (
    CYAN_FRAMES,
    FIT_WINDOW_S,
    MAX_TURN_GAP_S,
    MIN_SHUFFLE_S,
    MOTION_RUN,
    SETTLE_S,
    TurnResult,
)
from maple_solver.violetta.tracker import ViolettaTracker as _Tracker
from maple_solver.violetta.two_pass import (
    COAST_DAMP,
    DEFAULT_DT_S,
    GATE,
    LOG_SCALE_SIGMA,
    LOG_SCALE_SIGMA_S,
    LS_RANGE,
    MAX_LS_SPEED,
    MAX_SPEED,
    MIN_VEL_DT_S,
    POS_SIGMA_PX,
    SPEED_PX_S,
    STAGE_X,
    STAGE_Y,
    UNMATCHED_COST,
    VEL_SMOOTH,
    pin_two_pass,
    track_from_rest,
)
from maple_solver.violetta.window import (
    BUTTON_ACTIVE,
    BUTTON_MARGIN,
    BUTTON_ROW,
    FRAME_DIFF,
    FRAME_MATCH,
    WINDOW_H,
    WINDOW_W,
    buttons_active,
    window_present,
)

from src.detection import violetta_fit

__all__ = ['ARROW_DOMINANCE', 'ARROW_HALF', 'ARROW_ROWS', 'ASSETS', 'BUTTON_ACTIVE', 'BUTTON_MARGIN', 'BUTTON_ROW',
           'COAST_DAMP', 'CYAN_FRAMES', 'DEFAULT_DT_S', 'FIT_WINDOW_S', 'FRAME_DIFF', 'FRAME_MATCH', 'FRAME_PATH',
           'GATE', 'LOG_SCALE_SIGMA', 'LOG_SCALE_SIGMA_S', 'LS_RANGE', 'MARGIN_CAP', 'MAX_FIGURES', 'MAX_LS_SPEED',
           'MAX_SPEED', 'MAX_TURN_GAP_S', 'MIN_SCORE', 'MIN_SHUFFLE_S', 'MIN_VEL_DT_S', 'MODELS_FILE', 'MOTION_PAD_S',
           'MOTION_RUN', 'NET_CELL_PX', 'NET_PATH', 'NET_SCALE', 'NET_STACK', 'NET_STRIP_Y', 'NET_WIDTH', 'PEAK_MIN',
           'PEAK_NMS', 'PLAIN_PATH', 'POS_SIGMA_PX', 'REST_Y', 'REVEAL_HALF', 'REVEAL_STRIP', 'SETTLE_S', 'SLOTS',
           'SLOT_CENTRES', 'SPECIAL_PATH', 'SPEED_PX_S', 'STACK_GAP_S', 'STAGE_X', 'STAGE_Y', 'STILL_PX',
           'STILL_Y_PX', 'UNMATCHED_COST', 'VEL_SMOOTH', 'WINDOW_H', 'WINDOW_W', 'MseaFinder', 'RevealReader',
           'TurnResult', 'VIOLETTA_MODEL_ID', 'ViolettaTracker', '_motion_only', 'buttons_active', 'decode', 'load_sprite', 'pin_shuffle', 'pin_two_pass',
           'track_from_rest', 'violetta_fit', 'window_present']

ASSETS = os.path.join(os.path.dirname(__file__), '..', '..', 'assets')
NET_PATH = os.path.join(ASSETS, 'detection', 'lie_detector', 'violetta_msea_net3.onnx')
SPECIAL_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.special.png')   # UIWindow7.img/lieDetector/npcSpecial/stand/0
PLAIN_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.plain.png')       # .../npc/stand/0
FRAME_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.frame.png')       # .../back1 (the window, 441x318)
MODELS_FILE = Path(__file__).resolve().parents[2] / 'assets' / 'models.toml'


class MseaFinder(FigureFinder):
    """The package's finder with the network at PATH, read when it is made.

    Raises maple_solver's ModelError when the file is missing or not the one the model manifest
    describes (legacy: OpenCV's error for a missing one, and any other network was used).
    """

    def __init__(self, path=NET_PATH):
        entry = read_manifest(MODELS_FILE).entry(VIOLETTA_MODEL_ID)
        super().__init__(load_figure_net(replace(entry, file=Path(path))))


class ViolettaTracker(_Tracker):
    """The target's slot, turn by turn (the package's tracker), with the lines legacy printed."""

    def __init__(self, finder, start_slot=None, reveal=None, frame_sprite=None):
        super().__init__(finder, start_slot, reveal, frame_sprite, pin=_pinned)

    def update(self, window_bgr, t):
        """One frame; returns a TurnResult when an answer window opens, else None."""
        result = super().update(window_bgr, t)
        if result is not None and result.missed_gap_s is not None:
            print(f'[Violetta] {result.missed_gap_s:.1f} s since the last answer: a turn was missed')
        return result


def pin_shuffle(frames):
    """(mapping, margin) for one shuffle: the figure in start slot s ends in slot mapping[s]."""
    pinned = _pinned(frames)
    return pinned.mapping, pinned.margin


def _pinned(frames):
    """The package's answer for one shuffle; prints the fit's line."""
    pinned = _pin_shuffle(frames, fit=_fit, on_failure=_say_fit_failed)
    fit = pinned.moves
    if fit is not None:
        print(f'[Violetta] fit: {fit.mapping} (cost {fit.cost:.0f}, margin {pinned.margin:.0f}, '
              f'{len(fit.fits)} move(s): {[move.mapping for move in fit.fits]}, '
              f'{sum(len(move.tracklets) for move in fit.fits)} tracklets, '
              f'{sum(len(move.shared) for move in fit.fits)} shared)')
    return pinned


def _fit(frames, slots, rest_y):
    """The fit adapter's fit_moves, looked up at every call."""
    return violetta_fit.fit_moves(frames, slots, rest_y)


def _say_fit_failed(error):
    """Legacy's line, printed before the two passes answer."""
    print(f'[Violetta] global fit failed ({error}): two-pass pinning instead')


def load_sprite(path):
    """BGRA sprite (None if missing)."""
    return cv2.imread(path, cv2.IMREAD_UNCHANGED)
