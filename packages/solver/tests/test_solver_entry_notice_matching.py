"""The entry notice in one frame: the stroke picture, the match at a tilt, the text lines, the bars.

On recorded pictures.

The template comes from the asset registry, as the bot's does (a pinned screenshot crop, grey).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.entry_notice.matching import (
    CONFIRM_LINES,
    MIN_SCORE,
    NOTICE_PAD,
    SAME_PLACE_PX,
    TILT_FINE,
    TILTED_HOLD,
    TILTED_MIN,
    TILTS,
    NoticeMatcher,
    Sighting,
    TemplateMissingError,
    best_of,
    find_notice,
    has_every_line,
    is_notice,
    line_bands,
    match_at_tilt,
    min_score,
    notice_crop,
    same_place,
    still_notice,
    tilts_near,
    turned_back,
)
from maple_solver.entry_notice.strokes import EDGE_MIN, STROKE_CAP, edge_map, square_kernel, stroke_map, stroke_table
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
TEMPLATE_FILE = "detection/lie_detector/starburst_text_edges.png"
POSITIVES = [
    "starburst_countdown09.jpg",
    "starburst_green.jpg",
    "starburst_pink.jpg",
    "starburst_covered.jpg",
    "starburst_round.jpg",
    "starburst_round_covered.jpg",
]
NEGATIVES = [
    "starburst_neg_effects1.jpg",
    "starburst_neg_effects2.jpg",
    "starburst_neg_effects3.jpg",
    "starburst_neg_jail.jpg",
    "room_of_truth.jpg",
    "figure_countdown_play.jpg",
    "figure_standby_window.png",
    "panel_58s.jpg",
]
TILTED = ["starburst_tilted_1.png", "starburst_tilted_2.png", "starburst_tilted_3.png"]
TILT_SEEN = 12
BOSS_BANNER = ["starburst_neg_boss_banner_1.png", "starburst_neg_boss_banner_2.png", "starburst_neg_boss_banner_3.png"]
RAINBOW = ["starburst_rainbow_1.png", "starburst_rainbow_2.png", "starburst_rainbow_3.png"]
RAINBOW_TILT = 7
BLOCK = (168, 144)


def picture(name: str) -> np.ndarray:
    image = cv2.imread(str(FIX / name))
    assert image is not None, name
    return image


@pytest.fixture(scope="module")
def template() -> np.ndarray:
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file(TEMPLATE_FILE)
    assert entry is not None
    return registry.load(entry.id, decode=Decode.GRAY)


@pytest.fixture(scope="module")
def matcher(template) -> NoticeMatcher:
    return NoticeMatcher(template)


def at(x: int, y: int, score: float = 0.8, angle: float = 0.0) -> Sighting:
    w, h = BLOCK
    return Sighting(score=score, box=(x - w // 2, y - h // 2, w, h), centre=(x, y), angle=angle)


# --- the stroke picture ----------------------------------------------------------------------------


def test_a_stroke_shows_and_a_ramp_does_not():
    ramp = np.tile(np.arange(0, 240, 6, dtype=np.uint8), (40, 1))
    plain = cv2.merge([ramp, ramp, ramp])
    inside = (slice(None), slice(1, -1))  # the picture's own border column is one step of the ramp
    assert stroke_map(plain)[inside].max() == 0
    assert stroke_map(plain)[:, 0].max() > 0  # ... and kept so: OpenCV's border handling
    lighter, darker, wide = plain.copy(), plain.copy(), plain.copy()
    lighter[:, 20, 1] = 255  # one pixel wide, in one colour channel
    darker[:, 20] = 0
    wide[:, 17:24] = 255
    assert stroke_map(lighter)[:, 20].min() == 255
    assert stroke_map(lighter)[:, 23:-1].max() == 0
    assert stroke_map(darker)[:, 20].min() == 255
    assert stroke_map(wide)[:, 19:22].max() == 0  # seven pixels wide: its inside is no stroke
    assert stroke_map(ramp)[inside].max() == 0  # a grey picture is taken too


def test_a_larger_kernel_takes_wider_strokes():
    flat = np.full((30, 30, 3), 100, np.uint8)
    flat[:, 14:16] = 255  # two pixels wide
    assert stroke_map(flat, square_kernel(5))[10, 14] == 255
    flat[:, 13:17] = 255  # four pixels wide: wider than a 3 x 3 square takes, not than a 5 x 5
    assert stroke_map(flat)[10, 14] == 0
    assert stroke_map(flat, square_kernel(5))[10, 14] == 255


def test_a_stroke_counts_in_full_from_the_cap_on():
    flat = np.full((20, 20, 3), 100, np.uint8)
    faint, strong, glaring = flat.copy(), flat.copy(), flat.copy()
    faint[:, 10] = 100 + STROKE_CAP // 2
    strong[:, 10] = 100 + STROKE_CAP
    glaring[:, 10] = 255
    assert 120 <= stroke_map(faint)[5, 10] <= 130
    assert stroke_map(strong)[5, 10] == stroke_map(glaring)[5, 10] == 255
    table = stroke_table()
    assert table.dtype == np.uint8
    assert table.shape == (256,)
    assert table[0] == 0
    assert table[STROKE_CAP] == 255
    assert table[STROKE_CAP - 1] < 255


def test_the_edge_picture_takes_any_channel_and_a_grey_picture():
    flat = np.full((20, 20, 3), 100, np.uint8)
    flat[:, 10, 2] = 100 + EDGE_MIN + 1  # red only
    assert edge_map(flat)[5, 10] == EDGE_MIN + 1
    grey = np.full((20, 20), 100, np.uint8)
    grey[:, 10] = 200
    assert edge_map(grey)[5, 9] == 100
    assert edge_map(grey).ndim == 2


# --- the match -------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", POSITIVES)
def test_the_notice_is_found_in_real_frames(matcher, name):
    found = find_notice(matcher, picture(name))
    assert found is not None
    assert found.score >= MIN_SCORE
    x, y, w, h = found.box
    assert (w, h) == BLOCK
    assert (x + w // 2, y + h // 2) == found.centre
    assert has_every_line(matcher, picture(name), found)


@pytest.mark.parametrize("name", NEGATIVES)
def test_nothing_else_looks_like_it(matcher, name):
    assert find_notice(matcher, picture(name)) is None


def test_the_countdown_frame_click_target_is_on_the_text(matcher):
    found = find_notice(matcher, picture("starburst_countdown09.jpg"))
    assert found is not None
    assert abs(found.centre[0] - 224) <= 6
    assert abs(found.centre[1] - 282) <= 6


def test_a_lower_bar_lets_a_weaker_match_through(matcher):
    frame = picture("starburst_neg_effects1.jpg")
    score, _ = matcher.score_frame(frame)
    assert find_notice(matcher, frame) is None
    assert find_notice(matcher, frame, score) is not None


@pytest.mark.parametrize("name", TILTED)
def test_a_turned_notice_is_missed_upright_and_found_at_its_tilt(matcher, name):
    frame = picture(name)
    assert find_notice(matcher, frame) is None
    found = best_of(matcher, frame, tilts_near(TILT_SEEN))
    assert found is not None
    assert is_notice(found)
    assert found.angle
    x, y, w, h = found.box
    assert (x + w // 2, y + h // 2) == found.centre


@pytest.mark.parametrize(
    ("name", "centre"), [("starburst_tilted_1.png", (232, 221)), ("starburst_tilted_3.png", (238, 232))]
)
def test_a_turned_notice_is_placed_in_the_frames_own_pixels(matcher, name, centre):
    found = best_of(matcher, picture(name), tilts_near(TILT_SEEN))
    assert found is not None
    assert abs(found.centre[0] - centre[0]) <= 8
    assert abs(found.centre[1] - centre[1]) <= 8


@pytest.mark.parametrize("name", RAINBOW)
def test_the_stripes_drown_the_edge_picture_and_not_the_stroke_picture(matcher, template, name):
    turned, _back = turned_back(picture(name), RAINBOW_TILT)
    small = cv2.resize(turned, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    edges = (edge_map(small) > EDGE_MIN).astype(np.uint8) * 255
    tpl = cv2.resize(template, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    assert float(cv2.matchTemplate(edges, tpl, cv2.TM_CCOEFF_NORMED).max()) < 0.45
    assert matcher.score_frame(turned)[0] >= MIN_SCORE


def test_the_frame_is_turned_back_around_its_middle():
    frame = np.zeros((101, 201, 3), np.uint8)
    frame[50, 150] = 255
    turned, back = turned_back(frame, 90.0)  # counter-clockwise: the point right of the middle goes up
    ys, xs = np.nonzero(turned[..., 0])
    assert abs(int(xs.mean()) - 100) <= 1
    assert abs(int(ys.mean()) - 0) <= 1
    x, y = back @ np.array([float(xs.mean()), float(ys.mean()), 1.0])
    assert abs(x - 150) <= 1
    assert abs(y - 50) <= 1


def test_nothing_is_matched_without_a_template_a_colour_frame_or_room():
    empty = NoticeMatcher(None)
    frame = picture("starburst_green.jpg")
    assert empty.score_frame(frame) == (0.0, None)
    assert empty.best_match(frame) is None
    assert empty.best_match(frame, 12) is None
    assert empty.lines_present(frame, at(700, 300)) == 0.0
    assert empty.bands == []
    with pytest.raises(TemplateMissingError):
        empty.sighting(0.9, (0, 0))


def test_a_frame_that_cannot_hold_the_text_gives_nothing(matcher):
    frame = picture("starburst_green.jpg")
    assert matcher.score_frame(None) == (0.0, None)
    assert matcher.score_frame(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)) == (0.0, None)
    assert matcher.score_frame(frame[:100, :150]) == (0.0, None)
    assert match_at_tilt(matcher, None, 12) is None
    assert match_at_tilt(matcher, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 12) is None
    assert best_of(matcher, frame[:100, :150], (0.0, *TILTS)) is None


def test_a_flat_frame_scores_nothing_and_not_a_number(matcher):
    score, place = matcher.score_frame(np.full((400, 400, 3), 90, np.uint8))
    assert score == 0.0
    assert place is not None


# --- the text lines --------------------------------------------------------------------------------


def test_the_template_has_four_text_lines(matcher):
    assert len(matcher.bands) == 4
    assert all(top < bottom for top, bottom in matcher.bands)
    assert line_bands(None) == []


@pytest.mark.parametrize("name", POSITIVES + TILTED)
def test_every_text_line_of_a_real_notice_is_there(matcher, name):
    frame = picture(name)
    found = matcher.best_match(frame, TILT_SEEN if name in TILTED else 0.0)
    assert matcher.lines_present(frame, found) >= 0.85


@pytest.mark.parametrize("name", BOSS_BANNER)
def test_a_boss_banner_lacks_the_notices_lines(matcher, name):
    frame = picture(name)
    found = matcher.best_match(frame)
    assert found is not None
    assert found.score < MIN_SCORE
    assert matcher.lines_present(frame, found) < CONFIRM_LINES
    assert not has_every_line(matcher, frame, found)


def test_a_box_far_off_the_left_is_not_measured_where_a_slice_would_wrap_round(matcher):
    # on a 400 px wide picture a box 200 half-size px left of it slices as [0:-116]: 84 columns, the
    # template's width, of the picture's own left side. It is off the frame all the same.
    frame = picture("starburst_rainbow_1.png")
    assert matcher.lines_present(frame, at(-316, 200)) == 0.0
    assert matcher.lines_present(frame, at(200, -256)) == 0.0


def test_lines_cannot_be_measured_off_the_frame_or_without_a_match(matcher):
    frame = picture(POSITIVES[0])
    assert matcher.lines_present(frame, None) == 0.0
    assert matcher.lines_present(None, at(300, 300)) == 0.0
    assert matcher.lines_present(frame, at(10, 10)) == 0.0  # the box hangs over the left and top edge
    assert matcher.lines_present(frame, at(1360, 760)) == 0.0  # ... over the right and bottom edge


# --- the bars --------------------------------------------------------------------------------------


def test_a_turned_sighting_has_a_lower_bar_and_holds_lower_once_followed():
    assert min_score(0.0) == MIN_SCORE
    assert min_score(12) == TILTED_MIN
    assert is_notice(at(0, 0, TILTED_MIN, 12))
    assert not is_notice(at(0, 0, TILTED_MIN, 0.0))
    assert not is_notice(None)
    assert still_notice(at(0, 0, TILTED_HOLD, 12))
    assert not still_notice(at(0, 0, TILTED_HOLD - 0.01, 12))
    assert still_notice(at(0, 0, MIN_SCORE))
    assert not still_notice(at(0, 0, MIN_SCORE - 0.01))
    assert not still_notice(None)


def test_one_place_is_within_the_same_place_px_either_way():
    assert same_place(at(100, 100), at(100 + SAME_PLACE_PX, 100 - SAME_PLACE_PX))
    assert not same_place(at(100, 100), at(100 + SAME_PLACE_PX + 1, 100))
    assert not same_place(at(100, 100), at(100, 100 + SAME_PLACE_PX + 1))


def test_the_tilts_near_a_tilt():
    assert tilts_near(0.0) == (0.0,)
    assert tilts_near(12) == (12, 12 - TILT_FINE, 12 + TILT_FINE)
    assert 0 not in TILTS
    assert len(TILTS) == 12
    assert max(TILTS) == 18


class Answers:
    """A look whose best match at each tilt is given."""

    def __init__(self, by_tilt: dict[float, Sighting | None]) -> None:
        self.by_tilt = by_tilt

    def best_match(self, frame, tilt: float = 0.0) -> Sighting | None:
        return self.by_tilt.get(tilt)


def test_the_best_over_tilts_is_the_one_furthest_over_its_own_bar():
    upright, turned = at(0, 0, MIN_SCORE + 0.01), at(0, 0, TILTED_MIN + 0.02, 12)
    look = Answers({0.0: upright, 12: turned, 15: None})
    assert best_of(look, None, (0.0, 12, 15)) is turned  # 0.02 over its bar against 0.01
    assert best_of(look, None, (0.0, 15)) is upright
    assert best_of(look, None, (15,)) is None
    tie = Answers({0.0: at(0, 0, MIN_SCORE), 12: at(0, 0, TILTED_MIN, 12)})
    first = best_of(tie, None, (0.0, 12))
    assert first is not None
    assert first.angle == 0.0


def test_the_crop_holds_the_countdown_and_the_blob_and_stops_at_the_frame():
    frame = np.arange(768 * 1366 * 3, dtype=np.uint32).reshape(768, 1366, 3).astype(np.uint8)
    crop, origin = notice_crop(frame, (300, 200, 168, 144))
    left, top, right, bottom = NOTICE_PAD
    assert origin == (300 - left, 200 - top)
    assert crop.shape == (144 + top + bottom, 168 + left + right, 3)
    assert np.array_equal(crop, frame[200 - top : 200 + 144 + bottom, 300 - left : 300 + 168 + right])
    crop[:] = 0
    assert frame.any()  # a copy
    _crop, origin = notice_crop(frame, (-40, -30, 168, 144))
    assert origin == (0, 0)
