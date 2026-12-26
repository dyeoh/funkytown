"""The pictures and the comparisons of the watchers' parity tests.

What the agent's watchers see with is compared with the frozen legacy code on the same pictures:

* ``title_differences``: the minigame windows' titles (``maple_solver.lie_detector.minigames``);
* ``jail_differences``: the Room of Truth (``maple_solver.lie_detector.room_of_truth``);
* ``banner_differences``: the max meso message (``maple_vision.notices.meso_cap``);
* ``dialog_differences``: the revive dialog, the game MENU, the disconnect dialog and the login
  screen (``maple_vision.notices.dialogs``);
* ``rune_differences``: the rune's symbol (``maple_vision.minimap.rune``).

Each gives a list of differences, empty when decisions, scores and places agree to the bit.

The real data are the pictures under ``tests/fixtures`` and, where the folder is there, some of each
recording in the research repository, read one picture at a time. There is no recorded picture of a
rune on the minimap, of the revive dialog, of the disconnect dialog or of the login screen: those are
made, by putting legacy's own template on recorded frames, also dimmed and at other client sizes.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from maple_solver.lie_detector.minigames import Minigame, TitleFinder, window_box
from maple_solver.lie_detector.room_of_truth import dark_share, label_score
from maple_vision.assets.registry import AssetRegistry, Decode
from maple_vision.minimap.rune import SYMBOL, RuneFinder
from maple_vision.notices.dialogs import DISCONNECTED, GAME_MENU, LOGIN, REVIVE, DialogFinder, middle
from maple_vision.notices.meso_cap import MESSAGE, BannerFinder

from . import legacy_lie_variants_reference as old_titles
from . import legacy_matching_reference as old_matching
from . import legacy_meso_cap_reference as old_banner
from . import legacy_notifier_looks_reference as old_looks
from . import legacy_room_of_truth_reference as old_jail

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
LIE_DETECTOR = FIXTURES / "lie_detector"
REGISTRY = AssetRegistry.from_dir(ROOT / "assets")
CLIENT = (1366, 768)
MESO_CROP_AT = (1066, 380)  # where the meso fixtures were cut (tests/test_meso_cap.py)
JAIL_CROP_AT = (380, 80)
SCALES = ((1.0, 1.0), (1.005, 1.0), (0.75, 0.75), (0.9, 1.1), (1.25, 1.25))
SKIPPED_FOLDERS = ("tests/fixtures/rune",)  # crops of the rune's arrows, not of a screen
SYMBOL_PX = 12  # and a pixel: a smaller picture is no minimap
PER_FOLDER = 6  # pictures taken of each recorded folder
BLACK = 8

TITLES = TitleFinder(
    {
        Minigame.VIOLETTA: REGISTRY.load("detection.lie_detector.title_violetta"),
        Minigame.FIGURE: REGISTRY.load("detection.lie_detector.title_figure"),
    }
)
LABEL = REGISTRY.load("detection.lie_detector.room_of_truth_label", decode=Decode.COLOUR)
BANNER = BannerFinder(REGISTRY.load(MESSAGE, decode=Decode.COLOUR))
OLD_RED = old_banner.red_text(cv2.imread(str(ROOT / "assets" / "ui" / "storage" / "max_meso.png"), cv2.IMREAD_COLOR))
RUNES = RuneFinder(REGISTRY.load(SYMBOL, decode=Decode.COLOUR))
DIALOGS = {
    dialog: DialogFinder(dialog, REGISTRY.load(dialog.asset_id, decode=Decode.GRAY))
    for dialog in (REVIVE, GAME_MENU, DISCONNECTED, LOGIN)
}
MADE_DIALOGS = {
    "revive": ("assets/ui/dialog/revive.png", (640, 400)),
    "revive_outside_the_middle": ("assets/ui/dialog/revive.png", (100, 40)),
    "menu": ("assets/ui/menu/character_header.png", (900, 200)),
    "disconnected": ("src/login/assets/disconnected_dialog.png", (490, 330)),
    "login": ("src/login/assets/login_button.png", (540, 460)),
}


# --- pictures ----------------------------------------------------------------------------------


def read(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert image is not None, path
    return image


def scene(seed: int = 0) -> np.ndarray:
    """A busy client: a wall of damage numbers over dark noise."""
    frame = np.random.default_rng(seed).integers(0, 120, (CLIENT[1], CLIENT[0], 3), dtype=np.uint8)
    put(frame, read(LIE_DETECTOR / "damage_wall.jpg"), (0, 0))
    return frame


def put(frame: np.ndarray, picture: np.ndarray, at: tuple[int, int], share: float = 1.0) -> np.ndarray:
    """``picture`` (BGR or BGRA) drawn on ``frame`` at ``at``, as opaque as ``share`` says."""
    x, y = at
    height = min(picture.shape[0], frame.shape[0] - y)
    width = min(picture.shape[1], frame.shape[1] - x)
    area, drawn = frame[y : y + height, x : x + width], picture[:height, :width]
    alpha = drawn[..., 3:4].astype(np.float32) / 255 if drawn.shape[2] == 4 else np.ones((height, width, 1), np.float32)
    area[:] = (drawn[..., :3] * alpha * share + area * (1 - alpha * share)).astype(np.uint8)
    return frame


def resized(picture: np.ndarray, scale: tuple[float, float], how: int = cv2.INTER_LINEAR) -> np.ndarray:
    return cv2.resize(picture, None, fx=scale[0], fy=scale[1], interpolation=how)


def fixture_files() -> list[Path]:
    files = [path for path in FIXTURES.rglob("*") if path.suffix in (".png", ".jpg")]
    return sorted(path for path in files if not path.relative_to(ROOT).as_posix().startswith(SKIPPED_FOLDERS))


def fixture_frame(path: Path) -> np.ndarray:
    """A fixture as a frame: whole, or a crop put back where it was cut."""
    image = read(path)
    if path.parent.name == "meso_cap":
        return put(np.zeros((CLIENT[1], CLIENT[0], 3), np.uint8), image, MESO_CROP_AT)
    if path.name == "room_of_truth.jpg":
        return put(np.full((CLIENT[1], CLIENT[0], 3), BLACK, np.uint8), image, JAIL_CROP_AT)
    return image


def made_frames() -> dict[str, np.ndarray]:
    """What no fixture shows, and the edges."""
    frames = {"scene": scene(), "black": np.zeros((768, 1366, 3), np.uint8), "tiny": np.zeros((6, 6, 3), np.uint8)}
    for family, file in old_titles.TITLE_FILES.items():
        sprite = cv2.imread(str(Path(old_titles.ASSET_DIR) / file), cv2.IMREAD_UNCHANGED)
        for number, at in enumerate(((500, 300), (0, 0), (1270, 750), (683, 77))):
            frames[f"title_{family}_{number}"] = put(scene(number), sprite, at)
        frames[f"title_{family}_faint"] = put(scene(9), sprite, (500, 300), 0.6)
    for name, (file, at) in MADE_DIALOGS.items():
        picture = read(ROOT / file)
        frames[name] = put(scene(1), picture, at)
        frames[f"{name}_faint"] = put(scene(2), picture, at, 0.5)
        frames[f"{name}_twice"] = put(put(scene(3), picture, at), picture, (at[0] + 5, at[1] + 60), 0.9)
    jail = fixture_frame(LIE_DETECTOR / "room_of_truth.jpg")
    bright = scene(4)
    bright[100:220, 560:840] = jail[100:220, 560:840]  # the board on a bright map: not the jail
    frames["board_on_a_bright_map"] = bright
    banner = fixture_frame(FIXTURES / "meso_cap" / "h2.jpg")
    moved = np.zeros_like(banner)
    moved[:, :-40] = banner[:, 40:]
    frames["banner_out_of_line"] = moved
    return frames


def minimap_pictures() -> dict[str, np.ndarray]:
    """Recorded minimaps, alone and with one or two runes put on them; whole small frames as odd ones."""
    symbol = cv2.imread(str(ROOT / "assets/game/detection.minimap.rune.png"), cv2.IMREAD_UNCHANGED)
    crop = cv2.imread(str(ROOT / "assets/detection/minimap/rune.png"), cv2.IMREAD_UNCHANGED)
    pictures = {"empty": np.zeros((0, 0, 3), np.uint8), "gray": np.zeros((60, 80), np.uint8)}
    files = sorted((FIXTURES / "minimap" / "pictures").glob("*.png")) + sorted((FIXTURES / "minimap" / "clipped").glob("*"))
    for number, path in enumerate(files):
        plain = read(path)
        height, width = plain.shape[:2]
        assert width > SYMBOL_PX < height, path
        places = [((number * 37) % (width - 12), (number * 13) % (height - 12)), (0, 0), (width - 6, height // 2)]
        pictures[path.name] = plain
        for name, picture in (("symbol", symbol), ("crop", crop)):
            for index, at in enumerate(places):
                pictures[f"{path.name}+{name}{index}"] = put(plain.copy(), picture, at)
        pictures[f"{path.name}+two"] = put(put(plain.copy(), symbol, places[0]), symbol, places[1])
        pictures[f"{path.name}+faint"] = put(plain.copy(), symbol, places[0], 0.8)
    return pictures


def recordings() -> Path | None:
    """``bubut/datasets/raw_recordings`` beside this repository or its worktrees; None where there is none."""
    for parent in ROOT.parents:
        folder = parent / "bubut" / "datasets" / "raw_recordings"
        if folder.is_dir():
            return folder
    return None


def recorded_files(per_folder: int = PER_FOLDER) -> Iterator[Path]:
    """Up to ``per_folder`` pictures of every recorded folder, evenly spread over it."""
    root = recordings()
    if root is None:
        return
    folders = sorted({path for machine in root.iterdir() if machine.is_dir() for path in machine.iterdir() if path.is_dir()})
    for folder in folders:
        files = sorted(path for path in folder.iterdir() if path.suffix in (".png", ".jpg"))
        step = max(1, len(files) // per_folder)
        yield from files[::step][:per_folder]


# --- comparisons -------------------------------------------------------------------------------


def differ(what: str, new: object, old: object) -> list[str]:
    return [] if new == old else [f"{what}: new {new!r}, legacy {old!r}"]


def title_differences(frame: np.ndarray) -> list[str]:
    new = TITLES.find(frame)
    old = old_titles.find_variant(frame)
    found = differ("title", (new.score, None if new.family is None else new.family.value, new.at), old)
    if new.family is None or new.at is None or found:
        return found
    return differ("window", window_box(new.family, new.at, frame), old_looks.window_rect(frame, old[1], old[2]))


def jail_differences(frame: np.ndarray) -> list[str]:
    return [
        *differ("label", label_score(frame, LABEL), old_jail.label_score(frame)),
        *differ("dark", dark_share(frame), old_jail.dark_share(frame)),
    ]


@contextlib.contextmanager
def legacy_at(scale: tuple[float, float]) -> Iterator[None]:
    """The client's scale for the legacy side, while the block runs."""
    before = old_matching.config.capture
    old_matching.config.capture = SimpleNamespace(window={"scale_x": scale[0], "scale_y": scale[1]})
    try:
        yield
    finally:
        old_matching.config.capture = before


def banner_differences(frame: np.ndarray, scale: tuple[float, float] = (1.0, 1.0)) -> list[str]:
    with legacy_at(scale):
        old = old_banner.match_banner(frame, old_matching.scale_template(OLD_RED), scale[0])
    return differ("banner", tuple(BANNER.find(frame, scale)), old)


def dialog_differences(frame: np.ndarray, scale: tuple[float, float] = (1.0, 1.0)) -> list[str]:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    box = middle(height, width)
    centre = gray[box.top : box.bottom, box.left : box.right]
    with legacy_at(scale):
        old = legacy_dialogs(frame, gray, centre)
    found: list[str] = []
    for dialog, (places, hits) in old.items():
        new = DIALOGS[dialog].find(gray, scale)
        expected = (*places[0], hits[0][2]) if places else None
        found += differ(dialog.asset_id, None if new is None else (new.x, new.y, new.score), expected)
    return found


def legacy_dialogs(frame: np.ndarray, gray: np.ndarray, centre: np.ndarray) -> dict:
    """For each dialog the places legacy finds, and the same with their scores."""
    height, width = gray.shape
    scored = old_matching._multi_match_scored
    old = {
        REVIVE: (
            [(x, y) for x, y in old_looks.revive_matches(frame, gray, height, width)],
            scored(centre, old_looks.REVIVE_TEMPLATE, old_looks.REVIVE_THRESHOLD, gray=centre) if centre.size else [],
        ),
        GAME_MENU: (
            old_looks.menu_matches(frame),
            scored(frame, old_looks.MENU_HEADER, old_looks.MENU_THRESHOLD, gray=gray),
        ),
    }
    for dialog, template in ((DISCONNECTED, old_looks.DISCONNECTED_DIALOG), (LOGIN, old_looks.LOGIN_BUTTON)):
        hits = old_looks.login_matches(frame, template)
        old[dialog] = ([(x, y) for x, y, _score in hits], hits)
    return old


def rune_differences(picture: np.ndarray, scale: tuple[float, float] = (1.0, 1.0)) -> list[str]:
    with legacy_at(scale):
        old = old_looks.rune_matches(picture)
    new = RUNES.find(picture, scale)
    return differ("rune", None if new is None else (new.x, new.y, new.score), old[0] if old else None)


def frame_differences(frame: np.ndarray) -> list[str]:
    """Every look that takes a whole frame at the reference size."""
    return [
        *title_differences(frame),
        *jail_differences(frame),
        *banner_differences(frame),
        *dialog_differences(frame),
    ]
