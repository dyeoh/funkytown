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
])
def test_plausible_minimap(tl, br, ok):
    assert capture.plausible_minimap(tl, br) is ok


@pytest.mark.parametrize(('state', 'expected'), [
    (BotState.ENABLED, True), (BotState.IDLE, False), (BotState.IN_CASH_SHOP, False), (BotState.LOGIN, False),
])
def test_only_farming_may_cache_the_routines_minimap(state_manager, state, expected):
    state_manager.set_state(state)
    assert capture.farming() is expected
