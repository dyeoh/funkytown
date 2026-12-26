"""The minigame windows by their titles, and the Room of Truth, on recorded pictures."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.lie_detector.minigames import (
    NOTHING,
    THRESHOLD,
    Minigame,
    MinigameDetector,
    TitleFinder,
    TitleMatch,
    window_box,
)
from maple_solver.lie_detector.panel import PanelDetector, PanelMatch
from maple_solver.lie_detector.room_of_truth import (
    LABEL_AT,
    LABEL_THRESHOLD,
    RoomOfTruthDetector,
    dark_share,
    label_score,
)
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
REGISTRY = AssetRegistry.from_dir(ROOT / "assets")


def picture(name: str) -> np.ndarray:
    image = cv2.imread(str(FIXTURES / name), cv2.IMREAD_COLOR)
    assert image is not None
    return image


def scene(level: int = 60) -> np.ndarray:
    return np.random.default_rng(0).integers(0, 2 * level, (768, 1366, 3), dtype=np.uint8)


def titles() -> dict[Minigame, np.ndarray]:
    return {family: REGISTRY.load(f"detection.lie_detector.title_{family.value}") for family in Minigame}


def with_title(family: Minigame, at: tuple[int, int]) -> np.ndarray:
    frame, sprite = scene(), titles()[family]
    height, width = sprite.shape[:2]
    alpha = sprite[..., 3:4] / 255
    area = frame[at[1] : at[1] + height, at[0] : at[0] + width]
    area[:] = (sprite[..., :3] * alpha + area * (1 - alpha)).astype(np.uint8)
    return frame


@pytest.mark.parametrize("family", Minigame)
def test_a_title_is_found_where_it_is_and_whose_it_is(family: Minigame):
    score, found, at = TitleFinder(titles()).find(with_title(family, (500, 300)))
    assert (found, at) == (family, (500, 300))
    assert score >= THRESHOLD


@pytest.mark.parametrize(
    ("name", "family"),
    [("figure_standby_window.png", Minigame.FIGURE), ("violetta_msea_answer_0.png", Minigame.VIOLETTA)],
)
def test_recorded_windows_are_known_by_their_title(name: str, family: Minigame):
    match = TitleFinder(titles()).find(picture(name))
    assert match.score >= THRESHOLD
    assert match.family is family


def test_frames_without_a_window_and_pictures_smaller_than_a_title_have_none():
    finder = TitleFinder(titles())
    for name in ("starburst_round.jpg", "starburst_neg_effects1.jpg", "starburst_neg_game_menu.jpg", "panel_58s.jpg"):
        assert finder.find(picture(name)).score < THRESHOLD, name
    assert finder.find(np.zeros((6, 6, 3), np.uint8)) == NOTHING
    assert TitleFinder({}).find(scene()) == NOTHING


def test_the_window_lies_round_its_title_and_ends_with_the_frame():
    frame = np.zeros((768, 1366, 3), np.uint8)
    assert window_box(Minigame.FIGURE, (308, 109), frame) == (300, 100, 768, 599)
    assert window_box(Minigame.VIOLETTA, (100, 3), frame) == (0, 0, 441, 318)
    assert window_box(Minigame.FIGURE, (1008, 309), frame) == (1000, 300, 366, 468)


class Told(TitleFinder):
    """Finds what the test says."""

    def __init__(self) -> None:
        super().__init__({})
        self.match = NOTHING

    def find(self, frame: np.ndarray) -> TitleMatch:
        return self.match


def test_a_window_is_said_once_after_two_checks_or_one_sure_one_and_shows_until_it_is_gone():
    finder = Told()
    detector, said = MinigameDetector(finder), []
    for score in (0.8, 0.8, 0.8, 0.3, 0.96, 0.7, 0.0):
        finder.match = TitleMatch(score, Minigame.FIGURE, (1, 1))
        said.append((detector.update(scene()), detector.showing))
    none, figure = None, Minigame.FIGURE
    assert said == [
        (none, False),
        (figure, True),
        (none, True),
        (none, False),
        (figure, True),
        (none, True),
        (none, False),
    ]


def test_the_panel_shows_from_its_confirmation_until_a_check_finds_none():
    class Finder:
        score = 0.9

        def find(self, _frame: object) -> PanelMatch:
            return PanelMatch(self.score, (1, 1))

    finder = Finder()
    detector, shows = PanelDetector(finder), []  # type: ignore[arg-type]
    for finder.score in (0.9, 0.9, 0.9, 0.5, 0.9):
        detector.update(scene())
        shows.append(detector.showing)
    assert shows == [False, True, True, False, False]


# --- the Room of Truth -------------------------------------------------------------------------


def label() -> np.ndarray:
    return REGISTRY.load("detection.lie_detector.room_of_truth_label", decode=Decode.COLOUR)


def jail() -> np.ndarray:
    frame, crop = np.full((768, 1366, 3), 8, np.uint8), picture("room_of_truth.jpg")
    frame[80 : 80 + crop.shape[0], 380 : 380 + crop.shape[1]] = crop
    return frame


def test_the_jail_is_said_once_a_stay_and_again_only_after_leaving():
    detector, out = RoomOfTruthDetector(label(), confirm=3, gone=2), scene()
    looks = [(detector.update(frame), detector.showing) for frame in (jail(), jail(), jail(), jail(), out, jail())]
    assert [said for said, _ in looks] == [False, False, True, False, False, False]
    assert [showing for _, showing in looks] == [False, False, True, True, False, True]
    assert detector.last_score >= LABEL_THRESHOLD
    assert detector.last_at == LABEL_AT
    again = [detector.update(frame) for frame in (out, out, jail(), jail(), jail())]
    assert again == [False, False, False, False, True]


def test_the_board_on_a_bright_map_is_not_the_jail():
    frame, dark = scene(100), jail()
    frame[100:220, 560:840] = dark[100:220, 560:840]
    assert label_score(frame, label()) >= LABEL_THRESHOLD
    assert dark_share(frame) < 0.5
    detector = RoomOfTruthDetector(label(), confirm=1)
    assert not detector.update(frame)
    assert label_score(np.zeros((20, 20, 3), np.uint8), label()) == 0.0
