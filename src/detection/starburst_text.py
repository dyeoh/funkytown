"""Is the text at a starburst sighting the Lie Detector notice's own? An adapter over maple_solver.entry_notice.text.

The check (the cut-out, its features, the learned weights, the bar ``TEXT_MIN``) and why it
is so, measured on 2026-12-21, are in ``maple_solver.entry_notice.text``. The weights are a
model of the manifest (``assets/models.toml``, ``entry_notice_text``): the file at
``WEIGHTS_PATH`` is used only when it is the one the manifest describes.

This module keeps the names legacy callers use (the Notifier, the tests, and the research
repository's ``datasets/starburst_text/train.py``, which fits the weights with this module's
``cutout`` and ``features``) and does what the package may not: it reads the weights once, at
the first score, prints why they are not used, and reads the setting ``lie_detector.text_check``.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import numpy as np
from maple_solver.entry_notice.text import (
    BLOCK_H,
    BLOCK_W,
    PAD,
    RIM,
    SCALE,
    STROKE_KERNEL_PX,
    TEXT_MIN,
    TEXT_MODEL_ID,
    TURNS,
    TextWeightsError,
    cutout,
    features,
    is_other_text,
    load_text_weights,
)
from maple_solver.entry_notice.text import text_score as _score_with
from maple_solver.manifest import ModelError, ModelFault, read_manifest

from src.common.local_settings import local_settings

__all__ = ['BLOCK_H', 'BLOCK_W', 'CHECK_DEFAULT', 'MODELS_FILE', 'PAD', 'RIM', 'SCALE', 'SETTING', 'STROKE_KERNEL',
           'TEXT_MIN', 'TURNS', 'WEIGHTS_PATH', 'check_refuses', 'cutout', 'features', 'is_other_text', 'text_score']

WEIGHTS_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'detection',
                            'lie_detector', 'starburst_text_weights.npy')
MODELS_FILE = Path(__file__).resolve().parents[2] / 'assets' / 'models.toml'
STROKE_KERNEL = np.ones((STROKE_KERNEL_PX, STROKE_KERNEL_PX), np.uint8)    # at full size a letter's stroke is 2-3 px wide
SETTING = 'lie_detector.text_check'  # true: a confirmed sighting under TEXT_MIN is ignored
CHECK_DEFAULT = False                # until it has been watched live, the score is only recorded

_cache = {}


def text_score(frame, found):
    """How much the text at FOUND is the notice's own: about +1 for the notice, -1 for other text.

    None when it cannot be told (no weights, no frame, no sighting).
    """
    return _score_with(_weights(), frame, found)


def check_refuses():
    """True when a sighting whose text is not the notice's is to be ignored (the setting)."""
    return bool(local_settings.get(SETTING, CHECK_DEFAULT))


def _weights():
    """The weight vector (None if the asset is missing or not the manifest's)."""
    if 'weights' not in _cache:
        _cache['weights'] = _read_weights()
    return _cache['weights']


def _read_weights():
    """The weights at WEIGHTS_PATH, checked against the manifest's entry; None (and why, printed) if not usable.

    A missing file says nothing, as legacy did.
    """
    try:
        entry = read_manifest(MODELS_FILE).entry(TEXT_MODEL_ID)
        return load_text_weights(replace(entry, file=Path(WEIGHTS_PATH)))
    except TextWeightsError as error:
        print(f"[Starburst] text weights have {error.values} values, {error.wanted} wanted: not used")
    except ModelError as error:
        if error.fault is not ModelFault.MISSING:
            print(f"[Starburst] text weights not used: {error}")
    return None
