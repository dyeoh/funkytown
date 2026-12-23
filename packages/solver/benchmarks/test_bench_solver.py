"""Budgets of the rune and captcha solvers and of the Lie Detector: around the reader, its entry notice and minigames.

See docs/standards/performance.md.

The rune decoding is measured on stand-in outputs of the real shapes and runs everywhere. The
full rune read needs the real model (Git LFS): without it that benchmark skips, as on CI. The
captcha networks are in git, so their benchmarks always run, on a recorded strip. The Lie
Detector's are measured on a recorded panel put on a recorded game frame, with the notice's
pictures from the asset registry. The entry notice's are measured on recorded 1366x768 game frames,
with its template from the asset registry and the text weights from the model manifest.
Violetta's are measured on recorded window crops and on the slowest recorded shuffle.
The figure trackers' are measured on the bundled frames of a recorded round, the lock on a recorded countdown.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import Deadline, FakeClock
from maple_devtools.bench import budget_limit, micros_per_call
from maple_solver.captcha.answer import name_answer
from maple_solver.captcha.names import read_name_list
from maple_solver.captcha.reader import CAPTCHA_MODEL_ID, READ_FRAMES, CaptchaReader, load_captcha_reader
from maple_solver.entry_notice.detector import NoticeDetector
from maple_solver.entry_notice.matching import NoticeMatcher, Sighting
from maple_solver.entry_notice.text import TEXT_MODEL_ID, load_text_weights, text_score
from maple_solver.entry_notice.tracker import NoticeTracker
from maple_solver.figure.lock import PLAY_RECT, LockFinder
from maple_solver.figure.paths import PathTracker
from maple_solver.figure.tracker import FigureTracker
from maple_solver.lie_detector.attempts import OutcomeWatch
from maple_solver.lie_detector.panel import PanelFinder
from maple_solver.lie_detector.pass_notice import PassNotice
from maple_solver.lie_detector.strips import PANEL_CHECK_EVERY, StripReading
from maple_solver.loading import ModelSlot
from maple_solver.manifest import ModelFault, NoModel, read_manifest
from maple_solver.rune.network import (
    RUNE_MODEL_ID,
    RuneNetwork,
    decode,
    detect,
    left_to_right,
    load_rune_network,
    read_settings,
)
from maple_solver.violetta.figures import VIOLETTA_MODEL_ID, FigureFinder, load_figure_net
from maple_solver.violetta.reveal import RevealReader
from maple_solver.violetta.shuffle import pin_shuffle
from maple_solver.violetta.tracker import ViolettaTracker
from maple_solver.violetta.window import BUTTON_ROW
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
NOTICE_TEMPLATE = "detection/lie_detector/starburst_text_edges.png"
NOTICE_CALLS, NOTICE_ROUNDS = 5, 5
NOTICE_UPDATES = 12  # one round of tilts: an update checks the upright notice and one tilt
SWEEP_LOOKS = 4  # the tracker's looks that sweep every other tilt, three a look
FRAME_S = 0.06
VIOLETTA_SPRITES = ROOT / "assets" / "game"
BUTTONS_GREY = 128
VIOLETTA_CALLS, VIOLETTA_ROUNDS = 5, 5
SHUFFLE_CALLS, SHUFFLE_ROUNDS = 1, 3
FIGURE_CLIP = ROOT / "assets" / "detection" / "figure" / "bench_clip.npz"
FIGURE_ROUNDS = 3
FIGURE_EARLIER = 8  # frames the solver keeps (RECENT_FRAMES)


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


# --- the entry notice ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def notice_matcher() -> NoticeMatcher:
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file(NOTICE_TEMPLATE)
    assert entry is not None
    return NoticeMatcher(registry.load(entry.id, decode=Decode.GRAY))


@pytest.fixture(scope="module")
def notice_frames() -> tuple[np.ndarray, np.ndarray]:
    """A recorded 1366x768 frame with the notice, and a busy farming frame without it."""
    notice = cv2.imread(str(LIE_DETECTOR / "starburst_green.jpg"))
    busy = cv2.imread(str(LIE_DETECTOR / "starburst_neg_effects1.jpg"))
    assert notice is not None
    assert busy is not None
    return notice, busy


def test_the_entry_notice_scored_in_a_whole_frame(notice_matcher, notice_frames):
    notice, busy = notice_frames
    assert notice_matcher.score_frame(notice)[0] > notice_matcher.score_frame(busy)[0]

    elapsed = max(
        micros_per_call(lambda frame=frame: notice_matcher.score_frame(frame), calls=NOTICE_CALLS, rounds=NOTICE_ROUNDS)
        for frame in (notice, busy)
    )
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.notice_score_frame")


def test_one_detector_update_without_the_notice(notice_matcher, notice_frames):
    _notice, busy = notice_frames
    clock = FakeClock()

    detectors: list[NoticeDetector] = []

    def round_of_updates() -> None:
        detector = NoticeDetector(notice_matcher, clock)
        detectors.append(detector)
        for _ in range(NOTICE_UPDATES):
            assert not detector.update(busy)
            clock.advance(FRAME_S)

    elapsed = micros_per_call(round_of_updates, calls=1, rounds=NOTICE_ROUNDS) / NOTICE_UPDATES
    # every round measured the plain update: no tilt was pinned (a pinned one checks three tilts a frame)
    assert detectors
    assert all(detector._pin is None for detector in detectors)
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.notice_update")


def test_one_tracker_look_with_the_notice_out_of_sight(notice_matcher, notice_frames):
    notice, busy = notice_frames
    seen = notice_matcher.best_match(notice)
    assert seen is not None
    found: list[bool] = []

    def sweep_of_looks() -> None:
        # a fresh tracker each time: one sweep of every other tilt from its start, nothing carried over
        # from the warm-up or an earlier round (a track, a sighting waiting for its second look)
        tracker = NoticeTracker(notice_matcher, seen=seen)
        tracker.clicked(seen.centre)
        tracker.jumped()
        found.extend(tracker.find(busy, k * FRAME_S)[1] for k in range(SWEEP_LOOKS))

    elapsed = micros_per_call(sweep_of_looks, calls=1, rounds=NOTICE_ROUNDS) / SWEEP_LOOKS
    assert found
    assert not any(found)  # it never took the busy frame for the notice: the look measured is the long one
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.notice_track_frame")


def test_the_text_check_of_one_sighting(notice_frames):
    notice, _busy = notice_frames
    weights = load_text_weights(read_manifest(MANIFEST).entry(TEXT_MODEL_ID))
    found = Sighting(score=0.77, box=(648, 196, 168, 144), centre=(732, 268))
    score = text_score(weights, notice, found)
    assert score is not None
    assert score > 0

    elapsed = micros_per_call(lambda: text_score(weights, notice, found), calls=NOTICE_CALLS * 4, rounds=NOTICE_ROUNDS)
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.notice_text_score")


# --- Violetta --------------------------------------------------------------------------------------


def _violetta_sprite(name: str) -> np.ndarray:
    sprite = cv2.imread(str(VIOLETTA_SPRITES / f"ui.violetta.{name}.png"), cv2.IMREAD_UNCHANGED)
    assert sprite is not None
    return sprite


def test_one_violetta_frame_while_the_reveal_is_read():
    window = cv2.imread(str(LIE_DETECTOR / "violetta_msea_answer_0.png"))  # a real window, the figures at rest
    assert window is not None
    window[slice(*BUTTON_ROW)] = BUTTONS_GREY  # not the answer window: the reveal
    finder = FigureFinder(load_figure_net(read_manifest(MANIFEST).entry(VIOLETTA_MODEL_ID)))
    reveal = RevealReader(_violetta_sprite("special"), _violetta_sprite("plain"))
    tracker = ViolettaTracker(finder, reveal=reveal, frame_sprite=_violetta_sprite("frame"))
    clock = FakeClock()

    def one_frame() -> None:
        assert tracker.update(window, clock.now()) is None
        clock.advance(FRAME_S)

    one_frame()
    read = reveal.frames
    elapsed = micros_per_call(one_frame, calls=VIOLETTA_CALLS, rounds=VIOLETTA_ROUNDS)
    assert reveal.frames >= read + VIOLETTA_CALLS * VIOLETTA_ROUNDS  # the long path: the faces were matched every time
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.violetta_frame")


def test_the_slowest_recorded_violetta_shuffle_decided():
    shuffles = []
    for file in ("violetta_msea_shuffles.json", "violetta_two_moves.json"):
        shuffles += json.loads((LIE_DETECTOR / file).read_text(encoding="utf-8"))["shuffles"]
    frames = [[(t, [tuple(figure) for figure in figures]) for t, figures in shuffle["frames"]] for shuffle in shuffles]

    elapsed = max(
        micros_per_call(lambda each=each: pin_shuffle(each), calls=SHUFFLE_CALLS, rounds=SHUFFLE_ROUNDS)
        for each in frames
    )
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.violetta_shuffle")


# --- the figure minigame ---------------------------------------------------------------------------


@pytest.fixture
def one_opencv_thread():
    """As the solver runs the trackers."""
    threads = cv2.getNumThreads()
    cv2.setNumThreads(1)
    yield
    cv2.setNumThreads(threads)


def _figure_update_ms(make: type[PathTracker] | type[FigureTracker]) -> float:
    """One update of a new field once the target has left its place, over the recorded round's frames.

    Every second frame is solved and the ones before it are handed over, as the solver does when an
    update takes longer than a frame: so motion is measured against a frame that was skipped, whose
    grey is made for it.
    """
    clip = np.load(FIGURE_CLIP)
    frames = [(play, float(t)) for play, t in zip(clip["frames"], clip["times"], strict=True)]
    rows = [(*frames[k], frames[max(0, k - FIGURE_EARLIER) : k]) for k in range(0, len(frames), 2)]
    lock = (float(clip["lock"][0]), float(clip["lock"][1])), clip["mask"].astype(bool), float(clip["t0"])

    def one_round() -> float:
        tracker = make(*lock)
        start = 0
        while not tracker.launched:  # not timed; the recorded target leaves its place, or rows ends with an error
            tracker.update(*rows[start])
            start += 1
        before = tracker.fields

        def the_rest() -> None:
            for row in rows[start:]:
                tracker.update(*row)

        elapsed = micros_per_call(the_rest, calls=1, rounds=1)
        assert tracker.fields > before
        pair_dt = tracker.pair_dt if isinstance(tracker, PathTracker) else tracker.pf.pair_dt
        assert pair_dt is not None
        assert pair_dt < rows[-1][1] - rows[-2][1]  # a skipped frame, not the last one solved
        return elapsed / (tracker.fields - before) / MICROS_PER_MS

    return min(one_round() for _ in range(FIGURE_ROUNDS))


@pytest.mark.usefixtures("one_opencv_thread")
def test_one_update_of_the_figure_path_tracker():
    assert _figure_update_ms(PathTracker) <= budget_limit("solver.figure_paths_update")


@pytest.mark.usefixtures("one_opencv_thread")
def test_one_update_of_the_figure_filter_tracker():
    assert _figure_update_ms(FigureTracker) <= budget_limit("solver.figure_filter_update")


@pytest.mark.usefixtures("one_opencv_thread")
def test_one_countdown_frame_of_the_figure_lock():
    folder = LIE_DETECTOR / "figure_countdown_maple_2012"
    x0, y0, x1, y1 = PLAY_RECT
    plays = []
    for row in json.loads((folder / "frames.json").read_text(encoding="utf-8"))["frames"]:
        window = cv2.imread(str(folder / row["file"]))
        assert window is not None
        plays.append((window[y0:y1, x0:x1], row["t"]))
    locks = []

    def countdown() -> None:
        finder = LockFinder()
        locks.append([lock for play, t in plays if (lock := finder.update(play, t)) is not None])

    elapsed = micros_per_call(countdown, calls=1, rounds=FIGURE_ROUNDS) / len(plays)
    assert all(locks)  # the shape was locked in every round measured
    assert elapsed / MICROS_PER_MS <= budget_limit("solver.figure_lock_frame")
