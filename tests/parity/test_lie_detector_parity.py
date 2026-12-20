"""Parity: the legacy bot's text Lie Detector through ``maple_solver.lie_detector`` against the legacy code.

The legacy side is ``legacy_lie_detector_reference``, a frozen verbatim copy of
``src/detection/lie_detector.py`` and ``src/game/lie_detector.py`` as the fleet runs them
(main @ 2f4d9b96). The new side is ``maple_solver.lie_detector`` through today's
``src/detection/lie_detector.py`` and ``src/game/lie_detector.py``, the adapters over it.

Gate (docs/port-backlog.md, the Lie Detector rows: "the same detect / false-alarm verdicts";
"the notice found at the same point; the saved frames with and without the notice: the same
verdicts"):

* the panel, on the recorded panels at five places on four backgrounds, the taller panel cut
  off at the top, whole game frames and pictures that are not a panel: the same score (to the
  bit, and of the same type) and top-left; the one-spot score, the strip score, the strip box
  and the click point at the found spot and around it; the confirming detector over sequences;
* the pass notice, on the three recorded notices at three places on two backgrounds, with
  something cursor-sized at 12 places on and around the OK button, over another dialog's OK
  button, with its text blanked, half off the frame, the Room of Truth: the same OK point in the
  whole frame and in five regions, the same text line and OK sprite, the same check before a
  click; and with no OK sprite or no text picture at all;
* the answer to type and its keys: every character, every reading with ten values of the
  setting ``lie_detector.name_list`` and with none;
* the decisions of a solve: eighteen scenarios played by a simulated game that reacts to the
  clicks and typing (``lie_detector_cases.SimGame``): pass, a wrong answer, four wrong (the Room
  of Truth), a false alarm, dips, a panel that moves mid-reading, a panel gone before typing,
  readings too short, a stalled capture, no model, the name list off and unset, the taller panel
  on a game frame, the real reader on recorded strips, and a human answering (pass, miss, moved
  panel). Both sides run on the same simulated clock: the same outcome, printed lines, recorded
  sessions (every event with its time, the strips, the screenshots), input events with their
  times, and what the game saw typed;
* the time slices, the low-check count and the cursor's corner, on grids of their inputs.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from maple_solver.lie_detector.attempts import slice_deadline
from maple_solver.lie_detector.pass_notice import PassNotice
from maple_solver.lie_detector.strips import next_low_checks

from . import legacy_lie_detector_reference as legacy
from . import lie_detector_cases as cases

det = importlib.import_module("src.detection.lie_detector")
ld = importlib.import_module("src.game.lie_detector")
cs = importlib.import_module("src.detection.captcha_solver")
templates = importlib.import_module("src.common.templates")
config = importlib.import_module("src.common.config")
vkeys = importlib.import_module("src.common.vkeys")
local_settings = importlib.import_module("src.common.local_settings").local_settings

DETECTION = cases.detection_frames()
GROUPS = sorted({name.split("@")[0].split("/")[0] for name in DETECTION})


def _group(group):
    return {name: frame for name, frame in DETECTION.items() if name.split("@")[0].split("/")[0] == group}


# --- the panel ---------------------------------------------------------------------------------


@pytest.mark.parametrize("group", GROUPS)
def test_the_same_panel_scores_and_places_on_each_recorded_picture(group):
    found = []
    for name, frame in _group(group).items():
        found += cases.panel_differences(name, frame, legacy, det)
    assert found == []


# Found while porting (docs/port-backlog.md): on this busy game frame (Night Road 2, skill effects, the
# map's rails) the three half-resolution peaks the search keeps all lie elsewhere (0.356 at (944, 519)),
# so these recorded panels put on it are not found, by legacy as by the port.
HIDDEN_ON_EFFECTS = {
    "panel_58s.jpg@(380, 290)/effects",
    "panel_58s.jpg@(1060, 20)/effects",
    "panel_58s.jpg@(60, 480)/effects",
    "panel_tall_cursor_2.png@(380, 290)/effects",
    "panel_tall_cursor_2.png@(1060, 20)/effects",
    "panel_tall_cursor_2.png@(60, 480)/effects",
    "panel_tall_cursor_2.png@(352, 395)/effects",
    "panel_tall_cursor_2.png@(700, 27)/effects",
    "panel_tall_cursor_3.png@(352, 395)/effects",
    "panel_tall_cursor_3.png@(700, 27)/effects",
}


def test_the_comparison_covers_panels_found_and_frames_without_one():
    panels = cases.panel_frames()
    missed = {name for name, frame in panels.items() if legacy.find_panel(frame)[0] < legacy.DETECT_THRESHOLD}
    assert missed == HIDDEN_ON_EFFECTS  # every other recorded panel, at every place, on every background
    assert {name for name in panels if det.find_panel(panels[name])[0] < det.DETECT_THRESHOLD} == missed
    empty = cases.not_panel_frames()
    assert all(legacy.find_panel(frame)[0] < legacy.DETECT_THRESHOLD for frame in empty.values())
    assert len(panels) + len(empty) == len(DETECTION) >= 200


def test_the_confirming_detector_says_the_same_over_sequences():
    panel = DETECTION["panel_58s.jpg@(380, 290)/scene"]
    tall = DETECTION["panel_tall_cursor_2.png@(352, 395)/game"]
    empty = DETECTION["starburst_round.jpg"]
    wall = DETECTION["damage_wall.jpg/scene"]
    sequence = [panel, panel, panel, empty, panel, panel, tall, tall, wall, empty, empty, tall, panel]
    assert cases.detector_differences("sequence", sequence, legacy, det) == []


def test_the_adapter_returns_legacys_types():
    frame = DETECTION["panel_tan.jpg@(60, 480)/dark"]
    assert type(det.find_panel(frame)) is tuple
    assert det.find_panel(cases.flat(0)) == legacy.find_panel(cases.flat(0)) == (0.0, None)
    assert type(det.strip_score(frame, (0, 0))) is float                      # off the frame: a plain 0.0
    inside = (60, 480)                                                      # where this frame's panel is
    assert type(det.strip_score(frame, inside)) is type(legacy.strip_score(frame, inside)) is np.float64
    assert type(det.find_panel(frame)[0]) is type(legacy.find_panel(frame)[0])


# --- the pass notice ----------------------------------------------------------------------------

NOTICE_FRAMES = cases.notice_frames(ok_sprite=templates.LIE_DETECTOR_OK_SPRITES[0])


@pytest.mark.parametrize("name", sorted(NOTICE_FRAMES))
def test_the_same_pass_notice_findings_on_each_recorded_notice(name):
    assert cases.notice_differences(name, NOTICE_FRAMES[name], legacy, ld) == []


def test_the_same_ok_point_whatever_covers_the_ok_button():
    found = []
    for name, frame in cases.covered_notice_frames().items():
        found += cases.notice_differences(name, frame, legacy, ld, regions=(None,))
    assert found == []


def test_the_notice_comparison_means_something():
    seen = [legacy._find_pass_notice(frame) for frame in NOTICE_FRAMES.values()]
    assert sum(point is not None for point in seen) >= 18
    assert legacy._find_pass_notice(NOTICE_FRAMES["text_blanked"]) is None
    assert legacy._find_pass_notice(NOTICE_FRAMES["room_of_truth"]) is None
    assert ld.PASS_NOTICE.ok_sprites and len(ld._OK_SPRITES) == len(legacy._OK_SPRITES) == 2


@pytest.mark.parametrize("missing", ["ok_sprites", "text", "both"])
def test_the_same_findings_without_the_notices_pictures(monkeypatch, missing):
    """A sprite or the text line that did not load: legacy's module values, the port's constructor."""
    sprites = [] if missing in ("ok_sprites", "both") else list(templates.LIE_DETECTOR_OK_SPRITES)
    text = None if missing in ("text", "both") else templates.LIE_DETECTOR_PASSED_TEXT
    old_sprites = [(np.ascontiguousarray(s[..., :3]), legacy.cv2.merge([s[..., 3]] * 3)) for s in sprites]
    monkeypatch.setattr(legacy, "_OK_SPRITES", old_sprites)
    monkeypatch.setattr(legacy, "_OK_SIZE", max(((b.shape[1], b.shape[0]) for b, _m in old_sprites), default=(83, 26)))
    monkeypatch.setattr(legacy, "LIE_DETECTOR_PASSED_TEXT", text)
    monkeypatch.setattr(ld, "PASS_NOTICE", PassNotice(text, sprites))
    found = []
    for name in ("passed_notice_real.png+(0, 0)/scene", "passed_notice_cursor_on_ok.png+(0, 0)/game", "scene"):
        found += cases.notice_differences(name, NOTICE_FRAMES[name], legacy, ld)
    assert found == []


# --- the answer to type -------------------------------------------------------------------------


def test_every_character_has_the_same_key():
    assert cases.key_differences(legacy, ld) == []


def test_the_same_answer_is_typed_for_each_reading_and_setting():
    assert cases.answer_differences(legacy, ld, cs.Reading, local_settings) == []


def test_the_same_time_slices_and_low_check_counts(monkeypatch):
    for now in (0.0, 100.0, 139.9, 140.0, 150.5):
        monkeypatch.setattr(legacy, "time", SimpleNamespace(perf_counter=lambda now=now: now))
        for deadline in (90.0, 100.0, 140.0, 155.0):
            for attempt in range(0, 7):
                assert slice_deadline(deadline, attempt, now) == legacy._slice_deadline(deadline, attempt)
    for low in range(0, 5):
        for score in (0.0, 0.5, 0.7499999, 0.75, 0.9, 1.0, float("nan")):
            assert next_low_checks(low, score) == legacy._next_low_checks(low, score)
            assert ld._next_low_checks(low, score) == legacy._next_low_checks(low, score)


class _Moves:
    """Stands in for the input driver for the cursor park: records moves, optionally fails."""

    name = "moves"

    def __init__(self, fail=False):
        self.moves, self.fail = [], fail

    def move_to(self, x, y):
        if self.fail:
            raise OSError("driver gone")
        self.moves.append((x, y))


WINDOWS = [
    {"left": 100, "top": 50, "width": 1366, "height": 768},
    {"left": 0, "top": 0, "width": 1366, "height": 768},
    {"left": 1921, "top": -3, "width": 1024, "height": 600},
    {"left": 37, "top": 11, "width": 801, "height": 451},  # odd sizes: the corners' fractions round
    {"left": 100, "top": 50},  # no size: the corners cannot be placed (raises inside the guard)
    {"top": 50, "width": 1366, "height": 768},  # no left: raises before the guard
    {},
]
PLACES = [(18, 513), (1060, 20), (372, 440), (580, 205), (0, 0), (563, 274), (-40, 900), None]


@pytest.mark.parametrize("window", WINDOWS, ids=[f"window{n}" for n in range(len(WINDOWS))])
@pytest.mark.parametrize("fail", [False, True])
def test_the_cursor_is_parked_in_the_same_corner(monkeypatch, capsys, window, fail):
    monkeypatch.setattr(config, "cursor_owner", None, raising=False)
    monkeypatch.setattr(config, "capture", SimpleNamespace(window=window, frame=None), raising=False)
    sleeps = {"legacy": [], "new": []}
    for side, module in (("legacy", legacy), ("new", ld)):
        monkeypatch.setattr(module, "time", SimpleNamespace(sleep=sleeps[side].append))
    outcomes = {}
    for side, module in (("legacy", legacy), ("new", ld)):
        backend = _Moves(fail=fail)
        monkeypatch.setattr(vkeys, "_input", SimpleNamespace(paced=backend))
        results = []
        for place in PLACES:
            try:
                module._park_cursor(place)
                results.append(("ok", capsys.readouterr().out))
            except Exception as error:  # noqa: BLE001 (the type is what is compared)
                results.append((type(error).__name__, str(error), capsys.readouterr().out))
        outcomes[side] = (results, backend.moves)
    assert outcomes["new"] == outcomes["legacy"]
    assert sleeps["new"] == sleeps["legacy"]


# --- the decisions of a solve -------------------------------------------------------------------


@pytest.fixture(scope="module")
def real_reader():
    reader = ld.lie_detector_solver._reader  # the bot's reader, loaded at the controller's import
    assert reader.available
    return reader


@pytest.mark.parametrize("scenario", cases.SCENARIOS, ids=[scenario.name for scenario in cases.SCENARIOS])
def test_the_same_solve_in_the_simulated_game(tmp_path, scenario, real_reader):
    first = cases.first_panel(scenario, legacy.find_panel)
    old = cases.run_side(legacy, scenario, first, tmp_path / "legacy", real_reader=real_reader)
    new = cases.run_side(ld, scenario, first, tmp_path / "new", real_reader=real_reader)
    assert cases.flow_differences(scenario.name, old, new) == []
    assert cases.scenario_misses(scenario, old) == []  # the scenario still tests what it names


# --- the reference ------------------------------------------------------------------------------


def test_the_reference_is_the_legacy_copy_and_legacy_keeps_only_the_adapters():
    """Guard against an edit: the verbatim parts still hold legacy's own lines."""
    text = Path(legacy.__file__).read_text(encoding="utf-8")
    assert text.count("# reference: ") == 4  # three changes for the port, one legacy fix since (#77)
    assert "def _best_near(frame, panel_loc, radius):" in text
    assert "    def _attempts(self, panel_loc, recorder):" in text
    assert "PASSED_TEXT_OFFSET = (-121, -91)" in text
    assert "def _best_near" not in Path(det.__file__).read_text(encoding="utf-8")
    controller = Path(ld.__file__).read_text(encoding="utf-8")
    assert "def _find_passed_text" not in controller and "MAX_RELOCATIONS:" not in controller
    assert "low_checks >= PANEL_GONE_CHECKS" not in controller and "cv2.matchTemplate" not in controller
