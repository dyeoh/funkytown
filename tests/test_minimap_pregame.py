"""The minimap is never cached from a login screen; old caches from before that are dropped."""

import json

import pytest
from src.common import config
from src.common.bot_state import BotState
from src.modules import capture, map_cache


@pytest.mark.parametrize('state', sorted(capture.PRE_GAME_STATES, key=lambda s: s.value))
def test_login_screens_are_not_in_game(state_manager, state):
    state_manager.set_state(state)
    assert not capture.in_game()


@pytest.mark.parametrize('state', [BotState.IDLE, BotState.ENABLED, BotState.REVIVING, BotState.CHANGING_CHANNELS])
def test_game_states_are_in_game(state_manager, state):
    state_manager.set_state(state)
    assert capture.in_game()


def test_no_state_manager_is_not_in_game(monkeypatch):
    monkeypatch.setattr(config, 'state_manager', None)
    assert not capture.in_game()


def test_cache_from_the_previous_detector_is_ignored(tmp_path, monkeypatch):
    maps = tmp_path / 'resources' / 'maps'
    maps.mkdir(parents=True)
    (maps / 'pathtocastlegate3.json').write_text(json.dumps({
        'detector_version': 3, 'mm_tl': [3, 3], 'mm_br': [338, 189],
        'window_width': 1366, 'window_height': 768,
    }))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(map_cache.MapCache, 'get_map_name', staticmethod(lambda routine_path=None: 'pathtocastlegate3'))
    assert map_cache.MapCache().load({'width': 1366, 'height': 768}) is None


@pytest.mark.parametrize(('tl', 'br', 'ok'), [
    ((10, 71), (247, 143), True),     # Laboratory minimap
    ((10, 71), (176, 145), True),     # royallib2, the smallest cached
    ((10, 32), (40, 62), False),      # the 30x30 box Maple2 cached after login
    ((3, 3), (338, 50), False),       # too short
    ((10, 71), (378, 147), True),     # Henesys, wider than a quarter of the screen
    ((3, 3), (338, 189), False),      # the login panel
    ((0, 0), (683, 256), False),      # a window covering the corner
    ((481, 123), (605, 250), False),  # scenery Maple cached mid-screen (2026-11-30)
])
def test_plausible_minimap(tl, br, ok):
    assert capture.plausible_minimap(tl, br) is ok


@pytest.mark.parametrize(('state', 'expected'), [
    (BotState.ENABLED, True), (BotState.IDLE, False), (BotState.IN_CASH_SHOP, False), (BotState.LOGIN, False),
])
def test_only_farming_may_cache_the_routines_minimap(state_manager, state, expected):
    state_manager.set_state(state)
    assert capture.farming() is expected


def test_same_box_tolerance():
    assert capture.same_box(((10, 71), (247, 143)), ((11, 72), (249, 141)))
    assert not capture.same_box(((10, 71), (247, 143)), ((10, 71), (247, 150)))
    assert not capture.same_box(None, ((10, 71), (247, 143)))


def _frame_with_boxes(real_closed):
    """Top-left of a client: the 30x30 map emblem, scenery, and the minimap (border open if covered)."""
    import cv2
    import numpy as np
    frame = np.full((256, 683, 3), 40, np.uint8)
    cv2.rectangle(frame, (7, 24), (37, 54), (230, 230, 230), 2)       # map emblem
    cv2.rectangle(frame, (478, 120), (608, 253), (230, 230, 230), 2)  # scenery
    cv2.rectangle(frame, (7, 68), (250, 146), (230, 230, 230), 2)     # minimap
    if not real_closed:
        frame[100:120, 5:12] = 40  # its left border covered for a frame
    return frame


def test_in_game_detection_takes_only_the_docked_minimap():
    found = capture._detect_minimap_bounds(_frame_with_boxes(True), accept=capture.plausible_minimap)
    assert found == ((6, 67), (252, 148))  # outer edge of the 2 px border
    assert capture._detect_minimap_bounds(_frame_with_boxes(False), accept=capture.plausible_minimap) is None
    # without the filter (before login) the largest closed box wins, as before
    assert capture._detect_minimap_bounds(_frame_with_boxes(False))[0] == (477, 119)
