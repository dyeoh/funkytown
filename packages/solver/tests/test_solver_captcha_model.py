"""The real captcha networks on the recorded strips (the files are in git, not Git LFS: these always run).

The reader is loaded once for this module, through the repository's manifest.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from maple_core.timing import Deadline
from maple_solver.captcha.names import read_name_list
from maple_solver.captcha.reader import CAPTCHA_MODEL_ID, READ_FRAMES, CaptchaReader, load_captcha_reader
from maple_solver.loading import ModelSlot
from maple_solver.manifest import NoModel

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "assets" / "models.toml"
NAMES = ROOT / "assets" / "detection" / "lie_detector" / "captcha_clip" / "names.txt"
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
LOAD_WAIT_S = 120.0
RECORDED = [
    ("maple2_ingMark_strips.npz", "ingMark"),  # Maple2 2026-11-29, accepted by the game
    ("real_itmentB_strips.npz", "itmentB"),  # Maple 2026-12-10
    ("real_Papyru_strips.npz", "Papyru"),  # one network used to drop the 'P' at the left edge
    ("real_PacPin_strips.npz", "PacPin"),
]


@pytest.fixture(scope="module")
def reader() -> CaptchaReader:
    loaded = ModelSlot(CAPTCHA_MODEL_ID, lambda: load_captcha_reader(MANIFEST)).get(Deadline.after(LOAD_WAIT_S))
    assert not isinstance(loaded, NoModel), loaded
    return loaded


@pytest.fixture(scope="module")
def names():
    loaded = read_name_list(NAMES)
    assert loaded is not None
    return loaded


def _strips(fixture):
    return np.load(FIXTURES / fixture)["strips"][:READ_FRAMES]


@pytest.mark.parametrize(("fixture", "answer"), RECORDED)
def test_the_networks_read_the_recorded_strips(reader, names, fixture, answer):
    strips = _strips(fixture)
    reading = reader.read(strips)
    assert reading.answer == answer
    assert len(reading.texts) == 3
    assert reading.agreement >= 2 / 3
    assert reader.read(strips, names=names).listed == answer  # the names keep a right answer


def test_the_label_in_each_recording_is_the_answer_listed_here():
    for fixture, answer in RECORDED:
        assert str(np.load(FIXTURES / fixture)["label"]) == answer


def test_readings_of_any_length_follow_each_other(reader):
    strips = np.load(FIXTURES / "real_PacPin_strips.npz")["strips"]
    first = reader.read(strips).answer
    for frames in (1, 16):  # the batch size changes between calls
        assert len(reader.read(strips[:frames]).texts) == 3
    assert first == reader.read(strips).answer == "PacPin"


def test_size_only_capitals_are_answered_in_lower_case(reader):
    assert not set("COSUVWXZ") & set(reader.charset)
    assert set("cosuvwxz") <= set(reader.charset)


def test_three_networks_score_the_letters_and_the_blank(reader):
    log_probs = reader.log_probs(_strips("real_PacPin_strips.npz"))
    assert len(log_probs) == 3
    for lp in log_probs:
        assert lp.shape[1] == len(reader.charset) + 1
        assert np.allclose(np.exp(lp).sum(axis=1), 1.0, atol=1e-4)
