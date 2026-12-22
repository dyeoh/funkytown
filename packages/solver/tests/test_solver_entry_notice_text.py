"""The text check of an entry notice sighting: the cut-out, its features, the weights from the manifest, the score.

The pictures the repository holds are regression checks: most of these notices were among the
ones the weights were fitted on. How the check does on notices it was not fitted on is measured
where the weights are made (see ``maple_solver.entry_notice.text``).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.entry_notice.detector import PIN_CHECKS, NoticeDetector
from maple_solver.entry_notice.matching import TILTS, NoticeMatcher, Sighting, best_of
from maple_solver.entry_notice.text import (
    BLOCK_H,
    BLOCK_W,
    PAD,
    TEXT_MIN,
    TEXT_MODEL_ID,
    TURNS,
    TextWeightsError,
    cutout,
    features,
    is_other_text,
    load_text_weights,
    text_score,
    weights_size,
)
from maple_solver.manifest import ModelError, ModelFault, read_manifest
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
MANIFEST = ROOT / "assets" / "models.toml"
ROUND = len(TILTS) + PIN_CHECKS + 1
NOTICES = [
    "starburst_countdown09.jpg",
    "starburst_green.jpg",
    "starburst_round_covered.jpg",
    "starburst_lost_over_scenery.jpg",
    "starburst_tilted_2.png",
    "starburst_turned_faint_1.png",
    "starburst_rainbow_3.png",
]
BANNERS = ["starburst_neg_boss_banner_1.png", "starburst_neg_boss_banner_2.png", "starburst_neg_boss_banner_3.png"]


@pytest.fixture(scope="module")
def weights() -> np.ndarray:
    return load_text_weights(read_manifest(MANIFEST).entry(TEXT_MODEL_ID))


@pytest.fixture(scope="module")
def matcher() -> NoticeMatcher:
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file("detection/lie_detector/starburst_text_edges.png")
    assert entry is not None
    return NoticeMatcher(registry.load(entry.id, decode=Decode.GRAY))


def picture(name: str) -> np.ndarray:
    image = cv2.imread(str(FIX / name))
    assert image is not None, name
    return image


def confirmed(matcher: NoticeMatcher, frame: np.ndarray) -> Sighting:
    detector = NoticeDetector(matcher, FakeClock())
    for _ in range(ROUND):
        if detector.update(frame):
            assert detector.last is not None
            return detector.last
    raise AssertionError("not confirmed")


@pytest.mark.parametrize("name", NOTICES)
def test_a_notice_is_the_notices_text(matcher, weights, name):
    frame = picture(name)
    score = text_score(weights, frame, confirmed(matcher, frame))
    assert score is not None
    assert score >= 0.7
    assert not is_other_text(score)


def test_the_game_menu_is_other_text(matcher, weights):
    frame = picture("starburst_neg_game_menu.jpg")
    score = text_score(weights, frame, confirmed(matcher, frame))
    assert score is not None
    assert score <= -0.6
    assert is_other_text(score)


@pytest.mark.parametrize("name", BANNERS)
def test_a_boss_banner_is_other_text(matcher, weights, name):
    frame = picture(name)
    found = best_of(matcher, frame, (0.0, *TILTS))
    score = text_score(weights, frame, found)
    assert score is not None
    assert score <= -0.5


def test_the_score_is_the_best_of_the_small_turns(matcher, weights):
    frame = picture("starburst_rainbow_1.png")
    found = confirmed(matcher, frame)
    each = [float(features(cutout(frame, found, turn)) @ weights) for turn in TURNS]
    assert text_score(weights, frame, found) == max(each)
    assert max(each) - min(each) > 0.02


def test_the_cut_out_is_the_text_block_upright_with_its_rim(matcher, weights):
    frame = picture("starburst_tilted_1.png")
    found = confirmed(matcher, frame)
    cut = cutout(frame, found)
    assert cut.shape == (BLOCK_H + 2 * PAD, BLOCK_W + 2 * PAD, 3)
    upright = cutout(frame, replace(found, angle=0.0))
    assert np.abs(cut.astype(int) - upright.astype(int)).mean() > 5
    vector = features(cut)
    assert vector.shape == weights.shape == (weights_size(),)
    assert vector.dtype == np.float32
    assert abs(float(vector.mean())) < 1e-4
    assert float(np.linalg.norm(vector)) == pytest.approx(1.0, abs=1e-3)


def test_a_sighting_at_the_frames_edge_can_be_scored(weights):
    corner = Sighting(score=0.6, box=(-40, -30, 168, 144), centre=(44, 42))
    assert isinstance(text_score(weights, picture("starburst_green.jpg"), corner), float)


def test_a_flat_picture_says_nothing_either_way(weights):
    flat = np.full((400, 400, 3), 90, np.uint8)
    score = text_score(weights, flat, Sighting(score=0.8, box=(116, 128, 168, 144), centre=(200, 200)))
    assert score == pytest.approx(0.0, abs=1e-3)
    assert not is_other_text(score)


def test_nothing_is_told_without_weights_a_colour_frame_or_a_sighting(weights):
    frame = picture("starburst_green.jpg")
    found = Sighting(score=0.8, box=(648, 196, 168, 144), centre=(732, 268))
    assert text_score(None, frame, found) is None
    assert text_score(weights, None, found) is None
    assert text_score(weights, frame, None) is None
    assert text_score(weights, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), found) is None
    assert not is_other_text(None)


def test_the_bar_sits_far_under_every_notice_and_over_the_menu():
    assert is_other_text(TEXT_MIN - 0.01)
    assert not is_other_text(TEXT_MIN)
    assert not is_other_text(float("nan"))
    assert -0.6 < TEXT_MIN < 0.1


# --- the weights from the manifest -----------------------------------------------------------------


def test_the_manifest_lists_the_weights_with_what_is_known():
    entry = read_manifest(MANIFEST).entry(TEXT_MODEL_ID)
    assert entry.file.name == "starburst_text_weights.npy"
    assert entry.settings is None
    assert entry.size_bytes == entry.file.stat().st_size
    assert entry.evaluations


def test_the_weights_are_one_float_per_pixel_of_the_halved_cut_out(weights):
    assert weights.dtype == np.float32
    assert weights.shape == (weights_size(),)
    assert weights_size() == 7360


def entry_for(path: Path):
    return replace(read_manifest(MANIFEST).entry(TEXT_MODEL_ID), file=path)


def test_a_missing_file_is_missing(tmp_path):
    with pytest.raises(ModelError) as raised:
        load_text_weights(entry_for(tmp_path / "missing.npy"))
    assert raised.value.fault is ModelFault.MISSING


def test_another_file_is_refused_before_it_is_read(tmp_path):
    other = tmp_path / "weights.npy"
    np.save(other, np.ones(weights_size(), np.float32))
    with pytest.raises(ModelError) as raised:
        load_text_weights(entry_for(other))
    assert raised.value.fault is ModelFault.WRONG_FILE


def describe(path: Path):
    from maple_solver.manifest import sha256_of

    return replace(entry_for(path), size_bytes=path.stat().st_size, sha256=sha256_of(path))


def test_weights_of_another_size_are_refused_with_their_counts(tmp_path):
    wrong = tmp_path / "weights.npy"
    np.save(wrong, np.zeros(100, np.float32))
    with pytest.raises(TextWeightsError) as raised:
        load_text_weights(describe(wrong))
    assert (raised.value.values, raised.value.wanted) == (100, weights_size())
    assert raised.value.fault is ModelFault.UNREADABLE


def test_a_file_numpy_cannot_read_is_unreadable(tmp_path):
    bad = tmp_path / "weights.npy"
    bad.write_bytes(b"not an array at all")
    with pytest.raises(ModelError) as raised:
        load_text_weights(describe(bad))
    assert raised.value.fault is ModelFault.UNREADABLE
    assert not isinstance(raised.value, TextWeightsError)


def test_weights_stored_in_another_shape_or_type_are_flattened_to_float32(tmp_path):
    other = tmp_path / "weights.npy"
    np.save(other, np.arange(weights_size(), dtype=np.float64).reshape(80, 92))
    loaded = load_text_weights(describe(other))
    assert loaded.dtype == np.float32
    assert loaded.shape == (weights_size(),)
    assert loaded[-1] == weights_size() - 1
