"""Parity: the new minimap code (``maple_vision.minimap``) against the legacy capture's.

The legacy side is ``legacy_minimap_reference``: a frozen copy of the border finder,
the plausibility rules, ``find_player`` and the map cache at ``legacy-baseline``
(main @ c59e09e6), and a transcription of the calibration part of ``Capture._main``.
The live legacy copies were deleted when the legacy bot adopted
``maple_vision.minimap`` (ADR-0009).

Gate (docs/port-backlog.md, R2 minimap): the same border box on real screens and on
drawn ones; the same player position on real minimap pictures, to the last bit; the
same calibrations, cache reads and cache writes for the same timeline. One difference
is deliberate and has its own test: a marker the minimap's edge cuts is found.

The real screens are the top-left of frames the VMs saved (2026-12-08 to 2026-12-14);
the pictures are what ``/minimap`` served on 2026-12-14.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_vision.frames import Frame
from maple_vision.minimap import finder as new
from maple_vision.minimap.box import Box
from maple_vision.minimap.cache import MapBoxStore
from maple_vision.minimap.calibration import CalibrationContext, GamePhase, MinimapCalibrator
from maple_vision.minimap.player import PlayerMatcher, relative

from . import legacy_minimap_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "minimap"
SPRITE = ROOT / "assets" / "game" / "map.minimap.user.png"
CLIENT = (1366, 768)
BACKGROUND, STROKE = 40, (230, 230, 230)
LABORATORY_BORDER, SUNKEN_RUINS_BORDER = ((7, 68), (250, 146)), ((7, 68), (195, 145))

# What the plausible-only search must find on each real screen (None: no minimap can be measured).
SCREENS = {
    "clear.jpg": LABORATORY_BORDER,
    "cursor_on_border.jpg": LABORATORY_BORDER,  # the cursor cuts the top line: found by its sides
    "laboratory.png": LABORATORY_BORDER,
    "sunken_ruins.png": SUNKEN_RUINS_BORDER,
    "menu_over_minimap.png": None,  # the menu covers the right side
    "dimmed_by_notice.png": None,  # the Lie Detector notice dims the border below the threshold
    "cash_shop.png": None,
}


def _area(name: str) -> np.ndarray:
    area = cv2.imread(str(FIXTURES / name))
    assert area is not None, name
    return area


def _screen(area: np.ndarray) -> np.ndarray:
    """A whole client image with ``area`` as its top-left."""
    image = np.full((CLIENT[1], CLIENT[0], 3), BACKGROUND, np.uint8)
    image[: area.shape[0], : area.shape[1]] = area
    return image


def _corners(box: Box | None) -> tuple[tuple[int, int], tuple[int, int]] | None:
    return box.corners if box is not None else None


# --- the border ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SCREENS))
def test_the_same_border_on_real_screens(name: str):
    area = _area(name)
    old_minimap = legacy._detect_minimap_bounds(area, accept=legacy.plausible_minimap)
    old_any = legacy._detect_minimap_bounds(area)
    assert _corners(new.find_border(area, plausible_only=True)) == old_minimap == SCREENS[name]
    assert _corners(new.find_border(area)) == old_any
    bright = (
        cv2.inRange(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), legacy._MINIMAP_BORDER_BRIGHTNESS_MIN, 255) > 0
    )
    for only in (False, True):
        old_sides = legacy._bounds_by_sides(bright, legacy.plausible_minimap if only else None)
        assert _corners(new.find_by_sides(bright, plausible_only=only)) == old_sides


def _drawn(seed: int) -> np.ndarray:
    """A search area with a few bordered boxes, some cut open, at random places."""
    rng = np.random.default_rng(seed)
    area = rng.integers(0, 150, size=(256, 683, 3), dtype=np.uint8)
    for _ in range(int(rng.integers(1, 5))):
        left, top = int(rng.integers(0, 500)), int(rng.integers(0, 150))
        width, height = int(rng.integers(20, 380)), int(rng.integers(20, 180))
        cv2.rectangle(area, (left, top), (left + width, top + height), STROKE, int(rng.integers(1, 4)))
    cv2.rectangle(area, (7, 68), (int(rng.integers(150, 380)), int(rng.integers(120, 200))), STROKE, 2)
    for _ in range(int(rng.integers(0, 4))):  # things lying on the borders: a cursor, a tooltip
        x, y = int(rng.integers(0, 400)), int(rng.integers(40, 160))
        area[y : y + int(rng.integers(5, 40)), x : x + int(rng.integers(5, 60))] = BACKGROUND
    return area


@pytest.mark.parametrize("seed", range(60))
def test_the_same_border_on_drawn_screens(seed: int):
    area = _drawn(seed)
    assert _corners(new.find_border(area, plausible_only=True)) == legacy._detect_minimap_bounds(
        area, accept=legacy.plausible_minimap
    )
    assert _corners(new.find_border(area)) == legacy._detect_minimap_bounds(area)


@pytest.mark.parametrize("seed", range(200))
def test_the_same_plausibility_and_picture_box(seed: int):
    rng = np.random.default_rng(seed)
    left, top = int(rng.integers(0, 80)), int(rng.integers(0, 120))
    box = Box(left, top, left + int(rng.integers(1, 420)), top + int(rng.integers(1, 260)))
    assert new.plausible(box) is legacy.plausible_minimap(*box.corners)
    assert new.picture_box(box).corners == legacy._inside_border(*box.corners)
    other = Box(*(int(side + rng.integers(-5, 6)) for side in (box.left, box.top, box.right, box.bottom)))
    assert box.same_as(other, legacy.MINIMAP_SAME_PX) is legacy.same_box(box.corners, other.corners)


def test_the_same_search_area_and_thresholds():
    image = np.zeros((CLIENT[1], CLIENT[0], 3), np.uint8)
    old = image[: CLIENT[1] // legacy.MINIMAP_SEARCH_H_DIV, : CLIENT[0] // legacy.MINIMAP_SEARCH_W_DIV]
    assert new.search_area(image).shape == old.shape
    settings = new.DEFAULT_SETTINGS
    assert (settings.picture_min_px, settings.border_px) == (legacy.PT_WIDTH, legacy.MINIMAP_TOP_BORDER)
    assert legacy.MINIMAP_TOP_BORDER == legacy.MINIMAP_BOTTOM_BORDER == legacy.PT_HEIGHT - 7


# --- the player's marker ------------------------------------------------------------------


@pytest.fixture(scope="module")
def sprite() -> np.ndarray:
    loaded = legacy.load_sprite(SPRITE)
    assert loaded is not None, SPRITE
    return loaded


def _pictures() -> list[Path]:
    return sorted((FIXTURES / "pictures").glob("*.png"))


def test_the_same_player_position_on_real_minimap_pictures(sprite: np.ndarray):
    matcher = PlayerMatcher(sprite)
    pictures = _pictures()
    assert len(pictures) >= 20
    positions = set()
    for path in pictures:
        picture = cv2.imread(str(path))
        assert picture is not None, path
        old = legacy.find_player(picture)
        assert old is not None, path  # every one of these shows the marker
        assert matcher.match(picture) == old  # to the last bit
        height, width = picture.shape[:2]
        position = relative(old[0], old[1], picture, Box(10, 71, 10 + width, 71 + height))
        assert (position.rel_x, position.rel_y) == legacy.convert_to_relative(old, picture, width / height)
        positions.add(old)
    assert len(positions) >= 15  # the character was moving: these are not one position twenty times


@pytest.mark.parametrize("seed", range(40))
def test_the_same_answer_on_pictures_with_and_without_a_marker(sprite: np.ndarray, seed: int):
    rng = np.random.default_rng(seed)
    picture = rng.integers(
        0, 160, size=(int(rng.integers(40, 150)), int(rng.integers(120, 370)), 3), dtype=np.uint8
    )
    if seed % 4:  # three in four carry the marker, some with another marker drawn beside it
        x, y = int(rng.integers(0, picture.shape[1] - 10)), int(rng.integers(0, picture.shape[0] - 10))
        if seed % 3 == 0:
            cv2.circle(picture, (x + 13, y + 5), 4, (255, 120, 255), -1)
        patch = picture[y : y + 10, x : x + 10]
        patch[sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    assert PlayerMatcher(sprite).match(picture) == legacy.find_player(picture)


def test_the_one_difference_a_marker_cut_by_the_minimaps_edge(sprite: np.ndarray):
    """Deliberately not the same: legacy finds nothing where the game clips the marker at the frame.

    The pictures are what ``/minimap`` served on Maple2 on 2026-12-15 with the
    character at the right end of Sunken Ruins 3: 6 of the marker's 10 columns
    show. Legacy needs the whole marker inside the picture; the new matcher
    looks for a cut one when the whole one is not found.
    """
    matcher = PlayerMatcher(sprite)
    pictures = sorted((FIXTURES / "clipped").glob("*.png"))
    assert len(pictures) >= 5
    for path in pictures:
        picture = cv2.imread(str(path))
        assert picture is not None, path
        assert legacy.find_player(picture) is None, path
        assert matcher.match(picture) == (181.0, 58.0), path  # the centre, on the last column of 182


@pytest.mark.parametrize("shape", [(8, 40, 3), (40, 8, 3), (10, 10, 3), (72, 237, 3)])
def test_the_same_answer_on_pictures_with_nothing_to_find(sprite: np.ndarray, shape: tuple[int, int, int]):
    for value in (0, 40, 255):
        picture = np.full(shape, value, np.uint8)
        assert PlayerMatcher(sprite).match(picture) == legacy.find_player(picture)


# --- the map cache ------------------------------------------------------------------------


def test_each_side_reads_the_file_the_other_wrote(tmp_path: Path):
    window = {"width": CLIENT[0], "height": CLIENT[1]}
    old_cache, store = legacy.MapCache(tmp_path), MapBoxStore(tmp_path, new.DEFAULT_SETTINGS.fingerprint())
    old_cache.save((10, 71), (192, 142), window, "sunkenruins3")
    assert _corners(store.load("sunkenruins3", CLIENT)) == ((10, 71), (192, 142))
    store.save("lockeddoor", Box(10, 71, 247, 143), CLIENT, border=Box(7, 68, 250, 146))
    assert old_cache.load(window, "lockeddoor") == ((10, 71), (247, 143))


@pytest.mark.parametrize(
    "change",
    [
        {"detector_version": 4},
        {"window_width": 1280},
        {"window_height": 720},
        {"mm_br": [10, 142]},
        {"mm_tl": None},
    ],
)
def test_both_sides_refuse_the_same_records(tmp_path: Path, change: dict[str, object]):
    window = {"width": CLIENT[0], "height": CLIENT[1]}
    old_cache, store = legacy.MapCache(tmp_path), MapBoxStore(tmp_path)
    old_cache.save((10, 71), (192, 142), window, "sunkenruins3")
    path = tmp_path / "sunkenruins3.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    assert old_cache.load(window, "sunkenruins3") is None
    assert store.load("sunkenruins3", CLIENT) is None


# --- calibration timelines ----------------------------------------------------------------


@dataclass(frozen=True)
class Moment:
    """One frame of a timeline: when it arrives, what it shows, and what the bot is doing."""

    wait_s: float  # since the frame before
    screen: str  # a key of the screens below
    phase: GamePhase
    map_key: str | None = "lockeddoor"
    ask: str | None = None  # "plain" or "fresh": another thread asked for a calibration before this frame


PRE, GAME, FARM = GamePhase.PRE_GAME, GamePhase.IN_GAME, GamePhase.FARMING


def _screens() -> dict[str, np.ndarray]:
    login = np.full((256, 683, 3), BACKGROUND, np.uint8)
    cv2.rectangle(login, (3, 3), (338, 189), STROKE, 2)
    return {
        "login": _screen(login),
        "laboratory": _screen(_area("laboratory.png")),
        "cursor": _screen(_area("cursor_on_border.jpg")),
        "sunken": _screen(_area("sunken_ruins.png")),
        "menu": _screen(_area("menu_over_minimap.png")),
        "dimmed": _screen(_area("dimmed_by_notice.png")),
        "cash_shop": _screen(_area("cash_shop.png")),
        "dark": _screen(np.full((256, 683, 3), BACKGROUND, np.uint8)),
    }


def _repeat(count: int, wait_s: float, screen: str, phase: GamePhase, **more: object) -> list[Moment]:
    return [Moment(wait_s, screen, phase, **more) for _ in range(count)]  # type: ignore[arg-type]


TIMELINES: dict[str, list[Moment]] = {
    # login, then the game: provisional, settle, measure, farm, confirm, save
    "login_to_farming": [
        *_repeat(5, 0.5, "login", PRE),
        *_repeat(8, 0.5, "laboratory", GAME),
        *_repeat(8, 0.5, "laboratory", FARM),
    ],
    # a restart while a box is cached: read once, never measured again
    "cached_map": [
        *_repeat(4, 0.5, "laboratory", FARM),
        *_repeat(6, 0.5, "laboratory", GAME),
        *_repeat(6, 0.5, "laboratory", FARM),
    ],
    # a character swap: the next map is named once the screen shows it; its box is measured and saved
    "swap_to_another_map": [
        *_repeat(6, 0.5, "laboratory", FARM),
        Moment(0.5, "sunken", GAME, map_key="sunkenruins3", ask="fresh"),
        *_repeat(3, 0.5, "sunken", GAME, map_key="sunkenruins3"),
        *_repeat(8, 0.5, "sunken", FARM, map_key="sunkenruins3"),
        Moment(
            0.5, "laboratory", GAME, map_key="lockeddoor", ask="fresh"
        ),  # and back: the first map's box is cached
        *_repeat(6, 0.5, "laboratory", FARM, map_key="lockeddoor"),
    ],
    # a saved box that is not the one on screen is not used, and is replaced once confirmed
    "cache_of_another_minimap": [
        *_repeat(6, 0.5, "sunken", FARM),  # saves the narrower box under this map
        Moment(0.5, "laboratory", GAME, ask="plain"),
        *_repeat(8, 0.5, "laboratory", FARM),
    ],
    # a menu over the corner: doubtful, retried every 5 s, never saved; then the minimap is back
    "menu_covers_the_minimap": [*_repeat(30, 0.5, "menu", FARM), *_repeat(16, 0.5, "laboratory", FARM)],
    # a cached box stays while the screen cannot be measured
    "cached_then_covered": [
        *_repeat(6, 0.5, "laboratory", FARM),
        Moment(0.5, "menu", FARM, ask="plain"),
        *_repeat(6, 0.5, "dimmed", FARM),
        Moment(0.5, "dark", FARM, ask="plain"),
        *_repeat(4, 0.5, "dark", FARM),
    ],
    # nothing to find at all, then a minimap: retried after a pause
    "nothing_then_minimap": [*_repeat(7, 0.3, "dark", FARM), *_repeat(12, 0.3, "laboratory", FARM)],
    # the cursor on the border while measuring: the same box, confirmed and saved
    "cursor_on_the_border": [*_repeat(4, 0.5, "cursor", FARM), *_repeat(4, 0.5, "laboratory", FARM)],
    # a second measurement that disagrees starts the confirmation again
    "second_measurement_differs": [
        Moment(0.5, "laboratory", FARM),
        *_repeat(2, 0.6, "sunken", FARM),
        *_repeat(6, 0.6, "sunken", FARM),
    ],
    # measured in town: used, not saved; saved only after farming starts
    "town_then_farming": [*_repeat(10, 0.5, "laboratory", GAME), *_repeat(8, 0.5, "laboratory", FARM)],
    # the cash shop and back, with requests in between
    "cash_shop_and_back": [
        *_repeat(6, 0.5, "laboratory", FARM),
        Moment(0.5, "cash_shop", GAME, ask="fresh"),
        *_repeat(14, 0.5, "cash_shop", GAME),
        Moment(0.5, "laboratory", GAME, ask="plain"),
        *_repeat(6, 0.5, "laboratory", FARM),
    ],
    # a fresh request while nothing can be found is spent: the retry reads the cache again, as legacy does
    "fresh_request_in_the_dark": [
        *_repeat(6, 0.5, "laboratory", FARM),
        Moment(0.5, "dark", GAME, ask="fresh"),
        *_repeat(3, 0.3, "dark", GAME),
        *_repeat(6, 0.5, "laboratory", GAME),
    ],
    # the next map is named while the screen still shows the old one and nobody asks: nothing changes
    "map_named_before_the_screen_changes": [
        *_repeat(6, 0.5, "laboratory", FARM),
        *_repeat(4, 0.5, "laboratory", GAME, map_key="sunkenruins3"),
        *_repeat(4, 0.5, "sunken", GAME, map_key="sunkenruins3"),
        Moment(0.5, "sunken", GAME, map_key="sunkenruins3", ask="fresh"),
        *_repeat(8, 0.5, "sunken", FARM, map_key="sunkenruins3"),
    ],
    # no map named: nothing is read or saved
    "no_map_named": [*_repeat(8, 0.5, "laboratory", FARM, map_key=None)],
    # back to the login screen and in again (a disconnect)
    "disconnect_and_back": [
        *_repeat(6, 0.5, "laboratory", FARM),
        Moment(0.5, "login", PRE, ask="plain"),
        *_repeat(4, 0.5, "login", PRE),
        *_repeat(10, 0.5, "laboratory", GAME),
        *_repeat(6, 0.5, "laboratory", FARM),
    ],
}


def _records(folder: Path) -> dict[str, tuple[object, object]]:
    """The box each map's file holds."""
    found: dict[str, tuple[object, object]] = {}
    for path in sorted(folder.glob("*.json")):
        record = json.loads(path.read_text())
        found[path.stem] = (tuple(record["mm_tl"]), tuple(record["mm_br"]))
    return found


@pytest.mark.parametrize("name", sorted(TIMELINES))
def test_the_same_calibrations_and_cache_for_the_same_timeline(name: str, tmp_path: Path):
    screens = _screens()
    old_folder, new_folder = tmp_path / "old", tmp_path / "new"
    old_folder.mkdir()
    old = legacy.CalibrationLoop(legacy.MapCache(old_folder))
    clock = FakeClock(1000.0)
    calibrator = MinimapCalibrator(MapBoxStore(new_folder, new.DEFAULT_SETTINGS.fingerprint()), clock=clock)
    kinds: set[str] = set()
    for seq, moment in enumerate(TIMELINES[name], start=1):
        clock.advance(moment.wait_s)
        if moment.ask is not None:
            old.calibrated = False
            old.force_recalibrate = moment.ask == "fresh"
            calibrator.request("asked", fresh=moment.ask == "fresh")
        image = screens[moment.screen]
        was = old.step(image, moment.phase is not PRE, moment.phase is FARM, moment.map_key, clock.now())
        now = calibrator.step(
            Frame(image, seq, clock.now()), CalibrationContext(moment.phase, moment.map_key, 1)
        )
        where = f"{name}, frame {seq} ({moment.screen}, {moment.phase.value})"
        if was is None:
            assert now is None, where
        else:
            assert now is not None, where
            assert (now.box.corners, now.source.value) == ((was[0], was[1]), was[2]), where
            kinds.add(was[2])
        assert _records(new_folder) == _records(old_folder), where
    assert calibrator.count >= 1 or name == "nothing"
    assert kinds, name


def test_the_timelines_reach_every_kind_of_calibration_and_a_save(tmp_path: Path):
    screens = _screens()
    kinds: set[str] = set()
    saves = 0
    for index, (name, moments) in enumerate(sorted(TIMELINES.items())):
        folder = tmp_path / str(index)
        folder.mkdir()
        old = legacy.CalibrationLoop(legacy.MapCache(folder))
        now = 1000.0
        for moment in moments:
            now += moment.wait_s
            if moment.ask is not None:
                old.calibrated, old.force_recalibrate = False, moment.ask == "fresh"
            was = old.step(
                screens[moment.screen], moment.phase is not PRE, moment.phase is FARM, moment.map_key, now
            )
            if was is not None:
                kinds.add(was[2])
        saves += old.saves
        assert name
    assert kinds == {"cached", "measured", "provisional", "doubtful"}
    assert saves >= 8
