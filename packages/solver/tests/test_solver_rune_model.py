"""The real rune network (Git LFS) on crops the service saved, with PyTorch's answers.

The model is loaded once for this module. Without the file (a checkout without
git-lfs, or CI) the tests skip; leave them out with ``-m "not model"``.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import pytest
from maple_core.timing import Deadline
from maple_solver.loading import ModelSlot
from maple_solver.manifest import ModelFault, NoModel
from maple_solver.rune.network import RUNE_MODEL_ID, RuneNetwork, load_rune_network

pytestmark = pytest.mark.model

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "assets" / "models.toml"
FIXTURES = ROOT / "tests" / "fixtures" / "rune"
LETTERS = {"u": "up", "d": "down", "l": "left", "r": "right"}
LOAD_WAIT_S = 300.0
ABSENT = (ModelFault.MISSING, ModelFault.LFS_POINTER)


@pytest.fixture(scope="module")
def rune_network() -> RuneNetwork:
    network = ModelSlot(RUNE_MODEL_ID, lambda: load_rune_network(MANIFEST)).get(Deadline.after(LOAD_WAIT_S))
    if isinstance(network, NoModel) and network.fault in ABSENT:
        pytest.skip(f"no rune model in this checkout: {network.detail}")
    assert not isinstance(network, NoModel), network  # any other fault is a broken model: fail
    return network


def test_the_real_network_reads_saved_crops_as_pytorch_does(rune_network):
    answers = json.loads((FIXTURES / "answers.json").read_text(encoding="utf-8"))
    assert len(answers) >= 6
    for name, answer in answers.items():
        crop = cv2.imread(str(FIXTURES / name))
        assert crop is not None, name
        assert rune_network.read(crop) == [LETTERS[letter] for letter in answer], name


def test_the_real_network_has_the_settings_of_rune_json(rune_network):
    settings = rune_network.settings
    assert settings.model == "rune_yolov4_mish_416.onnx"
    assert settings.input_px == 416
    assert list(settings.outputs) == ["head8", "head16", "head32"]
