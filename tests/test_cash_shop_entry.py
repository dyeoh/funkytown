"""Cash shop entry on a slow load, and an abort that looks before it presses keys.

Maple2, 2026-12-12 (and 2026-12-09): the loading screen on the way into the
cash shop stayed black for about 25 s. The bot gave up at 20 s, pressed Esc
and Enter into the loading screen, and the swap stopped with the pets
unequipped and unstored.
"""

import importlib
import re
import time

import cv2
import numpy as np
import pytest
from src.common import config, debug_shots
from src.common.ui_interfaces import DetectionResult

cs = importlib.import_module('src.game.cash_shop')
nm = importlib.import_module('src.modules.notifier')

CLIENT_H, CLIENT_W = 768, 1366
BLACK, SHOP, WORLD = 'black', 'shop', 'world'
BANNER_PICTURE = 'tests/fixtures/cash_shop/black_banner_20261227.png'   # the shop as Maple showed it that night
SHOP_LOADING, DIALOG = 'shop_loading', 'dialog'      # neither the shop's button nor the menu icon shows


class FakeGame:
    """A client that shows a loading screen until LOADS_AT (fake seconds), then the shop or the game world."""

    def __init__(self, monkeypatch, tmp_path, loads_at, then=SHOP, starts=BLACK, image_age=None,
                 ui_after=0.0, sticky=False):
        self.now = 1000.0
        self.loads_at = self.now + loads_at
        self.then = then
        self.starts = starts
        self.ui_at = self.loads_at + ui_after      # the shop's UI shows this long after the loading screen
        self.sticky = sticky                       # a shop that Esc and Enter do not leave
        self.shop_picture = None                   # a real picture of the shop, shown in place of the made one
        self.keys = []
        self.image_time = None if image_age is None else time.perf_counter() - image_age
        monkeypatch.setattr(config, 'capture', self)
        monkeypatch.setattr(time, 'time', lambda: self.now)
        monkeypatch.setattr(time, 'sleep', self._sleep)
        monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path))
        monkeypatch.setattr(nm, '_save_debug_frame', lambda frame, reason: None)
        monkeypatch.setattr(nm, '_freeze_evidence', lambda reason: None)
        monkeypatch.setattr(cs, 'adaptive_sleep', lambda *a, **k: None)
        monkeypatch.setattr(cs.CursorSafety, 'move_cursor_safe', lambda *a, **k: None)
        monkeypatch.setattr(cs, 'release_all_keys', lambda: None)
        monkeypatch.setattr(cs, 'operational_press', lambda key, *a, **k: self._press(key))
        shop = cs.cash_shop
        monkeypatch.setattr(shop, '_match',
                            lambda template, threshold: DetectionResult(self.screen() == SHOP))
        monkeypatch.setattr(shop, '_wait_for_menu_icon', lambda timeout=10: self._wait(WORLD, timeout))
        monkeypatch.setattr(shop, 'is_active', lambda use_cache=True: self.screen() == SHOP)
        monkeypatch.setattr(shop, '_restore_state', lambda: None)
        self.shop = shop

    def _sleep(self, seconds):
        self.now += seconds

    def _press(self, key):
        self.keys.append((key, self.screen()))
        if key == 'enter' and self.screen() == SHOP and not self.sticky:
            self.then = WORLD            # Esc, then Enter: the shop is left

    def _wait(self, screen, timeout):
        deadline = self.now + timeout
        while self.now < deadline:
            if self.screen() == screen:
                return True
            self.now += 0.5
        return False

    def screen(self):
        if self.now < self.loads_at:
            return self.starts
        if self.then == SHOP and self.now < self.ui_at:
            return SHOP_LOADING
        return self.then

    @property
    def frame(self):
        if self.shop_picture is not None and self.screen() in (SHOP, SHOP_LOADING):
            return self.shop_picture
        level = 0 if self.screen() == BLACK else 120
        frame = np.full((CLIENT_H, CLIENT_W, 3), level, np.uint8)
        if level:
            frame[::7, ::5] = 200        # texture: not a flat screen
        return frame


# --------------------------------------------------------------------------
# entry
# --------------------------------------------------------------------------

def test_a_load_of_25_seconds_is_waited_out(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=25)
    assert game.shop._wait_for_transition_in() is True
    assert 'Loading screen ended after 2' in capsys.readouterr().out
    assert game.keys == []


def test_a_shop_whose_banner_is_black_is_entered(monkeypatch, tmp_path, capsys):
    # 2026-12-27, Maple and Maple2: the shop had loaded, its banner was black (36% of the screen),
    # and the wait for "hardly a dark pixel" ran out after 60 s; the midnight swap stopped
    picture = cv2.imread(BANNER_PICTURE)
    assert picture is not None and picture.shape[:2] == (CLIENT_H, CLIENT_W)
    gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
    assert np.count_nonzero(gray < nm.DARK_PIXEL_LEVEL) / gray.size > 0.3        # what the old rule tripped over
    assert nm.is_black_screen(picture, threshold=0.05)                           # the old rule: "still black"
    game = FakeGame(monkeypatch, tmp_path, loads_at=12)
    game.shop_picture = picture
    started = game.now

    assert game.shop._wait_for_transition_in() is True

    assert game.now - started < 12 + 10                                          # not the 60 s limit
    assert 'Loading screen ended after 1' in capsys.readouterr().out
    assert game.keys == []


def test_no_image_is_no_proof_that_the_loading_screen_has_gone(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=10_000)
    monkeypatch.setattr(type(game), 'frame', property(lambda self: None))
    started = game.now

    assert game.shop._wait_loading_screen_over(5.0) is False

    assert game.now - started >= 5.0


def test_the_limit_is_twice_the_slowest_load_seen():
    assert cs.ENTER_BLACK_MAX_S >= 2 * 25


def test_a_screen_that_stays_black_fails_with_evidence(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=10_000, image_age=42.0)
    started = game.now
    assert game.shop._wait_for_transition_in() is False
    assert cs.ENTER_BLACK_MAX_S <= game.now - started < cs.ENTER_BLACK_MAX_S + 5
    out = capsys.readouterr().out
    assert 'Loading screen evidence' in out
    age = float(re.search(r'latest image (\d+\.\d) s old', out).group(1))
    assert 42.0 <= age < 102.0           # 42 s old when the wait began, plus however long the test ran
    assert 'dark share 1.00' in out


def test_evidence_without_a_capture_clock(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=10_000)
    game.shop._log_black_evidence(0.1, 60.0)
    assert 'latest image of unknown age' in capsys.readouterr().out


def test_a_shop_whose_ui_never_shows_fails_with_a_picture(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=12, then=DIALOG)
    started = game.now
    assert game.shop._wait_for_transition_in() is False
    assert game.now - started >= 12 + cs.UI_APPEAR_MIN_S
    names = {p.name.split('_', 2)[2] for p in (tmp_path / 'cashshop').iterdir()}
    assert 'enter_ui_missing.png' in names


def test_a_shop_whose_ui_shows_late_is_entered(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=12, ui_after=20)
    assert game.shop._wait_for_transition_in() is True


def test_no_loading_screen_and_no_shop_is_a_failure(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0, then=WORLD)
    started = game.now
    assert game.shop._wait_for_transition_in() is False
    assert game.now - started < cs.ENTER_BLACK_APPEAR_S + 2


# --------------------------------------------------------------------------
# abort
# --------------------------------------------------------------------------

def test_abort_on_a_load_that_ends_in_the_shop_leaves_it(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=6)
    game.shop._abort('Failed to enter cash shop')
    assert game.keys == [('esc', SHOP), ('enter', SHOP)]      # nothing pressed while it was black
    assert game.screen() == WORLD


def test_abort_on_a_load_that_ends_in_the_game_world_presses_nothing(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=6, then=WORLD)
    game.shop._abort('Failed to enter cash shop')
    assert game.keys == []
    assert 'Back in the game world, no keys sent' in capsys.readouterr().out


def test_abort_on_a_screen_that_stays_black_presses_nothing(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=10_000)
    started = game.now
    game.shop._abort('Failed to enter cash shop')
    assert game.keys == []
    assert cs.ABORT_BLACK_WAIT_S <= game.now - started < cs.ABORT_BLACK_WAIT_S + 2
    assert 'no keys sent' in capsys.readouterr().out


def test_abort_inside_the_shop_leaves_at_once(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0)
    started = game.now
    game.shop._abort('Failed to store items')
    assert game.keys == [('esc', SHOP), ('enter', SHOP)]
    assert game.now - started < 10           # no wait for a loading screen or a menu icon


def test_abort_in_the_game_world_presses_nothing(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0, then=WORLD)
    game.shop._abort('error while unequipping')
    assert game.keys == []


def test_abort_on_an_unknown_screen_tries_the_keys_without_a_long_wait(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0, then=DIALOG)
    started = game.now
    game.shop._abort('Failed to navigate to Cash Storage')
    assert [key for key, _screen in game.keys] == ['esc', 'enter']
    assert game.now - started < cs.ABORT_MENU_LOOK_S + 10    # the menu icon look, then the keys


def test_abort_waits_for_the_ui_of_a_shop_that_loaded_late(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=6, ui_after=12)
    game.shop._abort('Failed to enter cash shop')
    assert game.keys == [('esc', SHOP), ('enter', SHOP)]      # not pressed into the half-loaded shop
    assert game.screen() == WORLD


def test_abort_gives_up_on_a_shop_that_does_not_close(monkeypatch, tmp_path, capsys):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0, sticky=True)
    game.shop._abort('Failed to store items')
    assert [key for key, _screen in game.keys] == ['esc', 'enter'] * 3
    assert 'Still in cash shop after abort attempt 3/3' in capsys.readouterr().out


def test_abort_waits_out_the_loading_screen_on_the_way_out(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0)
    press = game._press

    def press_then_load(key):
        press(key)
        if key == 'enter':                   # leaving shows a loading screen, a slow one
            game.starts, game.loads_at = BLACK, game.now + 9
    monkeypatch.setattr(cs, 'operational_press', lambda key, *a, **k: press_then_load(key))
    game.shop._abort('Failed to store items')
    assert [key for key, _screen in game.keys] == ['esc', 'enter']
    assert game.screen() == WORLD            # the picture after the abort is not of a loading screen


def test_abort_keeps_a_picture_before_and_after(monkeypatch, tmp_path):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0, then=WORLD)
    game.shop._abort('Failed to enter cash shop')
    names = sorted(p.name.split('_', 2)[2] for p in (tmp_path / 'cashshop').iterdir())
    assert names == ['abort_Failed_to_enter_cash_shop.png', 'abort_after.png']


@pytest.mark.parametrize('where', [cs.IN_SHOP, cs.UNKNOWN])
def test_keys_are_for_a_shop_or_an_unknown_screen_only(monkeypatch, tmp_path, where):
    game = FakeGame(monkeypatch, tmp_path, loads_at=0)
    left = []
    monkeypatch.setattr(game.shop, '_where_after_failure', lambda: where)
    monkeypatch.setattr(game.shop, '_leave_with_keys', lambda: left.append(where))
    game.shop._abort('x')
    assert left == [where]
