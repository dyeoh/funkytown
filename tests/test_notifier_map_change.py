"""Notifier: after a map change, keys are released and travel back is retried, else pause + alert."""

import importlib
import types

from src.common import config
from src.common.bot_state import BotState

nm = importlib.import_module('src.modules.notifier')


class _States:
    def __init__(self):
        self.state = BotState.ENABLED
        self.history = []

    def set_state(self, state):
        self.state = state
        self.history.append(state)


def _notifier(monkeypatch, travel_results):
    events = []
    results = iter(travel_results)
    notifier = object.__new__(nm.Notifier)  # skip the heavy __init__ (threads, audio)
    notifier.mixer = types.SimpleNamespace(stop=lambda: None)
    notifier._alert = lambda kind, message='': events.append(('alert', message))
    states = _States()
    monkeypatch.setattr(config, 'state_manager', states, raising=False)
    monkeypatch.setattr(config, 'listener', types.SimpleNamespace(enabled=False), raising=False)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: None)
    monkeypatch.setattr(nm, 'release_all_keys', lambda: events.append('release'))
    monkeypatch.setattr(nm, 'operational_press', lambda key, *a, **kw: events.append(key))
    monkeypatch.setattr(nm.world_map, 'travel_to_bookmark', lambda: events.append('travel') or next(results))
    town = importlib.import_module('src.game.town_menu')
    monkeypatch.setattr(town.town_menu, 'is_in_town', lambda: False)
    return notifier, events, states


def test_keys_released_before_travel_and_farming_resumes(monkeypatch):
    notifier, events, states = _notifier(monkeypatch, [True])
    notifier._handle_in_game_recovery()
    assert events == ['release', 'travel']
    assert states.state is BotState.ENABLED


def test_failed_travel_is_retried(monkeypatch):
    notifier, events, states = _notifier(monkeypatch, [False, True])
    notifier._handle_in_game_recovery()
    assert events == ['release', 'travel', 'release', 'esc', 'travel']
    assert states.state is BotState.ENABLED


def test_travel_failing_every_attempt_pauses_and_alerts(monkeypatch):
    notifier, events, states = _notifier(monkeypatch, [False, False, False])
    notifier._handle_in_game_recovery()
    assert events.count('travel') == nm.Notifier._TRAVEL_ATTEMPTS
    assert events[-1][0] == 'alert'
    assert states.state is BotState.IDLE  # never resumes farming on the wrong map
