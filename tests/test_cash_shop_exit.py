"""Leaving the cash shop from the Cash Storage tab: an exit is believed only when it is seen.

Maple2, 2026-12-19: after storing the pets the bot pressed Esc and Enter, saw no
loading screen, and took the missing Cash Storage button for "back in the game
world". The game was still in the shop, on the Cash Storage tab, where that
button is drawn in its selected look and no longer matches (0.54 against 0.85).
The pet storage reported success, the character swap after it failed three
times, and the bot sat idle for 30 minutes.
"""

import importlib
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest
from src.common import config, debug_shots, utils

cs = importlib.import_module('src.game.cash_shop')

FIXTURES = Path(__file__).parent / 'fixtures'
STORAGE_TAB = FIXTURES / 'pet_storage' / 'storage_tab_after_failed_exit_20261219.png'
GAME_WORLD = FIXTURES / 'lie_detector' / 'starburst_round.jpg'     # Maple, in the game world
WINDOW = {'left': 0, 'top': 0, 'width': 1366, 'height': 768}


@pytest.fixture(autouse=True)
def fresh_gray_cache():
    """utils caches the last frame's grayscale; a test starts without one."""
    utils._gray_cache['last'] = (None, None)


class StillScreen:
    """A client that shows one picture whatever is pressed, on a fake clock."""

    def __init__(self, monkeypatch, tmp_path, picture):
        self.frame = cv2.imread(str(picture))
        assert self.frame is not None, picture
        self.window = dict(WINDOW)
        self.now = 1000.0
        self.keys = []
        monkeypatch.setattr(config, 'capture', self)
        monkeypatch.setattr(time, 'time', lambda: self.now)
        monkeypatch.setattr(time, 'sleep', self._sleep)
        monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path))
        monkeypatch.setattr(cs, 'adaptive_sleep', lambda *a, **k: None)
        monkeypatch.setattr(cs.CursorSafety, 'move_cursor_safe', lambda *a, **k: False)
        monkeypatch.setattr(cs, 'release_all_keys', lambda: None)
        monkeypatch.setattr(cs, 'operational_press', lambda key, *a, **k: self.keys.append(key))
        self.shots = tmp_path / 'cashshop'
        self.shop = cs.cash_shop

    def _sleep(self, seconds):
        self.now += seconds

    def shot_names(self):
        if not self.shots.exists():
            return []
        return sorted(p.name.split('_', 2)[2] for p in self.shots.iterdir())


@pytest.fixture
def storage_tab(monkeypatch, tmp_path):
    return StillScreen(monkeypatch, tmp_path, STORAGE_TAB)


@pytest.fixture
def game_world(monkeypatch, tmp_path):
    return StillScreen(monkeypatch, tmp_path, GAME_WORLD)


# --------------------------------------------------------------------------
# the capture of 2026-12-19
# --------------------------------------------------------------------------

def test_storage_tab_without_a_loading_screen_is_not_an_exit(storage_tab):
    assert storage_tab.shop._wait_for_transition_out() is False


def test_storage_tab_reads_as_in_the_shop(storage_tab):
    assert storage_tab.shop._detect().found is True
    assert storage_tab.shop._where_after_failure() == cs.IN_SHOP


def test_an_exit_that_does_not_leave_is_retried_with_a_picture_then_fails(storage_tab):
    assert storage_tab.shop._exit_cash_shop() is False
    assert storage_tab.keys == ['esc', 'enter', 'esc', 'enter']
    assert storage_tab.shot_names() == ['exit_not_left.png']


def test_pet_storage_left_in_the_shop_is_not_a_success(storage_tab, monkeypatch):
    shop = storage_tab.shop
    aborts = []
    monkeypatch.setattr(config, 'state_manager', SimpleNamespace(set_state=lambda state: None))
    monkeypatch.setattr(shop, '_check_state', lambda: True)
    monkeypatch.setattr(shop, '_close_leftover_windows', lambda: True)
    monkeypatch.setattr(cs.buff_bar, 'cancel', lambda template, label: True)
    monkeypatch.setattr(shop, '_unequip_pets', lambda: None)
    monkeypatch.setattr(shop, '_enter_cash_shop', lambda: True)
    monkeypatch.setattr(shop, '_navigate_to_cash_storage', lambda: True)
    monkeypatch.setattr(shop, '_store_items_in_cash_storage', lambda: True)
    monkeypatch.setattr(shop, '_abort', aborts.append)
    monkeypatch.setattr(shop, '_restore_state', lambda: None)
    assert shop.store_pets() is False
    assert aborts == ['Failed to exit cash shop']


def test_abort_on_the_storage_tab_keeps_pressing_until_it_gives_up(storage_tab, capsys):
    storage_tab.shop._leave_with_keys()
    assert storage_tab.keys == ['esc', 'enter'] * 3
    assert 'Still in cash shop after abort attempt 3/3' in capsys.readouterr().out


# --------------------------------------------------------------------------
# the game world still reads as the game world
# --------------------------------------------------------------------------

def test_game_world_without_a_loading_screen_is_an_exit(game_world):
    assert game_world.shop._wait_for_transition_out() is True


def test_game_world_reads_as_out_of_the_shop(game_world):
    assert game_world.shop._detect().found is False
    assert game_world.shop._where_after_failure() == cs.GAME_WORLD


def test_an_exit_seen_at_once_is_not_retried(game_world):
    assert game_world.shop._exit_cash_shop() is True
    assert game_world.keys == ['esc', 'enter']
    assert game_world.shot_names() == []
