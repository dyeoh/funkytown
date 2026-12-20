"""Budgets of the rune and captcha solvers and the Lie Detector around the reader (docs/standards/performance.md).

The rune decoding is measured on stand-in outputs of the real shapes and runs everywhere. The
full rune read needs the real model (Git LFS): without it that benchmark skips, as on CI. The
captcha networks are in git, so their benchmarks always run, on a recorded strip. The Lie
Detector's are measured on a recorded panel put on a recorded game frame, with the notice's
pictures from the asset registry.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import Deadline, FakeClock
from maple_devtools.bench import budget_limit, micros_per_call
from maple_solver.captcha.answer import name_answer
from maple_solver.captcha.names import read_name_list
from maple_solver.captcha.reader import CAPTCHA_MODEL_ID, READ_FRAMES, CaptchaReader, load_captcha_reader
from maple_solver.lie_detector.attempts import OutcomeWatch
from maple_solver.lie_detector.panel import PanelFinder
from maple_solver.lie_detector.pass_notice import PassNotice
from maple_solver.lie_detector.strips import PANEL_CHECK_EVERY, StripReading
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
from maple_vision.assets.registry import AssetRegistry, Decode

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
STRIPS = ROOT / "tests" / "fixtures" / "lie_detector" / "real_PacPin_strips.npz"
NAMES = ROOT / "assets" / "detection" / "lie_detector" / "captcha_clip" / "names.txt"
CAPTCHA_CALLS, CAPTCHA_ROUNDS = 1, 3
LIE_DETECTOR = ROOT / "tests" / "fixtures" / "lie_detector"
PANEL_AT = (380, 290)  # where the recorded panel is put on the game frame
LIE_CALLS, LIE_ROUNDS = 3, 5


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


@pytest.fixture(scope="module")
def captcha_reader() -> CaptchaReader:
    reader = ModelSlot(CAPTCHA_MODEL_ID, lambda: load_captcha_reader(MANIFEST)).get(Deadline.after(LOAD_WAIT_S))
    assert not isinstance(reader, NoModel), reader
    return reader


def test_one_captcha_read_of_a_whole_run(captcha_reader):
    strips = np.load(STRIPS)["strips"][:READ_FRAMES]
    assert len(strips) == READ_FRAMES

    def read() -> None:
        captcha_reader.read(strips)

    elapsed_ms = micros_per_call(read, calls=CAPTCHA_CALLS, rounds=CAPTCHA_ROUNDS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.captcha_read")


def test_the_name_search_of_one_reading(captcha_reader):
    names = read_name_list(NAMES)
    assert names is not None
    strips = np.load(STRIPS)["strips"][:READ_FRAMES]
    log_probs = captcha_reader.log_probs(strips)
    reading = captcha_reader.read(strips)
    clock = FakeClock()  # never moves: the whole search is measured, never cut short

    def search() -> None:
        name_answer(log_probs, captcha_reader.charset, reading, names, clock=clock)

    elapsed_ms = micros_per_call(search, calls=CAPTCHA_CALLS, rounds=CAPTCHA_ROUNDS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.captcha_names")


@pytest.fixture(scope="module")
def game_frames() -> tuple[np.ndarray, np.ndarray]:
    """A recorded 1366x768 game frame, and the same with a recorded panel on it."""
    game = cv2.imread(str(LIE_DETECTOR / "starburst_round.jpg"))
    crop = cv2.imread(str(LIE_DETECTOR / "panel_58s.jpg"))
    assert game is not None
    assert crop is not None
    panel = game.copy()
    panel[PANEL_AT[1] : PANEL_AT[1] + crop.shape[0], PANEL_AT[0] : PANEL_AT[0] + crop.shape[1]] = crop
    return game, panel


def test_the_panel_searched_for_in_a_whole_frame(game_frames):
    game, panel = game_frames
    finder = PanelFinder()
    assert finder.find(panel).at is not None

    with_panel = micros_per_call(lambda: finder.find(panel), calls=LIE_CALLS, rounds=LIE_ROUNDS)
    without = micros_per_call(lambda: finder.find(game), calls=LIE_CALLS, rounds=LIE_ROUNDS)
    assert max(with_panel, without) / MICROS_PER_MS <= budget_limit("solver.lie_panel_find")


def test_five_frames_of_a_strip_reading(game_frames):
    _game, panel = game_frames
    at = PanelFinder().find(panel).at
    assert at is not None

    def five_frames() -> None:
        reading = StripReading(at)
        for _ in range(PANEL_CHECK_EVERY):
            reading.add(panel)

    elapsed_ms = micros_per_call(five_frames, calls=LIE_CALLS * 10, rounds=LIE_ROUNDS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.lie_strip_frames")


def test_one_look_after_an_answer_with_nothing_to_see(game_frames):
    game, _panel = game_frames
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file("ui/dialog/lie_detector_passed_text.png")
    assert entry is not None
    sprites = [registry.load("ui.macro.btok_normal"), registry.load("ui.macro.btok_mouseover")]
    watch = OutcomeWatch(PanelFinder(), PassNotice(registry.load(entry.id, decode=Decode.COLOUR), sprites))
    assert watch.look(game) is None

    elapsed_ms = micros_per_call(lambda: watch.look(game), calls=LIE_CALLS, rounds=LIE_ROUNDS) / MICROS_PER_MS
    assert elapsed_ms <= budget_limit("solver.lie_outcome_look")
