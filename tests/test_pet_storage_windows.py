"""Pet storage needs Dark Sight really cancelled, and nothing over the buff bar when it is read.

Maple2, 2026-12-19: collecting the Union coins found no button, pressed Esc once
and left the Maple Union window open. Its top edge lay over the buff bar, the
Dark Sight icon scored 0.82 against 0.85 and was read as absent, Dark Sight
stayed on, the game ignored the unequip, and the pets were stored still
equipped. The owner: Esc and Enter did not leave the cash shop because the pets
were still equipped when they were stored.
"""

import importlib
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest
from src.common import config, debug_shots, utils, vkeys
from src.game import buff_bar

cs = importlib.import_module('src.game.cash_shop')
gm = importlib.import_module('src.game.game_menu')
sched = importlib.import_module('src.game.scheduler')

FIXTURES = Path(__file__).parent / 'fixtures'
UNION_BAND = FIXTURES / 'pet_storage' / 'buff_bar_union_window_20261219.png'
WORLD = FIXTURES / 'lie_detector' / 'starburst_round.jpg'              # the game world, Maple
MENU = FIXTURES / 'lie_detector' / 'starburst_neg_game_menu.jpg'       # the game MENU open
WINDOW = {'left': 0, 'top': 0, 'width': 1366, 'height': 768}
DARK_SIGHT_SPOT = (1087, 7)       # top-left of the best Dark Sight match in the Union band


def _load(path):
    image = cv2.imread(str(path))
    assert image is not None, path
    return image


def _union_over_world():
    """The game world with the 2026-12-19 band (Union window over the buff bar) on top."""
    frame = _load(WORLD)
    band = _load(UNION_BAND)
    frame[:band.shape[0]] = band
    return frame


@pytest.fixture(autouse=True)
def fresh_gray_cache():
    """utils caches the last frame's grayscale; a test starts without one."""
    utils._gray_cache['last'] = (None, None)


class Screens:
    """A client that shows SCREENS in turn, one Esc moving to the next; fake clock."""

    def __init__(self, monkeypatch, tmp_path, screens):
        self.screens = list(screens)
        self.window = dict(WINDOW)
        self.now = 1000.0
        self.keys = []
        monkeypatch.setattr(config, 'capture', self)
        monkeypatch.setattr(time, 'time', lambda: self.now)
        monkeypatch.setattr(time, 'sleep', self._sleep)
        monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path))
        monkeypatch.setattr(sched.CursorSafety, 'move_cursor_safe', lambda *a, **k: False)
        self.tmp_path = tmp_path

    @property
    def frame(self):
        return self.screens[0]

    def _sleep(self, seconds):
        self.now += seconds

    def press(self, key, *_a, **_k):
        self.keys.append(key)
        if key == 'esc' and len(self.screens) > 1:
            self.screens.pop(0)

    def shots(self, category):
        folder = self.tmp_path / category
        if not folder.exists():
            return []
        return sorted(p.name.split('_', 2)[2] for p in folder.iterdir())


# --------------------------------------------------------------------------
# the reading of 2026-12-19
# --------------------------------------------------------------------------

def test_the_union_window_hides_dark_sight_from_the_buff_bar_check(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    frame = _union_over_world()
    assert buff_bar.find(buff_bar.DARK_SIGHT, frame) is None          # read as absent ...
    score = buff_bar.best_score(buff_bar.DARK_SIGHT, frame)
    assert 0.80 < score < buff_bar.ICON_THRESHOLD                      # ... with the icon there, half covered
    gray = cv2.cvtColor(frame[:160], cv2.COLOR_BGR2GRAY)
    _, _, _, spot = cv2.minMaxLoc(cv2.matchTemplate(gray, buff_bar.DARK_SIGHT, cv2.TM_CCOEFF_NORMED))
    assert spot == DARK_SIGHT_SPOT                                     # where the icon is when it is seen


def test_the_union_window_is_recognised():
    assert sched.UNION_WINDOW_TAB is not None
    for picture, expected in ((_union_over_world(), True), (_load(WORLD), False), (_load(MENU), False)):
        matches = utils.multi_match(picture, sched.UNION_WINDOW_TAB, threshold=sched._TH_UNION_WINDOW)
        assert bool(matches) is expected


# --------------------------------------------------------------------------
# collect_union_coins closes the Union window on every way out
# --------------------------------------------------------------------------

@pytest.fixture
def union(monkeypatch):
    monkeypatch.setattr(gm.game_menu, 'click_maple_union', lambda: True)
    monkeypatch.setattr(sched, 'operational_click', lambda *a, **k: None)
    return sched.dailies


def test_no_coins_button_still_closes_the_union_window(monkeypatch, tmp_path, union):
    # the first Esc goes to another window (the scheduler that did not close), the second closes Union
    game = Screens(monkeypatch, tmp_path, [_union_over_world(), _union_over_world(), _load(WORLD)])
    monkeypatch.setattr(sched, 'operational_press', game.press)
    union.collect_union_coins()
    assert game.keys == ['esc', 'esc']
    assert len(game.screens) == 1                                      # the game world, window gone


def test_no_esc_once_the_union_window_is_gone(monkeypatch, tmp_path, union):
    game = Screens(monkeypatch, tmp_path, [_union_over_world(), _load(WORLD), _load(MENU)])
    monkeypatch.setattr(sched, 'operational_press', game.press)
    union.collect_union_coins()
    assert game.keys == ['esc']                                        # one more would open the game MENU


def test_a_union_window_that_stays_open_is_reported(monkeypatch, tmp_path, union, capsys):
    game = Screens(monkeypatch, tmp_path, [_union_over_world()])
    monkeypatch.setattr(sched, 'operational_press', game.press)
    union.collect_union_coins()
    assert game.keys == ['esc'] * (1 + sched.UNION_CLOSE_PRESSES)      # bounded
    assert 'Maple Union window is still open' in capsys.readouterr().out
    assert game.shots('dailies') == ['union_window_open.png']


def test_collected_coins_close_the_union_window_too(monkeypatch, tmp_path, union):
    # Enter, Enter, Esc after the coins; that Esc answers a dialog, one more closes the window
    game = Screens(monkeypatch, tmp_path, [_union_over_world(), _union_over_world(), _load(WORLD)])
    monkeypatch.setattr(sched, 'operational_press', game.press)
    monkeypatch.setattr(union, '_find_with_retries', lambda template, **k: (700, 400))
    union.collect_union_coins()
    assert game.keys == ['enter', 'enter', 'esc', 'esc']
    assert len(game.screens) == 1


# --------------------------------------------------------------------------
# pet storage: windows closed before the buff bar is read
# --------------------------------------------------------------------------

@pytest.fixture
def menu_game(monkeypatch, tmp_path):
    """The game menu controller on a Screens client: Esc closes a window, or opens the MENU."""
    monkeypatch.setattr(gm, '_MENU_OPEN_TIMEOUT', 0.01)
    monkeypatch.setattr(gm, 'adaptive_sleep', lambda *a, **k: None)
    monkeypatch.setattr(gm, 'release_all_keys', lambda: None)
    monkeypatch.setattr(gm.CursorSafety, 'move_cursor_safe', lambda *a, **k: False)
    monkeypatch.setattr(config, 'state_manager', SimpleNamespace(state=cs.BotState.IDLE))

    def build(screens):
        game = Screens(monkeypatch, tmp_path, screens)
        # Faked below press() and operational_press(), so the real rule stays in force:
        # press() sends nothing unless the bot is enabled, and here it is idle.
        monkeypatch.setattr(vkeys, '_press_core', lambda key, n, *_a: [game.press(key) for _ in range(n)])
        return game
    return build


def test_leftover_windows_are_closed_through_the_game_menu(menu_game):
    game = menu_game([_union_over_world(), _load(MENU), _load(WORLD)])
    assert cs.cash_shop._close_leftover_windows() is True
    # Union closed, MENU opened (so nothing else is open), MENU closed
    assert game.keys == ['esc', 'esc']
    assert len(game.screens) == 1


def test_the_menu_is_closed_while_the_bot_is_idle(menu_game):
    # Both VMs, 2026-12-20: the midnight swap runs with the bot idle, the Esc that closes
    # the MENU went through press(), which sends nothing then, and the swap stopped at
    # "Store pets" with the MENU open.
    assert config.state_manager.state is cs.BotState.IDLE
    game = menu_game([_load(MENU), _load(WORLD)])
    assert gm.game_menu.close(timeout=cs.MENU_CLOSE_TIMEOUT_S, max_attempts=cs.MENU_CLOSE_ATTEMPTS) is True
    assert game.keys == ['esc']
    assert len(game.screens) == 1


def test_a_plain_press_sends_nothing_while_the_bot_is_idle(menu_game):
    # The rule the fault ran into, kept visible: a controller used outside farming needs operational_press.
    game = menu_game([_load(MENU), _load(WORLD)])
    vkeys.press('esc', 1, down_time=0.5)
    assert game.keys == []
    vkeys.operational_press('esc', 1, down_time=0.5)
    assert game.keys == ['esc']


def test_windows_that_will_not_close_are_reported(menu_game, capsys):
    game = menu_game([_union_over_world()])
    assert cs.cash_shop._close_leftover_windows() is False
    assert len(game.keys) <= 5                          # bounded
    assert 'windows may still be open' in capsys.readouterr().out


# --------------------------------------------------------------------------
# pet storage: the order of the steps, and the equipped-pet dialog
# --------------------------------------------------------------------------

class Steps:
    """Pet storage with every step faked and recorded."""

    def __init__(self, monkeypatch, windows_closed=True, dark_sight_off=True, stores=(True,)):
        self.done = []
        self.stores = list(stores)
        shop = cs.cash_shop
        monkeypatch.setattr(config, 'state_manager', SimpleNamespace(set_state=lambda state: None))
        monkeypatch.setattr(shop, '_check_state', lambda: True)
        monkeypatch.setattr(shop, '_close_leftover_windows', lambda: self._step('windows', windows_closed))
        monkeypatch.setattr(cs.buff_bar, 'cancel',
                            lambda template, label: self._step('dark sight', dark_sight_off))
        monkeypatch.setattr(shop, '_unequip_pets', lambda: self._step('unequip', None))
        monkeypatch.setattr(shop, '_enter_cash_shop', lambda: self._step('enter', True))
        monkeypatch.setattr(shop, '_navigate_to_cash_storage', lambda: self._step('storage tab', True))
        monkeypatch.setattr(shop, '_store_items_in_cash_storage',
                            lambda: self._step('store', self.stores.pop(0)))
        monkeypatch.setattr(shop, '_exit_cash_shop', lambda: self._step('exit', True))
        monkeypatch.setattr(shop, '_abort', lambda reason: self.done.append(f'abort: {reason}'))
        monkeypatch.setattr(shop, '_restore_state', lambda: None)
        self.shop = shop

    def _step(self, name, result):
        self.done.append(name)
        return result


ROUND = ['windows', 'dark sight', 'unequip', 'enter', 'storage tab', 'store', 'exit']


def test_windows_are_closed_before_dark_sight_is_read(monkeypatch):
    steps = Steps(monkeypatch)
    assert steps.shop.store_pets() is True
    assert steps.done == ROUND


def test_no_dark_sight_reading_when_windows_may_still_be_open(monkeypatch, capsys):
    steps = Steps(monkeypatch, windows_closed=False)
    assert steps.shop.store_pets() is False
    assert steps.done == ['windows']                   # no reading, and no abort keys in the game world
    assert 'windows may be open over the buff bar' in capsys.readouterr().out


def test_no_shop_while_dark_sight_stays_on(monkeypatch, capsys):
    steps = Steps(monkeypatch, dark_sight_off=False)
    assert steps.shop.store_pets() is False
    assert steps.done == ['windows', 'dark sight']     # no unequip that the game would ignore, no shop
    assert 'Dark Sight is still on, the pets cannot be unequipped' in capsys.readouterr().out


def test_equipped_pets_send_the_sequence_back_out_for_one_more_unequip(monkeypatch):
    steps = Steps(monkeypatch, stores=(cs.PETS_EQUIPPED, True))
    assert steps.shop.store_pets() is True
    assert steps.done == ROUND + ROUND


def test_pets_equipped_twice_end_the_sequence_as_a_failure(monkeypatch, capsys):
    steps = Steps(monkeypatch, stores=(cs.PETS_EQUIPPED, cs.PETS_EQUIPPED))
    assert steps.shop.store_pets() is False
    assert steps.done == ROUND + ROUND[:-1] + ['abort: Pets could not be unequipped']
    assert 'Pets are still equipped after 2 attempts' in capsys.readouterr().out
