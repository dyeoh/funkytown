"""The Lie Detector panel: found by its layout on recorded pictures, followed by its strip, confirmed once."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.lie_detector.panel import (
    CANDIDATES,
    DETECT_THRESHOLD,
    MATCH_THRESHOLD,
    NMS_PX,
    PANEL_H,
    PANEL_W,
    SEARCH_SCALE,
    STRIP,
    STRIP_THRESHOLD,
    PanelDetector,
    PanelFinder,
    PanelMatch,
    best_near,
    input_point,
    layout_score,
    outline_template,
    strip_box,
    strip_score,
)

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
# picture -> the classic box's top-left inside it
PANELS = {
    "panel_58s.jpg": (23, 20),
    "panel_10s.jpg": (23, 20),
    "panel_green.jpg": (20, 20),
    "panel_tan.jpg": (20, 20),
    "panel_red.jpg": (20, 20),
}
TALL_PANELS = {
    "panel_tall_cursor_1.png": (20, 44),
    "panel_tall_cursor_2.png": (21, 45),
    "panel_tall_cursor_3.png": (20, 45),
}


@pytest.fixture(scope="module")
def finder() -> PanelFinder:
    return PanelFinder()


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _picture(name):
    image = cv2.imread(str(FIX / name))
    assert image is not None
    return image


def _paste(frame, name, at):
    crop = _picture(name)
    x, y = at
    frame[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return frame


def _near(found, expected, slack=2):
    return found is not None and abs(found[0] - expected[0]) <= slack and abs(found[1] - expected[1]) <= slack


@pytest.mark.parametrize("name", sorted(PANELS) + sorted(TALL_PANELS))
@pytest.mark.parametrize("at", [(380, 290), (1060, 20), (60, 470)])
def test_every_recorded_look_is_found_where_it_is(finder, name, at):
    offset = {**PANELS, **TALL_PANELS}[name]
    frame = _paste(_scene(), name, at)
    score, found = finder.find(frame)
    assert score >= DETECT_THRESHOLD
    assert _near(found, (at[0] + offset[0], at[1] + offset[1]))


@pytest.mark.parametrize("name", ["damage_wall.jpg", "room_of_truth.jpg", "passed_notice_real.png"])
def test_pictures_that_are_not_a_panel_stay_low(finder, name):
    assert finder.find(_paste(_scene(), name, (500, 200))).score < MATCH_THRESHOLD


def test_a_frame_with_no_edges_or_smaller_than_the_outlines_has_no_candidates(finder):
    assert finder.candidates(np.full((768, 1366, 3), 40, np.uint8)) == []
    assert finder.candidates(_scene()[:100, :100]) == []
    assert finder.find(np.zeros((768, 1366, 3), np.uint8)) == PanelMatch(0.0, None)


def test_the_search_checks_its_best_peaks_apart_from_each_other(finder):
    frame = _paste(_paste(_scene(), "panel_58s.jpg", (100, 100)), "panel_tan.jpg", (800, 400))
    candidates = finder.candidates(frame)
    assert len(candidates) == CANDIDATES
    apart = (NMS_PX - 1) / SEARCH_SCALE  # a peak taken blanks NMS_PX half-resolution px around it
    for i, (x0, y0) in enumerate(candidates):
        for x1, y1 in candidates[i + 1 :]:
            assert max(abs(x1 - x0), abs(y1 - y0)) > apart
    assert any(_near(c, (123, 120), 6) or _near(c, (820, 420), 6) for c in candidates)


def test_the_outline_template_holds_both_boxes_at_half_size():
    template, pad = outline_template(SEARCH_SCALE)
    assert template.dtype == np.float32
    assert template.shape == (int(PANEL_H * SEARCH_SCALE) + 2 * pad, int(PANEL_W * SEARCH_SCALE) + 2 * pad)
    strip_row = pad + int(STRIP[1] * SEARCH_SCALE)
    panel_row = pad
    assert template[strip_row].max() > template[panel_row].max() > 0  # the strip weighs more


@pytest.mark.parametrize("name", sorted(PANELS) + sorted(TALL_PANELS))
def test_one_spot_scores_what_the_search_scored_there(finder, name):
    frame = _paste(_scene(), name, (380, 290))
    score, found = finder.find(frame)
    assert found is not None
    assert layout_score(frame, found) == pytest.approx(score, abs=1e-9)


def test_the_layout_score_drops_when_the_panel_moves():
    frame = _paste(_scene(), "panel_tan.jpg", (500, 300))
    assert layout_score(frame, (520, 320)) >= MATCH_THRESHOLD
    assert layout_score(frame, (620, 320)) < MATCH_THRESHOLD


@pytest.mark.parametrize("y", [0, 1, 4, 30])
def test_the_taller_panel_is_found_close_under_the_top_of_the_client(finder, y):
    cut = 18  # 18 px of the crop's margin cut off: the panel's own top edge is 3 px under the crop's
    crop = _picture("panel_tall_cursor_1.png")[cut:]
    frame = _scene()
    frame[y : y + crop.shape[0], 400 : 400 + crop.shape[1]] = crop
    score, found = finder.find(frame)
    assert score >= DETECT_THRESHOLD
    assert _near(found, (420, y + 44 - cut))


def test_a_classic_panel_close_under_the_top_is_scored_without_the_taller_top_side(finder):
    """Fewer than TALL_PANEL_EXTRA rows above the box: only the classic top side can count."""
    crop = _picture("panel_58s.jpg")[10:]
    frame = _scene()
    frame[0 : crop.shape[0], 400 : 400 + crop.shape[1]] = crop
    score, found = finder.find(frame)
    assert score >= DETECT_THRESHOLD
    assert _near(found, (423, 10))
    assert layout_score(frame, (423, 10)) >= DETECT_THRESHOLD


def test_a_box_that_does_not_fit_in_the_frame_scores_nothing():
    frame = _scene()
    assert best_near(frame, (2, 100), 0) == PanelMatch(0.0, None)
    assert best_near(frame, (100, 3), 0) == PanelMatch(0.0, None)
    assert best_near(frame, (1366 - PANEL_W - 3, 100), 0) == PanelMatch(0.0, None)
    assert best_near(frame, (100, 768 - PANEL_H - 3), 0) == PanelMatch(0.0, None)
    assert best_near(frame, (1366 - PANEL_W - 4, 768 - PANEL_H - 4), 0).at == (1366 - PANEL_W - 4, 768 - PANEL_H - 4)
    assert layout_score(frame, (-30, 10)) == 0.0


@pytest.mark.parametrize("name", sorted(PANELS) + sorted(TALL_PANELS))
def test_the_strip_alone_tells_a_panel_that_is_there(finder, name):
    frame = _paste(_scene(), name, (380, 290))
    found = finder.find(frame).at
    assert found is not None
    x, y = found
    assert strip_score(frame, found) >= STRIP_THRESHOLD
    assert strip_score(frame, (x + 1, y + 1)) >= STRIP_THRESHOLD  # the search lands a pixel off at times
    assert strip_score(frame, (x + 2, y - 2)) >= STRIP_THRESHOLD
    assert strip_score(frame, (x + 100, y)) < STRIP_THRESHOLD  # the panel moved
    assert strip_score(_scene(), found) < STRIP_THRESHOLD  # the panel went


def test_a_wall_of_sharp_edges_is_not_a_strip():
    """Damage numbers: sharp borders everywhere, but no flat margins beside the strip."""
    frame = _paste(np.full((768, 1366, 3), 40, np.uint8), "damage_wall.jpg", (839, 52))
    assert all(strip_score(frame, (x, y)) < STRIP_THRESHOLD for x in range(839, 960, 20) for y in range(0, 160, 20))


def test_a_strip_off_the_frame_scores_nothing():
    frame = _scene()
    assert strip_score(frame, (1300, 700)) == 0.0
    assert strip_score(frame, (-30, 10)) == 0.0
    assert strip_score(frame, (100, -87)) == 0.0  # the margins start 40 px above the strip, which is 132 px down
    assert strip_score(frame, (100, -86)) > 0.0
    assert strip_score(frame, (6, 768 - STRIP[1] - STRIP[3] - 6)) > 0.0
    assert strip_score(frame, (6, 768 - STRIP[1] - STRIP[3] - 5)) == 0.0


def test_strip_and_click_point_follow_the_panel():
    assert strip_box((403, 310)) == (428, 442, 196, 44)  # Maple2 recording
    assert input_point((403, 310)) == (428 + 98, 442 + 44 + 20)  # "Please click and enter."
    assert input_point((0, 0)) == (25 + 98, 132 + 44 + 20)


def test_the_detector_confirms_then_says_so_once_per_sighting(finder):
    detector = PanelDetector(finder)
    panel = _paste(_scene(), "panel_58s.jpg", (380, 290))
    empty = _scene()
    assert [detector.update(f) for f in (panel, panel, panel)] == [False, True, False]
    assert _near(detector.last_at, (403, 310))
    assert detector.last_score >= DETECT_THRESHOLD
    assert detector.update(empty) is False
    assert detector.last_at is None or detector.last_score < DETECT_THRESHOLD
    assert [detector.update(f) for f in (panel, panel)] == [False, True]


def test_a_low_check_between_sightings_starts_the_count_again(finder):
    detector = PanelDetector(finder, confirm=3)
    panel = _paste(_scene(), "panel_58s.jpg", (380, 290))
    empty = _scene()
    assert [detector.update(f) for f in (panel, panel, empty, panel, panel, panel)] == [
        False,
        False,
        False,
        False,
        False,
        True,
    ]


def test_the_threshold_and_confirm_count_are_the_callers(finder):
    panel = _paste(_scene(), "panel_58s.jpg", (380, 290))
    assert PanelDetector(finder, threshold=1.01, confirm=1).update(panel) is False
    assert PanelDetector(finder, threshold=0.0, confirm=1).update(_scene()) is True


def test_present_checks_one_frame_anywhere_or_at_a_place(finder):
    detector = PanelDetector(finder)
    panel = _paste(_scene(), "panel_58s.jpg", (380, 290))
    found = finder.find(panel).at
    assert found is not None
    assert detector.present(panel)
    assert detector.present(panel, found)
    assert not detector.present(panel, (found[0] + 200, found[1]))
    assert not detector.present(_scene())


# --- cases added after breaking the code (a change each of these catches survived the tests above) ---


def test_a_panel_found_only_at_the_third_peak_of_a_busy_frame(finder):
    """On this game frame the first two half-resolution peaks lie on the scenery: the third is the panel."""
    frame = _scene()
    game = cv2.imread(str(FIX / "starburst_neg_effects2.jpg"))
    assert game is not None
    frame[:] = game
    frame = _paste(frame, "panel_tall_cursor_3.png", (880, 255))  # the classic box at (900, 300)
    score, found = finder.find(frame)
    assert score >= DETECT_THRESHOLD
    assert _near(found, (900, 300), 3)
    candidates = finder.candidates(frame)
    assert len(candidates) == 3
    assert [_near(candidate, found, 12) for candidate in candidates] == [
        False,
        False,
        True,
    ]  # only the third is the panel


def _put(crop, top):
    """A flat client with CROP at x 380 and row TOP (cut where it runs above the client)."""
    frame = np.full((768, 1366, 3), 30, np.uint8)
    cut = max(0, -top)
    frame[top + cut : top + crop.shape[0], 380 : 380 + crop.shape[1]] = crop[cut:]
    return frame


def _tall_without_its_right_side():
    """The taller panel with its right side painted over: the panel's sides then hold only with the taller top."""
    crop = _picture("panel_tall_cursor_1.png").copy()
    right = 20 + PANEL_W
    crop[:, right - 6 : right + 4] = crop[:, right - 12 : right - 11]
    return crop


@pytest.mark.parametrize("y", [24, 25, 60])
def test_the_taller_top_side_counts_from_the_first_spot_with_enough_rows_above(y):
    crop = _tall_without_its_right_side()
    assert layout_score(_put(crop, y - 44), (400, y)) == layout_score(_put(crop, 200), (400, 244)) >= DETECT_THRESHOLD


def test_with_too_few_rows_above_the_taller_top_side_is_not_looked_for():
    crop = _tall_without_its_right_side()
    assert layout_score(_put(crop, 23 - 44), (400, 23)) < MATCH_THRESHOLD


@pytest.mark.parametrize("name", ["panel_58s.jpg", "panel_tall_cursor_2.png"])
def test_the_strip_check_finds_the_strip_two_pixels_off(finder, name):
    frame = _paste(_scene(), name, (380, 290))
    found = finder.find(frame).at
    assert found is not None
    x, y = found
    here = strip_score(frame, (x, y))
    assert strip_score(frame, (x - 2, y - 2)) == here  # the same best spot, reached at the slack's far end
