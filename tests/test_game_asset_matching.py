"""4-channel game sprites (assets/game) match on their alpha mask only."""

import cv2
import numpy as np
from src.common import utils
from src.common.templates import load_game_asset


def _sprite():
    """A tab: dark plate with white text, transparent corners (like the WZ tabs)."""
    bgra = np.full((12, 30, 4), (60, 60, 60, 255), np.uint8)
    cv2.putText(bgra, 'Pet', (2, 10), cv2.FONT_HERSHEY_PLAIN, 0.8, (255, 255, 255, 255), 1)
    for y, x in ((0, 0), (0, 29), (11, 0), (11, 29)):
        bgra[y, x, 3] = 0
    return bgra


def test_sprite_matches_over_any_background():
    sprite = _sprite()
    rng = np.random.default_rng(0)
    frame = rng.integers(0, 120, (100, 200, 3), dtype=np.uint8)  # busy game scene
    ys, xs = np.nonzero(sprite[:, :, 3])
    frame[40 + ys, 70 + xs] = sprite[ys, xs, :3]  # transparent corners keep the scene
    matches = utils._multi_match_scored(frame, sprite, threshold=0.9, scale=False)
    assert matches
    x, y, _score = matches[0]
    assert abs(x - (70 + 15)) <= 1 and abs(y - (40 + 6)) <= 1


def test_flat_frame_gives_no_match_not_nan():
    assert utils._multi_match_scored(np.zeros((50, 80, 3), np.uint8), _sprite(), 0.5, scale=False) == []


def test_a_new_frame_never_gets_the_gray_of_a_freed_one():
    # each frame is freed before the next is made, so the next one often gets its id
    for level in range(50):
        frame = np.full((50, 80, 3), level, np.uint8)
        assert utils.get_gray_frame(frame)[0, 0] == level
        del frame


def test_the_same_frame_is_converted_once():
    frame = np.zeros((50, 80, 3), np.uint8)
    assert utils.get_gray_frame(frame) is utils.get_gray_frame(frame)


def test_cash_shop_sprites_load_with_alpha():
    for asset_id in ('ui.cash_shop.pet_unselected', 'ui.cash_shop.inventory_cash_tab'):
        sprite = load_game_asset(asset_id)
        assert sprite is not None and sprite.shape[2] == 4
