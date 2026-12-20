"""The pass notice: known by its text line, the OK button found under it or taken from it, on recorded notices.

The pictures come from the asset registry, as the bot's do: the text line (a pinned screenshot
template) and the game's OK button sprites.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.lie_detector.pass_notice import (
    OK_SIZE_WITHOUT_SPRITES,
    PASSED_OK_THRESHOLD,
    PASSED_TEXT_OFFSET,
    OkButton,
    PassNotice,
)
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
NOTICE_AT = (470, 290)  # where the recorded notice was cut from the 1366x768 client
OK_CENTRE = (683, 427)


@pytest.fixture(scope="module")
def pictures():
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file("ui/dialog/lie_detector_passed_text.png")
    assert entry is not None
    text = registry.load(entry.id, decode=Decode.COLOUR)
    sprites = [registry.load("ui.macro.btok_normal"), registry.load("ui.macro.btok_mouseover")]
    return text, sprites


@pytest.fixture(scope="module")
def notice(pictures) -> PassNotice:
    text, sprites = pictures
    return PassNotice(text, sprites)


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _with(name="passed_notice_real.png", at=NOTICE_AT, frame=None):
    frame = _scene() if frame is None else frame
    crop = cv2.imread(str(FIX / name))
    assert crop is not None
    x, y = at
    frame[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return frame


def _near(point, expected=OK_CENTRE, slack=2):
    return point is not None and abs(point[0] - expected[0]) <= slack and abs(point[1] - expected[1]) <= slack


def test_the_sprites_are_kept_as_bgr_and_a_three_channel_mask(notice, pictures):
    _text, sprites = pictures
    assert len(notice.ok_sprites) == len(sprites) == 2
    for kept, sprite in zip(notice.ok_sprites, sprites, strict=True):
        assert kept.bgr.shape == (*sprite.shape[:2], 3)
        assert kept.bgr.flags["C_CONTIGUOUS"]
        assert np.array_equal(kept.mask[..., 2], sprite[..., 3])
    assert notice.ok_size == max((s.shape[1], s.shape[0]) for s in sprites)


@pytest.mark.parametrize("name", ["passed_notice_real.png", "passed_notice_cursor_on_ok.png"])
def test_the_recorded_notice_is_found_at_its_ok_button(notice, name):
    # cursor_on_ok: Maple 2026-12-14 05:24, the cursor on the OK button's corner; the button matched at
    # 0.974, under the 0.98 it then needed, and a passed round was counted as failed
    assert _near(notice.find(_with(name)))


def test_the_minigames_notice_is_found_in_the_whole_frame_and_in_the_middle(notice):
    frame = _with("passed_notice_violetta.png", (480, 320))
    whole = notice.find(frame)
    assert _near(whole)
    assert notice.find(frame, (341, 192, 1024, 576)) == whole


@pytest.mark.parametrize("dx", range(-20, 90, 20))
@pytest.mark.parametrize("dy", range(-20, 30, 12))
def test_the_notice_is_found_whatever_lies_on_its_ok_button(notice, dx, dy):
    frame = _with()
    frame[414 + dy : 414 + dy + 32, 642 + dx : 642 + dx + 32] = 255  # something opaque, cursor-sized
    assert _near(notice.find(frame), slack=3)


def test_a_cursor_across_the_button_makes_the_text_line_place_it(notice):
    frame = _with()
    frame[405:450, 630:740] = 255  # the whole button hidden
    assert notice.ok_button_at(frame, (612, 384, 755, 470)) is None
    text = notice.passed_text_at(frame)
    assert text is not None
    width, height = notice.ok_size
    expected = (text[0] - PASSED_TEXT_OFFSET[0] + width // 2, text[1] - PASSED_TEXT_OFFSET[1] + height // 2)
    assert notice.find(frame) == expected
    assert _near(expected, slack=3)


def test_another_dialogs_ok_button_under_the_notice_is_not_taken(notice):
    frame = _with()
    other = notice.ok_sprites[0].bgr
    frame[452 : 452 + other.shape[0], 595 : 595 + other.shape[1]] = other  # the resurrect dialog's OK
    assert _near(notice.find(frame))


def test_the_same_popup_without_the_passed_line_is_not_a_pass(notice):
    crop = cv2.imread(str(FIX / "passed_notice_real.png"))
    assert crop is not None
    crop[20:75, :] = crop[20:21, :]  # the message rows blanked to the header's colour
    frame = _scene()
    frame[290 : 290 + crop.shape[0], 470 : 470 + crop.shape[1]] = crop
    assert notice.find(frame) is None


def test_the_room_of_truth_and_a_busy_scene_are_not_a_pass(notice):
    frame = np.zeros((768, 1366, 3), np.uint8)
    jail = cv2.imread(str(FIX / "room_of_truth.jpg"))
    assert jail is not None
    frame[80 : 80 + jail.shape[0], 380 : 380 + jail.shape[1]] = jail
    assert notice.find(frame) is None
    assert notice.find(_scene(1)) is None


def test_a_region_counts_only_a_notice_whose_button_lies_in_it(notice):
    frame = _with()
    assert notice.find(frame, (0, 0, 400, 300)) is None
    assert notice.find(frame, (0, 0, 10, 10)) is None  # smaller than the button
    assert _near(notice.find(frame, (600, 380, 780, 480)))
    assert notice.find(frame, (660, 420, 700, 440)) is None  # the button runs over the region's sides
    assert _near(notice.find(frame, (-50, -50, 2000, 2000)))


def test_the_text_line_is_looked_for_where_a_button_in_the_region_would_put_it(notice):
    frame = _with()
    whole = notice.passed_text_at(frame)
    assert whole is not None
    assert notice.passed_text_at(frame, (600, 380, 780, 480)) == whole
    assert notice.passed_text_at(frame, (0, 0, 10, 10)) is None
    assert notice.passed_text_at(frame, (1300, 700, 1366, 768)) is None


def test_the_check_before_a_click_holds_while_the_notice_is_up(notice):
    frame = _with()
    assert notice.shows_at(frame, OK_CENTRE) is True
    assert notice.shows_at(_scene(), OK_CENTRE) is False
    assert notice.shows_at(frame, (OK_CENTRE[0], OK_CENTRE[1] + 150)) is False
    frame[OK_CENTRE[1] : OK_CENTRE[1] + 30, OK_CENTRE[0] : OK_CENTRE[0] + 24] = 255  # the hand cursor on the button
    assert notice.shows_at(frame, OK_CENTRE) is True
    assert notice.passed_text_above(frame, (OK_CENTRE[0] - 41, OK_CENTRE[1] - 13)) is True
    assert notice.passed_text_above(frame, (5, 5)) is False  # its line would lie above the frame


def test_the_ok_sprite_alone_is_found_above_its_threshold_only(notice):
    frame = _with()
    button = notice.ok_button_at(frame)
    assert isinstance(button, OkButton)
    assert _near((button.at[0] + button.size[0] // 2, button.at[1] + button.size[1] // 2))
    assert notice.ok_button_at(np.full((768, 1366, 3), 128, np.uint8)) is None  # flat grey: no match, no NaN
    assert notice.ok_button_at(frame, (0, 0, 20, 20)) is None  # a region smaller than every sprite
    assert PASSED_OK_THRESHOLD < 1.0


def test_without_ok_sprites_the_button_is_taken_from_the_text_line(pictures):
    text, _sprites = pictures
    notice = PassNotice(text, [])
    assert notice.ok_size == OK_SIZE_WITHOUT_SPRITES
    point = notice.find(_with())
    assert _near(point, slack=4)
    assert notice.ok_button_at(_with()) is None
    # legacy kept: with no sprite there is no button size to place the line by, so the check before a click
    # never holds (docs/port-backlog.md, found while porting)
    assert notice.shows_at(_with(), OK_CENTRE) is False


def test_without_the_text_picture_there_is_never_a_notice(pictures):
    _text, sprites = pictures
    notice = PassNotice(None, sprites)
    frame = _with()
    assert notice.find(frame) is None
    assert notice.passed_text_at(frame) is None
    assert notice.shows_at(frame, OK_CENTRE) is False
    assert notice.passed_text_above(frame, (642, 414)) is False
    assert notice.ok_button_at(frame) is not None  # the button alone still matches; it decides nothing


# --- cases added after breaking the code (a change each of these catches survived the tests above) ---


def test_a_black_area_is_no_ok_button(notice):
    """Correlation with a black patch divides by nothing: those places count as no match, not as the best."""
    assert notice.ok_button_at(np.zeros((768, 1366, 3), np.uint8)) is None
    frame = _with()
    frame[600:700, 100:250] = 0
    frame[600:700, 250:400] = 200  # beside a bright patch the correlation is infinite: still no match
    assert notice.ok_button_at(frame, (100, 600, 400, 700)) is None


def test_a_region_exactly_the_buttons_size_holds_it(notice):
    frame = _with()
    button = notice.ok_button_at(frame)
    assert button is not None
    (x, y), (w, h) = button
    assert _near(notice.find(frame, (x, y, x + w, y + h)))
    assert notice.find(frame, (x + 1, y, x + w, y + h)) is None
    assert notice.find(frame, (x, y, x + w - 1, y + h)) is None
    assert notice.find(frame, (x, y + 1, x + w, y + h)) is None
    assert notice.find(frame, (x, y, x + w, y + h - 1)) is None


def test_the_text_line_is_looked_for_with_slack_past_the_regions_right_side(notice):
    frame = _with()
    button = notice.ok_button_at(frame)
    assert button is not None
    (x, y), (w, h) = button
    assert notice.passed_text_at(frame, (x, y, x + w - 10, y + h)) == notice.passed_text_at(frame)


def test_half_of_the_passed_line_is_not_the_line(notice):
    frame = _with()
    text = notice.passed_text_at(frame)
    assert text is not None
    assert notice.passed_text is not None
    th, tw = notice.passed_text.shape[:2]
    frame[text[1] : text[1] + th, text[0] + tw // 2 : text[0] + tw] = frame[text[1] - 2, text[0] - 2]
    assert notice.passed_text_at(frame) is None
    assert notice.find(frame) is None
    assert notice.shows_at(frame, OK_CENTRE) is False
