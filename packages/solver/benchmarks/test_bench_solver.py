"""Budgets of the rune solver (docs/standards/performance.md).

The decoding is measured on stand-in outputs of the real shapes and runs everywhere. The
full read needs the real model (Git LFS): without it that benchmark skips, as on CI.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import Deadline
from maple_devtools.bench import budget_limit, micros_per_call
from maple_solver.loading import ModelSlot
from maple_solver.manifest import ModelFault, NoModel
from maple_solver.rune.network import (
    RUNE_MODEL_ID,
    RuneNetwork,
    decode,
    detect,
    left_to_right,
    load_rune_network,
    read_settings,
)

pytestmark = pytest.mark.bench

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "assets" / "models.toml"
SETTINGS = ROOT / "assets" / "detection" / "rune" / "rune.json"
CROP = ROOT / "tests" / "fixtures" / "rune" / "crop_0_uurr.png"
GRIDS = (52, 26, 13)  # the three outputs of a 416 input
CHANNELS = 3 * (5 + 4)  # three anchors of five box fields and four classes
DECODE_CALLS = 50
READ_CALLS, READ_ROUNDS = 1, 3
MICROS_PER_MS = 1000.0
LOAD_WAIT_S = 300.0


@pytest.fixture(scope="module")
def rune_network() -> RuneNetwork:
    network = ModelSlot(RUNE_MODEL_ID, lambda: load_rune_network(MANIFEST)).get(Deadline.after(LOAD_WAIT_S))
    if isinstance(network, NoModel) and network.fault in (ModelFault.MISSING, ModelFault.LFS_POINTER):
        pytest.skip(f"no rune model in this checkout: {network.detail}")
    assert not isinstance(network, NoModel), network
    return network


def test_decoding_one_read():
    settings = read_settings(SETTINGS)
    rng = np.random.default_rng(3)
    heads = [rng.normal(-4.0, 2.0, (CHANNELS, grid, grid)).astype(np.float32) for grid in GRIDS]  # some 20 arrows

    def decode_and_order() -> None:
        boxes, scores = decode(heads, settings)
        left_to_right(detect(boxes, scores, settings.conf, settings.nms))

    elapsed_ms = micros_per_call(decode_and_order, calls=DECODE_CALLS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.rune_decode")


@pytest.mark.model
def test_one_read_with_the_real_network(rune_network):
    crop = cv2.imread(str(CROP))
    assert crop is not None

    elapsed_ms = micros_per_call(lambda: rune_network.read(crop), calls=READ_CALLS, rounds=READ_ROUNDS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.rune_read")
