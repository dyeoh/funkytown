"""The minimap: boxes, the border finder, the map cache and the player's marker."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_vision.matching.search import refine_peak
from maple_vision.minimap.box import Box
from maple_vision.minimap.cache import DETECTOR_VERSION, MapBoxStore
from maple_vision.minimap.finder import (
    DEFAULT_SETTINGS,
    FinderSettings,
    find_border,
    find_by_sides,
    measure,
    picture_box,
    plausible,
    search_area,
)
from maple_vision.minimap.player import MatchSettings, PlayerMatcher, relative
from structlog.testing import capture_logs

BACKGROUND, STROKE = 40, (230, 230, 230)
DRAWN_BORDER = Box(6, 67, 252, 148)  # the outer edge of the 2 px border drawn by _drawn_border
CLIENT = (1366, 768)


def _area() -> np.ndarray:
    """An empty top-left of a client: what the minimap is searched in."""
    return np.full((256, 683, 3), BACKGROUND, np.uint8)


def _drawn_border(cut: tuple[int, int] | None = None) -> np.ndarray:
    area = _area()
    cv2.rectangle(area, (7, 68), (250, 146), STROKE, 2)
    if cut is not None:
        area[60:75, cut[0] : cut[1]] = BACKGROUND  # something dark over the top line
    return area


def _bright(area: np.ndarray) -> np.ndarray:
    return cv2.inRange(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), DEFAULT_SETTINGS.brightness_min, 255) > 0


# --- Box ----------------------------------------------------------------------------------


def test_a_box_knows_its_size_and_corners():
    box = Box(10, 71, 247, 143)
    assert (box.width, box.height, box.area) == (237, 72, 237 * 72)
    assert box.corners == ((10, 71), (247, 143))
    assert Box.from_corners((10, 71), (247, 143)) == box
    assert not box.empty
    assert Box(5, 5, 5, 9).empty
    assert Box(5, 5, 4, 9).area == 0


def test_two_boxes_agree_within_a_tolerance():
    box = Box(10, 71, 247, 143)
    assert box.same_as(Box(11, 72, 249, 141), 3)
    assert not box.same_as(Box(10, 71, 247, 150), 3)
    assert not box.same_as(None, 3)


def test_a_crop_is_a_view_of_the_image_and_empty_outside_it():
    image = np.arange(20 * 30 * 3, dtype=np.uint8).reshape(20, 30, 3)
    crop = Box(5, 2, 15, 12).crop(image)
    assert crop.shape == (10, 10, 3)
    assert np.shares_memory(crop, image)
    assert Box(40, 40, 50, 50).crop(image).size == 0


# --- the finder ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        (Box(10, 71, 247, 143), True),  # Laboratory
        (Box(10, 71, 176, 145), True),  # the smallest ever cached
        (Box(10, 32, 40, 62), False),  # a 30x30 box cached right after login
        (Box(3, 3, 338, 50), False),  # too short
        (Box(10, 71, 378, 147), True),  # Henesys: wider than a quarter of the screen
        (Box(3, 3, 338, 189), False),  # the login panel
        (Box(0, 0, 683, 256), False),  # a window covering the corner
        (Box(481, 123, 605, 250), False),  # scenery in mid-screen
    ],
)
def test_what_can_be_a_minimap(box: Box, expected: bool):
    assert plausible(box) is expected


def test_the_search_area_is_the_top_third_and_left_half():
    image = np.zeros((768, 1366, 3), np.uint8)
    area = search_area(image)
    assert area.shape == (256, 683, 3)
    assert np.shares_memory(area, image)


def test_the_picture_lies_inside_the_border_and_is_never_smaller_than_the_marker():
    assert picture_box(Box(7, 68, 250, 146)) == Box(10, 71, 247, 143)
    assert picture_box(Box(7, 68, 12, 72)) == Box(10, 71, 20, 81)


def _area_with_boxes(*, minimap_closed: bool) -> np.ndarray:
    """The 30x30 map emblem, scenery, and the minimap (its border open if something covers it)."""
    area = _area()
    cv2.rectangle(area, (7, 24), (37, 54), STROKE, 2)  # map emblem
    cv2.rectangle(area, (478, 120), (608, 253), STROKE, 2)  # scenery
    cv2.rectangle(area, (7, 68), (250, 146), STROKE, 2)  # minimap
    if not minimap_closed:
        area[100:120, 5:12] = BACKGROUND  # its left side covered in the middle
    return area


def test_only_the_docked_minimap_is_taken_when_only_a_minimap_will_do():
    assert find_border(_area_with_boxes(minimap_closed=True), plausible_only=True) == DRAWN_BORDER
    assert find_border(_area_with_boxes(minimap_closed=False), plausible_only=True) is None
    # with any box allowed (before login) the largest closed one wins
    any_box = find_border(_area_with_boxes(minimap_closed=False))
    assert any_box is not None
    assert (any_box.left, any_box.top) == (477, 119)


def test_nothing_bright_is_no_border():
    assert find_border(_area()) is None
    assert find_border(np.zeros((0, 5, 3), np.uint8)) is None  # the search area of a client a few pixels high
    assert measure(np.zeros((2, 1, 3), np.uint8)) is None
    assert measure(np.full((768, 1366, 3), BACKGROUND, np.uint8)) is None


def test_measure_gives_the_picture_box_on_a_whole_client_image():
    image = np.full((768, 1366, 3), BACKGROUND, np.uint8)
    image[:256, :683] = _drawn_border()
    assert measure(image) == picture_box(DRAWN_BORDER)


def test_a_top_line_cut_in_two_is_still_a_border_but_one_mostly_gone_is_not():
    assert find_border(_drawn_border(), plausible_only=True) == DRAWN_BORDER
    assert find_border(_drawn_border(cut=(50, 75)), plausible_only=True) == DRAWN_BORDER
    assert find_border(_drawn_border(cut=(40, 230)), plausible_only=True) is None


def test_the_sides_give_the_same_box_as_the_closed_ring():
    assert find_by_sides(_bright(_drawn_border()), plausible_only=True) == DRAWN_BORDER


def test_the_cursor_over_the_top_left_corner_does_not_hide_the_border():
    area = _drawn_border()
    area[60:84, 0:22] = BACKGROUND  # the corner and the top of the left side are covered
    assert find_border(area, plausible_only=True) == DRAWN_BORDER


def test_a_bright_row_just_above_the_border_is_not_taken_for_its_top_line():
    area = _drawn_border(cut=(50, 75))
    area[63, 5:253] = 230  # a line of some header 4 px above the border
    assert find_border(area, plausible_only=True) == DRAWN_BORDER


def test_a_bigger_bright_box_elsewhere_is_not_the_docked_minimap():
    area = _drawn_border(cut=(50, 75))
    cv2.rectangle(area, (300, 60), (660, 240), STROKE, 2)  # a window further right
    area[55:70, 400:430] = BACKGROUND  # ... its top line cut as well
    assert find_by_sides(_bright(area)) == DRAWN_BORDER  # even when any box would do


def test_an_icon_sized_or_hollowed_out_ring_is_not_a_border():
    area = _area()
    cv2.rectangle(area, (50, 50), (70, 70), STROKE, 2)  # smaller than a border can be
    assert find_border(area) is None
    area = _area()
    cv2.circle(area, (200, 120), 60, STROKE, 2)  # fills too little of its bounding box
    assert find_border(area) is None


def test_the_fingerprint_follows_the_settings():
    assert DEFAULT_SETTINGS.fingerprint() == FinderSettings().fingerprint()
    assert FinderSettings(brightness_min=180).fingerprint() != DEFAULT_SETTINGS.fingerprint()
    assert len(DEFAULT_SETTINGS.fingerprint()) == 12


# --- the map cache ------------------------------------------------------------------------

LABORATORY, SUNKEN_RUINS = Box(10, 71, 247, 143), Box(10, 71, 192, 142)


def test_a_saved_box_is_loaded_again_for_the_same_map_and_client_size(tmp_path: Path):
    store = MapBoxStore(tmp_path / "maps", "abc")
    picture = np.full((72, 237, 3), 90, np.uint8)
    assert store.save("lockeddoor", LABORATORY, CLIENT, border=Box(7, 68, 250, 146), picture=picture)
    assert store.load("lockeddoor", CLIENT) == LABORATORY
    assert store.load("sunkenruins3", CLIENT) is None
    assert sorted(path.name for path in (tmp_path / "maps").iterdir()) == ["lockeddoor.json", "lockeddoor_minimap.png"]
    saved = cv2.imread(str(tmp_path / "maps" / "lockeddoor_minimap.png"))
    assert saved is not None
    assert saved.shape == picture.shape
    record = json.loads((tmp_path / "maps" / "lockeddoor.json").read_text())
    assert record["border_box"] == [7, 68, 250, 146]
    assert record["settings"] == "abc"


def test_a_file_written_by_the_legacy_bot_is_read(tmp_path: Path):
    legacy = {
        "detector_version": DETECTOR_VERSION,
        "mm_tl": [10, 71],
        "mm_br": [192, 142],
        "window_width": 1366,
        "window_height": 768,
    }
    (tmp_path / "sunkenruins3.json").write_text(json.dumps(legacy, indent=2))
    assert MapBoxStore(tmp_path, "abc").load("sunkenruins3", CLIENT) == SUNKEN_RUINS


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"detector_version": 3}, "detector_version"),
        ({"window_width": 1280}, "client_size"),
        ({"settings": "other"}, "finder_settings"),
        ({"mm_br": [10, 142]}, "empty_box"),
    ],
)
def test_a_record_that_cannot_be_trusted_is_not_used(tmp_path: Path, change: dict[str, object], reason: str):
    store = MapBoxStore(tmp_path, "abc")
    store.save("lockeddoor", LABORATORY, CLIENT)
    path = tmp_path / "lockeddoor.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    with capture_logs() as logs:
        assert store.load("lockeddoor", CLIENT) is None
    assert [(entry["event"], entry["reason"]) for entry in logs] == [("minimap.cache_stale", reason)]


@pytest.mark.parametrize(
    "content", ["{not json", "[]", '{"detector_version": 5}', '{"detector_version": 5, "mm_tl": 4}']
)
def test_a_damaged_file_is_no_box(tmp_path: Path, content: str):
    (tmp_path / "lockeddoor.json").write_text(content)
    with capture_logs() as logs:
        assert MapBoxStore(tmp_path).load("lockeddoor", CLIENT) is None
    assert [entry["event"] for entry in logs] == ["minimap.cache_unreadable"]


@pytest.mark.parametrize("map_key", [None, "", ".", "..", "../outside", "maps/inside", "..\\outside", "C:outside"])
def test_no_map_or_a_key_that_is_a_path_reads_and_writes_nothing(tmp_path: Path, map_key: str | None):
    store = MapBoxStore(tmp_path / "maps")
    assert store.save(map_key, LABORATORY, CLIENT) is False
    assert store.load(map_key, CLIENT) is None
    assert not (tmp_path / "maps").exists()
    assert list(tmp_path.iterdir()) == []


def test_a_save_leaves_no_temporary_file_and_replaces_the_old_record(tmp_path: Path):
    store = MapBoxStore(tmp_path)
    store.save("lockeddoor", SUNKEN_RUINS, CLIENT)
    store.save("lockeddoor", LABORATORY, CLIENT)
    assert [path.name for path in tmp_path.iterdir()] == ["lockeddoor.json"]
    assert store.load("lockeddoor", CLIENT) == LABORATORY


def test_a_save_that_fails_is_reported_and_not_raised(tmp_path: Path):
    blocker = tmp_path / "maps"
    blocker.write_text("a file where the folder should be")
    with capture_logs() as logs:
        assert MapBoxStore(blocker).save("lockeddoor", LABORATORY, CLIENT) is False
    assert [entry["event"] for entry in logs] == ["minimap.cache_save_failed"]


# --- the player's marker ------------------------------------------------------------------


def marker_sprite() -> np.ndarray:
    """A 10x10 BGRA marker like the game's: a yellow disc with a dark rim, transparent corners."""
    sprite = np.zeros((10, 10, 4), np.uint8)
    cv2.circle(sprite, (5, 5), 4, (20, 60, 90, 255), -1)
    cv2.circle(sprite, (5, 5), 3, (40, 220, 255, 255), -1)
    return sprite


def minimap_with_marker(at: tuple[int, int] | None, neighbour: tuple[int, int] | None = None) -> np.ndarray:
    """A minimap picture with the marker's top-left at ``at`` and, next to it, another marker."""
    rng = np.random.default_rng(3)
    picture = rng.integers(20, 90, size=(72, 237, 3), dtype=np.uint8)
    if neighbour is not None:
        cv2.circle(picture, neighbour, 4, (255, 120, 255), -1)  # a summon's marker, drawn underneath
    if at is not None:
        sprite = marker_sprite()
        patch = picture[at[1] : at[1] + 10, at[0] : at[0] + 10]
        patch[sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    return picture


def test_the_marker_is_found_at_its_centre_even_next_to_another_marker():
    matcher = PlayerMatcher(marker_sprite())
    for neighbour in (None, (73, 35)):
        found = matcher.match(minimap_with_marker((60, 30), neighbour))
        assert found is not None
        assert abs(found[0] - 65) < 0.5
        assert abs(found[1] - 35) < 0.5


def test_a_sprite_with_nothing_visible_is_refused():
    with pytest.raises(ValueError, match="transparent"):
        PlayerMatcher(np.zeros((10, 10, 4), np.uint8))


def test_no_marker_is_no_position():
    matcher = PlayerMatcher(marker_sprite())
    assert matcher.match(minimap_with_marker(None)) is None
    assert matcher.match(np.full((72, 237, 3), 40, np.uint8)) is None  # uniform: no correlation defined
    assert matcher.match(np.zeros((72, 237, 3), np.uint8)) is None


def test_a_picture_smaller_than_the_marker_is_no_position():
    matcher = PlayerMatcher(marker_sprite())
    assert matcher.match(np.full((8, 40, 3), 40, np.uint8)) is None
    assert matcher.match(np.full((40, 8, 3), 40, np.uint8)) is None


# The marker of minimap_with_marker((60, 30)) covers columns 60..69 and rows 30..39; its centre is (65, 35).
CUTS = range(1, 6)  # hidden columns or rows, up to half the marker
TOO_DEEP = range(6, 10)


def _cut(picture: np.ndarray, left: int = 0, right: int = 0, top: int = 0, bottom: int = 0) -> np.ndarray:
    """``picture`` cropped so that its edges hide that many columns or rows of the marker at (60, 30)."""
    rows = slice(30 + top if top else 0, 40 - bottom if bottom else picture.shape[0])
    columns = slice(60 + left if left else 0, 70 - right if right else picture.shape[1])
    return np.ascontiguousarray(picture[rows, columns])


def _centre_after(left: int = 0, top: int = 0) -> tuple[float, float]:
    """Where the marker's centre lies on a picture cropped by ``_cut``."""
    x = 5.0 - left if left else 65.0
    y = 5.0 - top if top else 35.0
    return x, y


@pytest.mark.parametrize("cut", CUTS)
def test_a_marker_cut_by_one_edge_is_found_at_its_true_centre(cut: int):
    matcher = PlayerMatcher(marker_sprite())
    picture = minimap_with_marker((60, 30))
    assert matcher.match(_cut(picture, right=cut)) == _centre_after()
    assert matcher.match(_cut(picture, bottom=cut)) == _centre_after()
    assert matcher.match(_cut(picture, left=cut)) == _centre_after(left=cut)
    assert matcher.match(_cut(picture, top=cut)) == _centre_after(top=cut)


@pytest.mark.parametrize("across", CUTS)
@pytest.mark.parametrize("down", CUTS)
def test_a_marker_cut_by_a_corner_is_found_at_its_true_centre(across: int, down: int):
    matcher = PlayerMatcher(marker_sprite())
    picture = minimap_with_marker((60, 30))
    assert matcher.match(_cut(picture, right=across, bottom=down)) == _centre_after()
    assert matcher.match(_cut(picture, left=across, bottom=down)) == _centre_after(left=across)
    assert matcher.match(_cut(picture, right=across, top=down)) == _centre_after(top=down)
    assert matcher.match(_cut(picture, left=across, top=down)) == _centre_after(left=across, top=down)


def test_a_marker_cut_in_half_lies_on_the_edge_itself():
    picture = _cut(minimap_with_marker((60, 30)), right=5)
    found = PlayerMatcher(marker_sprite()).match(picture)
    assert found == (65.0, 35.0)
    assert found[0] == picture.shape[1]  # one past the last column: the position is not pulled inside
    assert relative(found[0], found[1], picture, Box(10, 71, 10 + picture.shape[1], 71 + 72)).rel_x == 1.0


@pytest.mark.parametrize("cut", TOO_DEEP)
def test_a_marker_hidden_by_more_than_half_is_no_position(cut: int):
    matcher = PlayerMatcher(marker_sprite())
    picture = minimap_with_marker((60, 30))
    for hidden in ({"right": cut}, {"left": cut}, {"top": cut}, {"bottom": cut}, {"right": cut, "bottom": 2}):
        assert matcher.match(_cut(picture, **hidden)) is None


def test_a_whole_marker_is_found_by_the_whole_search_as_before():
    picture = minimap_with_marker((60, 30))
    no_edge_search = PlayerMatcher(marker_sprite(), MatchSettings(edge_match_min=2.0))
    assert PlayerMatcher(marker_sprite()).match(picture) == no_edge_search.match(picture)
    assert no_edge_search.match(_cut(picture, right=3)) is None  # the edge search is what finds a cut marker


def test_only_the_true_place_of_a_cut_marker_is_accepted():
    matcher = PlayerMatcher(marker_sprite())
    for hidden in ({"right": 4}, {"left": 5}, {"top": 1}, {"right": 5, "bottom": 5}):
        neighbour = (55, 35) if "right" in hidden else (73, 35)  # another marker on the side that stays visible
        picture = _cut(minimap_with_marker((60, 30), neighbour), **hidden)
        assert matcher.match(picture) is not None
        image = picture.astype(np.float32)
        height, width = picture.shape[:2]
        places = [(x, y) for x in range(-5, width - 4) for y in range(-5, height - 4)]
        over_an_edge = [(x, y) for x, y in places if x < 0 or y < 0 or x + 10 > width or y + 10 > height]
        accepted = [p for p in over_an_edge if matcher._accepted_at(image, matcher._template, matcher._mask, p)]
        assert len(accepted) == 1, hidden


def test_a_cut_look_alike_that_differs_in_brightness_is_rejected():
    sprite = marker_sprite()
    picture = minimap_with_marker(None)
    dim = (sprite[..., :3] * 0.3).astype(np.uint8)
    patch = picture[30:40, 60:70]
    patch[sprite[..., 3] > 0] = dim[sprite[..., 3] > 0]
    cut = _cut(picture, right=4)
    assert PlayerMatcher(sprite).match(cut) is None
    assert PlayerMatcher(sprite, MatchSettings(edge_error_max=1e12)).match(cut) == (65.0, 35.0)


def test_a_look_alike_on_one_edge_does_not_hide_the_marker_on_another():
    sprite = marker_sprite()
    opaque = sprite[..., 3] > 0
    picture = minimap_with_marker((60, 30))
    noise = np.random.default_rng(11).integers(-12, 13, size=(10, 10, 3))
    marker = picture[30:40, 60:70]
    marker[opaque] = np.clip(marker.astype(np.int32) + noise, 0, 255).astype(np.uint8)[
        opaque
    ]  # a real one is not exact
    picture[30:40, 20:30][opaque] = (sprite[..., :3] * 0.5).astype(np.uint8)[opaque]  # the same pattern, far darker
    cut = np.ascontiguousarray(picture[:, 24:66])  # 4 columns of each hidden: look-alike left, marker right
    matcher = PlayerMatcher(sprite)
    assert matcher.match(cut) == (65.0 - 24, 35.0)
    proposals = matcher._overhangs(cut.astype(np.float32))
    assert len(proposals) == 2
    assert proposals[0][0] < 0  # the look-alike over the left edge scores higher, and is refused for its colours


def test_another_marker_at_the_edge_is_not_the_player():
    picture = minimap_with_marker(None)
    cv2.circle(picture, (65, 35), 4, (255, 120, 255), -1)  # a summon's marker, cut by the edge below
    matcher = PlayerMatcher(marker_sprite())
    for cut in CUTS:
        assert matcher.match(_cut(picture, right=cut)) is None


def test_a_cut_marker_on_a_larger_client_is_found():
    sprite = marker_sprite()
    scale = (1.5, 1.5)
    big = cv2.resize(sprite, None, fx=scale[0], fy=scale[1], interpolation=cv2.INTER_LINEAR)
    picture = np.full((108, 356, 3), 40, np.uint8)
    picture[40:55, 90:105][big[..., 3] > 0] = big[..., :3][big[..., 3] > 0]
    found = PlayerMatcher(sprite).match(np.ascontiguousarray(picture[:, :100]), scale)  # 5 of 15 columns hidden
    assert found is not None
    assert abs(found[0] - 97) <= 1
    assert abs(found[1] - 47) <= 1


def test_pictures_barely_larger_than_the_marker_and_thin_markers_do_not_raise():
    matcher = PlayerMatcher(marker_sprite())
    rng = np.random.default_rng(5)
    for shape in ((10, 10, 3), (10, 40, 3), (40, 10, 3), (12, 13, 3)):
        assert matcher.match(rng.integers(20, 90, size=shape, dtype=np.uint8)) is None
    tiny = np.zeros((8, 24, 3), np.uint8)  # nothing for the whole search to find
    assert matcher.match(tiny, (0.1, 0.1)) is None  # a 1x1 marker has no half to hang over an edge


def test_a_look_alike_that_scores_well_but_differs_in_brightness_is_rejected():
    sprite = marker_sprite()
    picture = minimap_with_marker(None)
    dim = (sprite[..., :3] * 0.3).astype(np.uint8)  # the same pattern, far darker: correlates, but is not it
    patch = picture[30:40, 60:70]
    patch[sprite[..., 3] > 0] = dim[sprite[..., 3] > 0]
    assert PlayerMatcher(sprite).match(picture) is None
    assert PlayerMatcher(sprite, MatchSettings(error_max=1e12)).match(picture) is not None


def test_on_a_larger_client_the_sprite_is_resized_once():
    sprite = marker_sprite()
    scale = (1.5, 1.5)
    big = cv2.resize(sprite, None, fx=scale[0], fy=scale[1], interpolation=cv2.INTER_LINEAR)
    picture = np.full((108, 356, 3), 40, np.uint8)
    picture[40:55, 90:105][big[..., 3] > 0] = big[..., :3][big[..., 3] > 0]
    matcher = PlayerMatcher(sprite)
    found = matcher.match(picture, scale)
    assert found is not None
    assert abs(found[0] - 97) <= 1
    assert abs(found[1] - 47) <= 1
    template = matcher._template
    matcher.match(picture, scale)
    assert matcher._template is template  # kept, not rebuilt
    assert matcher.match(picture) is None  # the sprite at its own size is not on this picture


def test_a_client_so_small_that_the_sprite_would_vanish_is_no_position():
    matcher = PlayerMatcher(marker_sprite())
    picture = minimap_with_marker((60, 30))
    assert matcher.match(picture, (0.02, 0.02)) is None  # a window on its way to being minimised
    assert matcher.match(picture, (1.0, 0.04)) is None
    assert matcher.match(picture) is not None  # and the matcher still works afterwards


@pytest.mark.parametrize("shape", [(10, 10, 3), (10, 10), (0, 10, 4)])
def test_a_sprite_that_is_not_bgra_is_refused_at_once(shape: tuple[int, ...]):
    with pytest.raises(ValueError, match="BGRA"):
        PlayerMatcher(np.zeros(shape, np.uint8))


def test_a_client_within_a_hundredth_of_the_reference_uses_the_sprite_as_it_is():
    matcher = PlayerMatcher(marker_sprite())
    found = matcher.match(minimap_with_marker((60, 30)), (1.005, 0.995))
    assert found is not None
    assert matcher._template.shape == (10, 10, 3)


def test_the_relative_position_divides_both_axes_by_the_width():
    picture = np.zeros((72, 237, 3), np.uint8)
    position = relative(118.5, 36.0, picture, LABORATORY)
    assert position.rel_x == pytest.approx(0.5)
    assert position.rel_y == pytest.approx(36.0 / 237)
    assert (position.x_px, position.y_px, position.minimap_width) == (118.5, 36.0, 237)


def test_a_peak_is_moved_as_the_legacy_bot_moves_it():
    scores = np.zeros((5, 5), np.float32)
    scores[2, 1:4] = (0.5, 1.0, 0.8)
    scores[1:4, 2] = (0.6, 1.0, 0.6)
    x, y = refine_peak(scores, 2, 2)
    # The parabola's top is at 2 + 0.3/1.4; legacy gives 2 - 0.3/1.4 (see refine_peak). Parity first.
    assert x == pytest.approx(2 - 0.3 / 1.4, abs=1e-6)
    assert y == pytest.approx(2.0)
    assert refine_peak(scores, 0, 0) == (0.0, 0.0)  # on the edge there is nothing to fit
    assert refine_peak(np.ones((3, 3), np.float32), 1, 1) == (1.0, 1.0)  # flat: no peak
