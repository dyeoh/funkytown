"""Travel to the farming map and the one way to start farming, against a simulated game on a fake clock.

Maple 2026-12-16 19:08: the game ignored the bookmark's double click or Enter, the bot closed the World Map,
called the town "Map loaded" and farmed in Henesys until it was stopped.
"""

import importlib
import json
import re
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.common import config
from src.common.bot_state import BotState, BotStateManager

wm = importlib.import_module('src.game.world_map')
location = importlib.import_module('src.game.location')
fs = importlib.import_module('src.modules.farm_start')
ardent_mod = importlib.import_module('src.game.ardent')
listener_mod = importlib.import_module('src.modules.listener')
Location = location.Location


class Game:
    """Town, World Map and a travel that takes time. ``ignores``: how many confirmed travels the game drops."""

    def __init__(self, monkeypatch, ignores=0, travel_s=2.5, map_closes_s=0.3, opens=True, black=True):
        self.now, self.ignores, self.travel_s, self.map_closes_s = 0.0, ignores, travel_s, map_closes_s
        self.opens, self.black = opens, black
        self.map_open, self.closing_at, self.arrive_at, self.in_town = False, None, None, True
        self.travels, self.keys, self.game_menu_opened, self.stop_key_from = 0, [], 0, None
        self.alerts, self.farmed_in_town = [], False
        self.on_farm, self.login_screen_from = None, None
        self.manager = BotStateManager()
        self.manager._state = BotState.IDLE
        self.manager.add_listener(self._state_changed)
        clock = types.SimpleNamespace(perf_counter=lambda: self.now, time=lambda: self.now, sleep=self.sleep,
                                      strftime=lambda f: '2026-12-16 19:08:00')
        for module in (wm, location, fs):
            monkeypatch.setattr(module, 'time', clock)
        game = self

        class _Capture:
            window = {'left': 0, 'top': 0}
            calibrated = True

            @property
            def frame(self):
                return object()       # every look is a new picture

            @staticmethod
            def minimap_is_saved_one():
                return game.on_farm if game.on_farm is not None else not game.in_town

        monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
        monkeypatch.setattr(config, 'state_manager', self.manager, raising=False)
        monkeypatch.setattr(config, 'gui', None, raising=False)
        monkeypatch.setattr(config, 'bot', None, raising=False)
        monkeypatch.setattr(config, 'listener', types.SimpleNamespace(config={'Start/stop': 'f10'}), raising=False)
        monkeypatch.setattr(config, 'notifier', types.SimpleNamespace(
            relogin_if_disconnected=self.relogin,
            warn_travel_failed=lambda label, minutes: self.alerts.append('warn'),
            alert_travel_failed=lambda label: self.alerts.append('alert')), raising=False)
        monkeypatch.setattr(location, 'look', lambda frame: self.look())
        monkeypatch.setattr(location.CursorSafety, 'move_cursor_safe', staticmethod(lambda *a, **kw: False))
        self.world_map = wm.world_map
        monkeypatch.setattr(self.world_map, '_open_bookmark_tab', self.open_map)
        monkeypatch.setattr(self.world_map, 'detect_template',
                            lambda *a, **kw: types.SimpleNamespace(found=self.map_open, position=(400, 200)))
        monkeypatch.setattr(self.world_map, '_is_bookmark_icon_visible', self.map_visible)
        monkeypatch.setattr(wm, 'interception', types.SimpleNamespace(move_to=lambda p: None, left_click=lambda n: None))
        monkeypatch.setattr(wm.utils, 'scale_offset', lambda x, y: (x, y))
        monkeypatch.setattr(fs.utils, 'print_state', lambda: None)
        monkeypatch.setattr(fs, 'winsound', types.SimpleNamespace(Beep=lambda *a: None))
        for module in (wm, fs):
            monkeypatch.setattr(module, 'operational_press', self.press)
            monkeypatch.setattr(module, 'release_all_keys', lambda: None)
        monkeypatch.setattr(fs.key_state, 'is_pressed',
                            lambda key: self.stop_key_from is not None and 0 <= self.now - self.stop_key_from < 0.4)
        monkeypatch.setattr(wm.debug_shots, 'save', lambda category, name, frame, quiet: self.alerts.append(name))
        self.trip = fs.FarmStart()

    def _state_changed(self, state):
        if state is BotState.ENABLED and (self.in_town or self.look() is Location.LOADING):
            self.farmed_in_town = True

    def relogin(self):
        if self.login_screen_from is None or self.now < self.login_screen_from:
            return False
        self.manager.set_state(BotState.LOGIN)
        return True

    def sleep(self, seconds):
        self.now += seconds
        pressed = self.stop_key_from is not None and self.now - seconds <= self.stop_key_from <= self.now
        if pressed and self.trip.active:
            self.trip._cancel.set()      # the hotkey thread, which looks at the key all the time
        if self.closing_at is not None and self.now >= self.closing_at:
            self.map_open, self.closing_at = False, None
        if self.arrive_at is not None and self.now >= self.arrive_at:
            self.in_town, self.arrive_at = False, None

    def look(self):
        if self.arrive_at is not None and self.black and self.arrive_at - self.now < self.travel_s / 2:
            return Location.LOADING
        if self.in_town:
            return Location.TOWN
        return Location.AWAY

    def open_map(self):
        self.sleep(3.0)
        self.map_open = self.opens
        return self.opens

    def map_visible(self):
        self.sleep(0.3)
        return self.map_open

    def press(self, key, *_a, **_kw):
        self.keys.append(key)
        if key == 'enter':
            assert self.map_open
            if self.ignores:
                self.ignores -= 1
                return
            self.travels += 1
            self.closing_at, self.arrive_at = self.now + self.map_closes_s, self.now + self.travel_s
        elif self.map_open:
            self.map_open = False
        elif self.opens:
            self.game_menu_opened += 1


@pytest.fixture(autouse=True)
def log_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(fs.debug_shots, 'DEBUG_ROOT', str(tmp_path))
    return tmp_path


def _trips(folder):
    return [json.loads(line) for line in (folder / 'travel' / 'trips.jsonl').read_text().splitlines()]


@pytest.mark.parametrize('travel_s', [0.4, 2.5, 7.0, 15.0])
@pytest.mark.parametrize('black', [True, False])
def test_a_trip_that_works_is_made_once_however_slow(monkeypatch, travel_s, black, log_folder):
    if not black and travel_s > 8:
        pytest.skip('a town that shows for 15 s without a loading screen is a failed trip')
    game = Game(monkeypatch, travel_s=travel_s, black=black)
    assert game.trip.resume_farming('Start') is True
    assert game.travels == 1 and game.keys == ['enter'] and game.game_menu_opened == 0
    assert game.manager.state is BotState.ENABLED and not game.farmed_in_town and game.alerts == []
    assert [(t['arrived'], t['outcome'], t['label']) for t in _trips(log_folder)] == [(True, 'arrived', 'Start')]


@pytest.mark.parametrize('ignores', [1, 2])
def test_an_ignored_enter_is_repeated_in_the_open_map(monkeypatch, ignores):
    game = Game(monkeypatch, ignores=ignores)
    assert game.trip.resume_farming('Start') is True
    assert game.keys == ['enter'] * (ignores + 1)         # no ESC: the map never had to be closed
    assert game.travels == 1 and not game.farmed_in_town


def test_a_map_that_closes_late_is_not_clicked_again(monkeypatch):
    game = Game(monkeypatch, map_closes_s=3.0, travel_s=5.0)
    assert game.trip.resume_farming('Start') is True
    assert game.travels == 1 and game.keys == ['enter']


def test_the_second_trip_follows_when_the_first_is_ignored_throughout(monkeypatch, log_folder):
    game = Game(monkeypatch, ignores=3)
    assert game.trip.resume_farming('Start') is True
    assert game.keys == ['enter'] * 3 + ['escape'] + ['enter'] and game.game_menu_opened == 0
    assert [t['outcome'] for t in _trips(log_folder)] == ['travel ignored by the game', 'arrived']
    assert {'1_before_enter', '2_map_still_open', '3_end'} <= set(game.alerts)     # pictures of the failed one


def test_a_game_that_never_travels_is_never_farmed_in_town(monkeypatch, log_folder):
    game = Game(monkeypatch, ignores=10 ** 6)
    assert game.trip.resume_farming('Start') is False
    assert game.manager.state is BotState.IDLE and not game.farmed_in_town and game.game_menu_opened == 0
    assert game.alerts.count('warn') == 1 and game.alerts[-1] == 'alert'
    assert len(_trips(log_folder)) == 3 * 13              # at once, then every 5 minutes for an hour
    assert 3600 < game.now < 3600 * 2


def test_a_lag_at_night_costs_minutes_not_the_night(monkeypatch):
    game = Game(monkeypatch, ignores=3 * 3 + 2)           # the first three trips fail altogether
    assert game.trip.resume_farming('Start') is True
    assert 'alert' not in game.alerts and 300 < game.now < 600


def test_esc_clears_the_way_only_when_no_travel_can_be_under_way(monkeypatch):
    game = Game(monkeypatch, opens=False)
    monkeypatch.setattr(fs, 'NIGHT_FOR_S', 0.0)
    assert game.trip.resume_farming('Start') is False
    assert game.keys == ['esc'] * fs.TRIES and game.travels == 0


@pytest.mark.parametrize('press_at', [1.0, 4.0, 6.5, 200.0])
def test_the_start_stop_key_ends_a_trip_or_the_wait_after_it(monkeypatch, press_at):
    game = Game(monkeypatch, ignores=10 ** 6)
    game.stop_key_from = press_at
    assert game.trip.resume_farming('Start') is False
    assert game.manager.state is BotState.IDLE and 'alert' not in game.alerts
    assert game.now < press_at + 6.0 and not game.trip.active
    assert game.trip.cancel() is True                     # the same press, seen by the hotkeys, does not start the bot
    game.sleep(2.0)
    assert game.trip.cancel() is False                    # the next one does


def test_the_client_closing_ends_the_wait(monkeypatch):
    game = Game(monkeypatch, ignores=10 ** 6)
    sleep = game.sleep

    def closing(seconds):
        sleep(seconds)
        if game.now > 400 and game.manager.state is BotState.IDLE:
            game.manager.set_state(BotState.CLIENT_CLOSED)
    fs.time.sleep = closing
    assert game.trip.resume_farming('Start') is False
    assert game.manager.state is BotState.CLIENT_CLOSED and game.now < 420 and 'alert' not in game.alerts


def test_a_disconnect_during_the_wait_logs_in_again(monkeypatch):
    game = Game(monkeypatch, ignores=10 ** 6)
    game.login_screen_from = 350.0
    assert game.trip.resume_farming('Start') is False
    assert game.manager.state is BotState.LOGIN and game.now < 700 and 'alert' not in game.alerts


def test_a_slow_travel_from_a_field_map_is_not_an_arrival_yet(monkeypatch):
    game = Game(monkeypatch, travel_s=6.0)
    game.in_town = False                                  # after a warp: the old map has no town sign either
    assert game.trip.resume_farming('BlackScreen') is True
    assert game.arrive_at is None and not game.farmed_in_town and game.travels == 1


def test_a_bot_that_stands_on_the_farming_map_farms_though_it_cannot_travel(monkeypatch):
    game = Game(monkeypatch, opens=False)
    game.in_town, game.on_farm = False, True
    assert game.trip.resume_farming('BlackScreen') is True
    assert game.travels == 0 and game.alerts.count('warn') == 0


def test_an_unclear_screen_is_settled_by_the_minimap(monkeypatch):
    for on_farm, arrived in ((True, True), (None, True), (False, False)):
        Game(monkeypatch)
        monkeypatch.setattr(location, 'look', lambda frame: Location.UNKNOWN)
        config.capture.__class__.minimap_is_saved_one = staticmethod(lambda on_farm=on_farm: on_farm)
        assert wm.world_map._arrived(lambda: False) is arrived


def test_a_new_login_waits_for_the_interrupted_trip_to_end(monkeypatch):
    game = Game(monkeypatch)
    game.trip._active = game.trip._gone = True            # the old trip has seen the login and is leaving
    sleep = game.sleep

    def leaving(seconds):
        sleep(seconds)
        if game.now > 5.0 and game.trip._gone:
            game.trip._active = game.trip._gone = False
    fs.time.sleep = leaving
    assert game.trip.resume_farming('Start') is True
    assert game.travels == 1


def test_no_trip_from_the_login_screen(monkeypatch):
    game = Game(monkeypatch)
    game.manager._state = BotState.LOGIN
    assert game.trip.resume_farming('Start') is False
    assert game.keys == [] and game.manager.state is BotState.LOGIN


def test_only_one_trip_at_a_time(monkeypatch):
    game = Game(monkeypatch)
    inner = []
    real = game.world_map.travel_to_bookmark
    monkeypatch.setattr(game.world_map, 'travel_to_bookmark',
                        lambda stop: inner.append(game.trip.resume_farming('Second')) or real(stop))
    assert game.trip.resume_farming('First') is True
    assert inner == [False] and game.travels == 1


@pytest.mark.parametrize(('in_town', 'result'), [(False, 'YES'), (True, 'YES')])
def test_a_start_without_a_trip_travels_first_when_in_town(monkeypatch, in_town, result):
    game = Game(monkeypatch)
    game.in_town, game.manager._state = in_town, BotState.REVIVING
    assert game.trip.start_farming('Revive').name == result
    assert game.travels == int(in_town) and not game.farmed_in_town


def test_a_loading_screen_is_waited_for_before_farming(monkeypatch):
    game = Game(monkeypatch, travel_s=20.0)
    game.manager._state, game.arrive_at = BotState.REVIVING, 9.0
    assert game.trip.start_farming('Revive') is fs.Started.YES
    assert game.now >= 9.0 and not game.farmed_in_town


def test_a_loading_screen_that_stays_is_reported(monkeypatch):
    game = Game(monkeypatch, travel_s=10 ** 6)
    game.manager._state, game.arrive_at = BotState.REVIVING, 10 ** 5
    assert game.trip.start_farming('Revive') is fs.Started.LOADING
    assert game.manager.state is BotState.REVIVING


def test_the_start_is_dropped_when_something_else_took_over(monkeypatch):
    game = Game(monkeypatch)
    game.manager._state = BotState.REVIVING
    monkeypatch.setattr(location, 'wait_loaded', lambda: game.manager.set_state(BotState.LOGIN) or Location.AWAY)
    assert game.trip.start_farming('Revive') is fs.Started.NO
    assert game.manager.state is BotState.LOGIN


# --- hotkeys ------------------------------------------------------------------------------------------


def test_travel_and_start_does_dailies_then_the_checked_trip(monkeypatch):
    done = []
    monkeypatch.setattr(config, 'ensure_current_preset', lambda: True, raising=False)
    monkeypatch.setattr(listener_mod.dailies, 'start_dailies', lambda: done.append('dailies'))
    monkeypatch.setattr(listener_mod, 'farm_start', types.SimpleNamespace(active=False, resume_farming=done.append))
    monkeypatch.setattr(listener_mod.threading, 'Thread', lambda target, args, daemon: types.SimpleNamespace(
        start=lambda: target(*args)))
    listener_mod.Listener.travel_and_start()
    assert done == ['dailies', 'Start']
    listener_mod.farm_start.active = True
    listener_mod.Listener.travel_and_start()
    assert done == ['dailies', 'Start']                  # a trip is under way: no second one


# --- Ardentmill -----------------------------------------------------------------------------------------

FARM, MILL = np.full((70, 180, 3), 30, np.uint8), np.full((70, 180, 3), 200, np.uint8)


@pytest.mark.parametrize(('shown', 'portal_works', 'expected'), [
    (FARM, False, ['start']),                             # the visit never left the farming map
    (MILL, True, ['portal', 'start']),
    (MILL, False, ['portal', 'travel']),
])
def test_a_failed_ardentmill_visit_farms_only_on_the_farming_map(monkeypatch, shown, portal_works, expected):
    done, screen = [], {'map': shown}
    mill = ardent_mod.ardent
    manager = types.SimpleNamespace(state=BotState.ARDENT)
    monkeypatch.setattr(config, 'state_manager', manager, raising=False)
    monkeypatch.setattr(ardent_mod, 'release_all_keys', lambda: None)
    monkeypatch.setattr(ardent_mod, 'operational_press', lambda *a, **kw: None)
    monkeypatch.setattr(ardent_mod.time, 'sleep', lambda s: None)
    monkeypatch.setattr(mill, 'close_with_verification', lambda **kw: True)
    monkeypatch.setattr(mill, '_minimap_snapshot', lambda: screen['map'])

    def portal(max_attempts):
        done.append('portal')
        if portal_works:
            screen['map'] = FARM
        return portal_works
    monkeypatch.setattr(mill, 'return_from_ardent', portal)
    monkeypatch.setattr(config, 'notifier', types.SimpleNamespace(farm_again=lambda label: done.append('start')),
                        raising=False)
    monkeypatch.setattr(fs.farm_start, 'resume_farming', lambda label: done.append('travel'))
    mill._abort_visit(FARM)
    assert done == expected


# --- what the screen shows ------------------------------------------------------------------------------


def test_henesys_is_recognised_after_the_december_update():
    corner = cv2.imread('tests/fixtures/town/henesys_quick_move_20261216.png')
    screen = np.random.default_rng(0).integers(0, 255, (768, 1366, 3), np.uint8)
    assert location.look(screen) is Location.UNKNOWN
    screen[152:152 + corner.shape[0], :corner.shape[1]] = corner
    assert location.look(screen) is Location.TOWN


def test_a_dark_map_is_not_a_loading_screen():
    dark = np.random.default_rng(0).integers(0, 60, (768, 1366, 3), np.uint8)
    dark[:, ::3] = 0
    assert location.look(dark) is not Location.LOADING
    assert location.look(np.zeros((768, 1366, 3), np.uint8)) is Location.LOADING
    assert location.look(None) is Location.UNKNOWN


def test_where_needs_new_pictures_that_agree(monkeypatch):
    Game(monkeypatch)
    seen = iter([Location.AWAY, Location.LOADING, Location.LOADING, Location.TOWN, Location.TOWN, Location.TOWN])
    monkeypatch.setattr(location, 'look', lambda frame: next(seen))
    assert location.where() is Location.TOWN
    still = object()                                      # a capture that has stopped: one picture over and over
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(frame=still), raising=False)
    monkeypatch.setattr(location, 'look', lambda frame: Location.AWAY)
    assert location.where() is Location.UNKNOWN


def test_a_minimap_is_never_saved_while_the_town_shows(monkeypatch, state_manager):
    capture_mod = importlib.import_module('src.modules.capture')
    state_manager._state = BotState.ENABLED
    monkeypatch.setattr(location, 'town_showing', lambda: True)
    assert capture_mod.farming() is False
    monkeypatch.setattr(location, 'town_showing', lambda: False)
    assert capture_mod.farming() is True


def test_nothing_else_starts_farming():
    """A path that sets ENABLED itself skips the check of where the character is."""
    allowed = {'src/modules/farm_start.py': 2, 'src/modules/listener.py': 1, 'src/detection/detection.py': 1}
    found = {}
    for path in sorted(Path('src').rglob('*.py')):
        count = len(re.findall(r'set_state\(\s*BotState\.ENABLED', path.read_text(encoding='utf-8')))
        if count:
            found[path.as_posix()] = count
    assert found == allowed
