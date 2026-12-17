"""Notifier: after a map change the bot goes idle, lets go of the keys and travels back before it farms."""

import importlib
import types

import pytest
from src.common import config
from src.common.bot_state import BotState

nm = importlib.import_module('src.modules.notifier')
location = importlib.import_module('src.game.location')


class _States:
    def __init__(self, state=BotState.ENABLED):
        self.state = state

    def set_state(self, state):
        self.state = state

    @staticmethod
    def should_check_black_screen():
        return True

    def is_pre_login(self):
        return self.state is BotState.CLIENT_CLOSED

    def is_in_login_flow(self):
        return self.state is BotState.LOGIN


@pytest.fixture
def notifier(monkeypatch):
    events = []
    notifier = object.__new__(nm.Notifier)  # skip the heavy __init__ (threads, audio)
    notifier.mixer = types.SimpleNamespace(stop=lambda: None)
    notifier.room_change_threshold = 0.9
    notifier._alert = lambda kind, message='': events.append(('alert', message))
    notifier.events = events
    monkeypatch.setattr(config, 'state_manager', _States(), raising=False)
    monkeypatch.setattr(config, 'listener', types.SimpleNamespace(enabled=False), raising=False)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: None)
    monkeypatch.setattr(nm, 'release_all_keys', lambda: events.append('release'))
    monkeypatch.setattr(nm.farm_start, 'resume_farming', lambda label, prepare=None: events.append(('travel', label)))
    town = importlib.import_module('src.game.town_menu')
    monkeypatch.setattr(town.town_menu, 'is_in_town', lambda: False)
    return notifier


def test_keys_are_released_and_the_bot_is_idle_before_the_trip(notifier):
    notifier._handle_in_game_recovery()
    assert notifier.events == ['release', ('travel', 'BlackScreen')]
    assert config.state_manager.state is BotState.IDLE      # farm_start alone starts farming again


@pytest.mark.parametrize('waits', [[True], [False, False, True]])
def test_a_long_black_screen_is_waited_out_not_farmed_on(notifier, monkeypatch, waits):
    left = iter(waits)
    monkeypatch.setattr(nm, 'is_black_screen', lambda *a, **kw: True)
    monkeypatch.setattr(nm, 'wait_black_screen', lambda **kw: next(left))
    monkeypatch.setattr(notifier, '_check_in_game', lambda: True)
    assert notifier._handle_black_screen(None) is True
    assert ('travel', 'BlackScreen') in notifier.events


def test_a_game_that_closes_on_a_black_screen_is_left_to_the_restart(notifier, monkeypatch):
    """Maple2 2026-12-16 21:12 (maintenance): five more minutes of waiting, then an alert in a closed game."""
    waits = []

    def closing(abort, **kw):
        waits.append(1)
        config.state_manager.state = BotState.CLIENT_CLOSED
        assert abort() is True
        return False
    monkeypatch.setattr(nm, 'is_black_screen', lambda *a, **kw: True)
    monkeypatch.setattr(nm, 'wait_black_screen', closing)
    monkeypatch.setattr(notifier, '_jail_seen', lambda found: False)
    assert notifier._handle_black_screen(None) is True
    assert len(waits) == 1 and notifier.events == [] and config.state_manager.state is BotState.CLIENT_CLOSED


def test_a_black_screen_that_never_ends_is_checked_for_a_disconnect(notifier, monkeypatch):
    monkeypatch.setattr(nm, 'is_black_screen', lambda *a, **kw: True)
    monkeypatch.setattr(nm, 'wait_black_screen', lambda **kw: False)
    monkeypatch.setattr(notifier, '_check_in_game', lambda: False)
    monkeypatch.setattr(notifier, '_handle_possible_disconnect', lambda: notifier.events.append('disconnect?'))
    notifier._handle_black_screen(None)
    assert notifier.events == ['disconnect?']


@pytest.mark.parametrize(('here', 'state', 'events'), [
    (location.Location.AWAY, BotState.ENABLED, []),
    (location.Location.UNKNOWN, BotState.ENABLED, []),               # an unclear screen never stops a healthy bot
    (location.Location.TOWN, BotState.REVIVING, [('travel', 'Revive')]),
    (location.Location.LOADING, BotState.REVIVING, ['disconnect?']),    # only after several waits of 30 s
])
def test_farming_again_depends_on_where_the_character_is(notifier, monkeypatch, here, state, events):
    config.state_manager.state = BotState.REVIVING
    monkeypatch.setattr(location, 'wait_loaded', lambda *a: here)
    monkeypatch.setattr(notifier, 'relogin_if_disconnected', lambda: False)
    monkeypatch.setattr(config, 'notifier', notifier, raising=False)
    monkeypatch.setattr(notifier, '_handle_possible_disconnect', lambda: notifier.events.append('disconnect?'))
    notifier.farm_again('Revive')
    assert notifier.events == events and config.state_manager.state is state


def test_a_slow_loading_screen_after_a_revive_is_waited_out(notifier, monkeypatch):
    config.state_manager.state = BotState.REVIVING
    seen = iter([location.Location.LOADING, location.Location.LOADING, location.Location.AWAY])
    monkeypatch.setattr(location, 'wait_loaded', lambda *a: next(seen))
    assert notifier.farm_again('Revive') is True
    assert config.state_manager.state is BotState.ENABLED and notifier.events == []


def test_a_swap_loads_the_character_on_the_farming_map(notifier, monkeypatch):
    asked = []
    monkeypatch.setattr(nm.farm_start, 'resume_farming', lambda label, prepare=None: asked.append((label, prepare)))
    notifier._resume_farming('MaxMeso')
    monkeypatch.setattr(config, 'bot', types.SimpleNamespace(request_preset=lambda p: asked.append(p)), raising=False)
    monkeypatch.setattr(config, 'current_preset', 2, raising=False)
    monkeypatch.setattr(config, 'ardent', None, raising=False)
    asked[0][1]()
    assert asked[0][0] == 'MaxMeso' and asked[1] == 2
