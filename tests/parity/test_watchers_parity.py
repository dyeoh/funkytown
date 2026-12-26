"""Parity: what the agent's watchers see with, against the legacy notifier's looks at the same pictures.

The legacy side is frozen in ``legacy_lie_variants_reference``, ``legacy_meso_cap_reference``,
``legacy_room_of_truth_reference`` and ``legacy_notifier_looks_reference``. The entry notice and the
text panel are held by their own tests (``test_entry_notice_parity.py``, ``test_lie_detector_parity.py``).

Gate (docs/plans/agent.md, part 2): identical decisions, scores and places, to the bit,

* on every picture under ``tests/fixtures`` that is of a screen, and on made ones (``watcher_cases``);
* on client sizes off the reference, where legacy scales its templates;
* of the detectors that confirm over several looks, on seeded random runs around every bar;
* on some pictures of every recorded round, where the research repository is beside this one.
"""

from __future__ import annotations

import ast
import hashlib
import random
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.lie_detector import minigames
from maple_solver.lie_detector.minigames import Minigame, MinigameDetector, TitleMatch
from maple_solver.lie_detector.room_of_truth import RoomOfTruthDetector
from maple_vision.notices.meso_cap import BannerMatch, MesoCapDetector

from . import legacy_lie_variants_reference as old_titles
from . import legacy_meso_cap_reference as old_banner
from . import legacy_room_of_truth_reference as old_jail
from . import watcher_cases as cases

ROOT = cases.ROOT
MADE = cases.made_frames()
MINIMAPS = cases.minimap_pictures()
RUNS, LOOKS = 300, 60
# At this size the resized symbol scores 0.89 at best, under the bar of 0.90, for legacy as for the port. At the
# others only a sharp resize reaches it (docs/port-backlog.md).
NO_RUNE_AT = (0.9, 1.1)
SOME_RECORDED = 100  # fewer would mean that the folder is there and was not read


def test_the_frozen_copies_say_what_legacy_says_today():
    """A fix in the legacy code that is not carried over fails here."""
    whole = {
        "legacy_lie_variants_reference.py": "src/detection/lie_detector_variants.py",
        "legacy_meso_cap_reference.py": "src/detection/meso_cap.py",
        "legacy_room_of_truth_reference.py": "src/detection/room_of_truth.py",
    }
    for frozen, legacy in whole.items():
        text = (Path(__file__).parent / frozen).read_text(encoding="utf-8")
        copy = text.split("# --- verbatim from here ---\n", 1)[1]
        assert ast.dump(ast.parse(copy)) == ast.dump(ast.parse((ROOT / legacy).read_text(encoding="utf-8"))), legacy


def source_of(path: Path, name: str) -> str:
    """The text of a function or of a module's constant, its white space made even."""
    text = path.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(text)):
        names = [getattr(node, "name", None)]
        if isinstance(node, ast.Assign):
            names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if name in names:
            return " ".join((ast.get_source_segment(text, node) or "").split())
    raise AssertionError(f"{path} has no {name}")


# What was taken out of functions that also act, frozen as the whole function's sha256: any change
# there wants a look at the lines in ``legacy_notifier_looks_reference`` and in the packages.
LOOKED_AT = {
    ("src/modules/notifier.py", "_handle_rune"): "e3396e09c02fa1f7",
    ("src/modules/notifier.py", "_handle_revive"): "f805af8b4de672ad",
    ("src/modules/notifier.py", "_handle_max_meso"): "8d42fea78ae4c137",
    ("src/modules/notifier.py", "_handle_starburst"): "a56b89220ca860bc",
    ("src/modules/notifier.py", "_menu_not_notice"): "7c2193329da444bf",
    ("src/modules/notifier.py", "_handle_lie_variant"): "f427df10311e2c21",
    ("src/modules/notifier.py", "_handle_lie_detector"): "9444faea0eff50f9",
    ("src/modules/notifier.py", "_handle_room_of_truth"): "24b275094feaf25d",
    ("src/game/login_popups.py", "close_menu"): "f417086468423313",
    ("src/login/login_screen.py", "_detect"): "c7f0c1eb8b1734eb",
    ("src/login/login_screen.py", "detect_disconnected_dialog"): "2a1c5b4686e6b28f",
    ("src/common/ui_interfaces.py", "detect_template"): "f89c1ba470edbd7f",
    ("src/modules/burst_recorder.py", "window_rect"): "1690e93255c55ecc",
}


@pytest.mark.parametrize("where", list(LOOKED_AT), ids=lambda where: where[1])
def test_the_functions_the_looks_come_from_have_not_changed(where: tuple[str, str]):
    source = source_of(ROOT / where[0], where[1])
    assert hashlib.sha256(source.encode()).hexdigest()[:16] == LOOKED_AT[where], "compare it, then note the new hash"


def test_the_constants_and_helpers_copied_out_are_legacys():
    frozen = Path(__file__).parent / "legacy_notifier_looks_reference.py"
    for file, name in (
        ("src/modules/notifier.py", "RUNE_RANGES"),
        ("src/common/utils.py", "filter_color"),
        ("src/modules/burst_recorder.py", "GEOMETRY"),
    ):
        assert source_of(frozen, name) == source_of(ROOT / file, name)


def test_the_lines_taken_out_of_the_notifier_are_still_there():
    def text(name: str) -> str:
        return " ".join((ROOT / name).read_text(encoding="utf-8").split())

    notifier, popups, login = (
        text(f"src/{name}.py") for name in ("modules/notifier", "game/login_popups", "login/login_screen")
    )
    assert "((141, 148, 245), (146, 158, 255))" in notifier
    assert "matches = utils.multi_match(filtered, RUNE_TEMPLATE, threshold=thresholds.RUNE)" in notifier
    assert "center_region = (height // 4, 3 * height // 4, width // 4, 3 * width // 4)" in notifier
    assert "REVIVE_TEMPLATE, center_region, threshold=thresholds.REVIVE, gray=gray)" in notifier
    assert "matches = utils.multi_match(frame, MENU_HEADER, threshold=_TH_POPUP, gray=gray)" in popups
    assert "_TH_POPUP = 0.85" in popups
    assert "_TH_BUTTON = 0.80 _TH_POPUP = 0.80" in login
    recorder = text("src/modules/burst_recorder.py")
    assert "'figure': ((8, 9), (768, 599))," in recorder
    assert "'violetta': ((182, 5), (441, 318))," in recorder
    templates = text("src/common/templates.py")
    assert "REVIVE: float = 0.75" in templates
    assert "RUNE: float = 0.90" in templates


def test_the_login_pictures_are_the_ones_legacy_reads():
    for name in ("disconnected_dialog.png", "login_button.png"):
        assert (ROOT / "assets/ui/login" / name).read_bytes() == (ROOT / "src/login/assets" / name).read_bytes()


# --- pictures ----------------------------------------------------------------------------------


@pytest.mark.parametrize("path", cases.fixture_files(), ids=lambda path: path.relative_to(cases.FIXTURES).as_posix())
def test_the_same_on_every_recorded_picture(path: Path):
    assert cases.frame_differences(cases.fixture_frame(path)) == []


@pytest.mark.parametrize("name", sorted(MADE))
def test_the_same_on_made_frames(name: str):
    assert cases.frame_differences(MADE[name]) == []


@pytest.mark.parametrize("scale", cases.SCALES, ids=str)
def test_the_same_on_clients_of_other_sizes(scale: tuple[float, float]):
    h2 = cases.fixture_frame(cases.FIXTURES / "meso_cap" / "h2.jpg")
    dialogs = {"revive": cases.REVIVE, "menu": cases.GAME_MENU, "disconnected": cases.DISCONNECTED, "login": cases.LOGIN}
    for name in (*dialogs, "scene"):
        frame = cases.resized(MADE[name], scale)
        assert cases.dialog_differences(frame, scale) == [], name
        if name in dialogs:  # and they are found: two that find nothing agree as well
            assert cases.DIALOGS[dialogs[name]].find(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), scale) is not None, name
    assert cases.banner_differences(cases.resized(h2, scale), scale) == []
    found = 0
    of_a_minimap = sorted(name for name in MINIMAPS if ".png" in name)
    variants = sorted({name.partition("+")[2] for name in of_a_minimap})
    for number, variant in enumerate(variants):  # every variant, each on three other minimaps
        pictures = [name for name in of_a_minimap if name.partition("+")[2] == variant]
        for name in (pictures[(number + step) % len(pictures)] for step in (0, 3, 5, 8, 11)):
            for how in (cv2.INTER_LINEAR, cv2.INTER_NEAREST):
                picture = cases.resized(MINIMAPS[name], scale, how)
                assert cases.rune_differences(picture, scale) == [], name
                found += cases.RUNES.find(picture, scale) is not None
    assert (found > 0) is (scale != NO_RUNE_AT), f"{found} runes found"


def test_the_same_runes_on_every_minimap():
    for name, picture in MINIMAPS.items():
        assert cases.rune_differences(picture) == [], name


def test_the_pictures_hold_what_is_looked_for():
    """The comparisons above see each thing found and not found."""
    found = [cases.RUNES.find(picture) is not None for picture in MINIMAPS.values()]
    assert found.count(True) > 20
    assert found.count(False) > 20
    for name, dialog in (
        ("revive", cases.REVIVE),
        ("menu", cases.GAME_MENU),
        ("disconnected", cases.DISCONNECTED),
        ("login", cases.LOGIN),
    ):
        hits = {
            other: cases.DIALOGS[dialog].find(cv2.cvtColor(MADE[other], cv2.COLOR_BGR2GRAY)) is not None
            for other in (name, "scene")
        }
        assert hits == {name: True, "scene": False}
    assert cases.DIALOGS[cases.REVIVE].find(cv2.cvtColor(MADE["revive_outside_the_middle"], cv2.COLOR_BGR2GRAY)) is None
    assert cases.TITLES.find(MADE["title_figure_0"]).family is Minigame.FIGURE
    assert cases.TITLES.find(MADE["title_violetta_0"]).family is Minigame.VIOLETTA


# --- detectors that confirm --------------------------------------------------------------------


class Scripted:
    """A title finder that gives what it is told."""

    def __init__(self) -> None:
        self.match = minigames.NOTHING

    def find(self, _frame: object) -> TitleMatch:
        return self.match


def test_the_same_minigames_confirmed_on_random_runs(monkeypatch: pytest.MonkeyPatch):
    levels = (0.0, 0.61, 0.62, 0.70, 0.9499, 0.95, 1.0)
    said = 0
    for seed in range(RUNS):
        rng = random.Random(seed)
        finder, old = Scripted(), old_titles.VariantDetector()
        new = MinigameDetector(finder)  # type: ignore[arg-type]
        for _ in range(LOOKS):
            match = TitleMatch(rng.choice(levels), rng.choice(list(Minigame)), (1, 2))
            finder.match = match
            monkeypatch.setattr(old_titles, "find_variant", lambda _frame, match=match: (match[0], match[1].value, match[2]))
            answers = (new.update(np.zeros(0)), old.update(None))
            assert answers[0] == answers[1]
            assert new.showing == old._fired
            said += answers[0] is not None
    assert said > RUNS


def test_the_same_jail_confirmed_on_random_runs(monkeypatch: pytest.MonkeyPatch):
    jail = cases.fixture_frame(cases.LIE_DETECTOR / "room_of_truth.jpg")
    out = np.full((8, 8, 3), 200, np.uint8)
    monkeypatch.setattr(old_jail, "in_room_of_truth", lambda frame: frame is jail)
    monkeypatch.setattr("maple_solver.lie_detector.room_of_truth.label_score", lambda frame, _label: float(frame is jail))
    monkeypatch.setattr("maple_solver.lie_detector.room_of_truth.dark_share", lambda _frame: 1.0)
    said = 0
    for seed in range(RUNS):
        rng = random.Random(seed)
        gone = rng.choice((1, 2, 5))
        new, old = RoomOfTruthDetector(cases.LABEL, gone=gone), old_jail.RoomOfTruthDetector(gone=gone)
        for _ in range(LOOKS):
            frame = jail if rng.random() < 0.7 else out
            answers = (new.update(frame), old.update(frame))
            assert answers[0] == answers[1]
            said += answers[0]
    assert said > RUNS


def test_the_same_message_confirmed_on_random_runs():
    levels = (0.71, 0.7999, 0.80, 0.95)
    said = 0
    for seed in range(RUNS):
        rng = random.Random(seed)
        new, old, now = MesoCapDetector(), old_banner.MesoCapDetector(), 0.0
        for _ in range(LOOKS):
            now += rng.choice((0.05, 0.4, 2.0, 5.0, 10.0))
            match = BannerMatch(rng.choice(levels), rng.choice((None, (1157, 604), (1157, 590))))
            answers = (new.update(match, now), old.update(match.score, match.at, now=now))
            assert answers[0] == answers[1]
            assert new.hit_count == old.hit_count
            said += answers[0]
    assert said > RUNS


# --- the recorded rounds -----------------------------------------------------------------------


@pytest.mark.skipif(cases.recordings() is None, reason="the research repository is not beside this one")
def test_the_same_on_pictures_of_every_recorded_round():
    looked, differences = 0, []
    for path in cases.recorded_files():
        looked += 1
        differences += [f"{path.parent.name}/{path.name}: {what}" for what in cases.frame_differences(cases.read(path))]
    print(f"{looked} recorded pictures compared, {len(differences)} differences")
    assert differences == []
    assert looked >= SOME_RECORDED
