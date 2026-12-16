"""An alert must not keep the bot from logging in again.

Maple2 2026-12-16 20:19: the game crashed 25 s after the login. The trip to town failed, its siren waited for a key on
the login's own thread, and when the restarted game showed the login screen the old login still counted as running.
"""

import importlib
import threading
import time
import types

import pytest
from src.common import config
from src.common.bot_state import BotState
from src.login.login_flow import LoginFlow

nm = importlib.import_module('src.modules.notifier')
REAL_SLEEP = time.sleep


def wait_until(condition, timeout=2.0):
    deadline = time.perf_counter() + timeout
    while not condition():
        assert time.perf_counter() < deadline, 'not in time'
        REAL_SLEEP(0.01)


@pytest.fixture
def notifier(monkeypatch, state_manager):
    notifier = object.__new__(nm.Notifier)
    notifier.mixer = types.SimpleNamespace(load=lambda p: None, set_volume=lambda v: None, play=lambda n: None,
                                           stop=lambda: None)
    notifier.KEY_SETTLE_S = 0.0
    notifier.pressed = False
    monkeypatch.setattr(notifier, '_stop_key_down', lambda: notifier.pressed, raising=False)
    monkeypatch.setattr(nm, 'notify_number', lambda message: None)
    monkeypatch.setattr(config, 'listener', types.SimpleNamespace(enabled=True), raising=False)
    state_manager.set_state(BotState.IDLE)
    return notifier


def _alerting(notifier):
    thread = threading.Thread(target=notifier._alert, args=('siren',), daemon=True)
    thread.start()
    wait_until(lambda: config.listener.enabled is False)
    return thread


def test_the_siren_waits_for_the_key_while_the_game_runs(notifier):
    thread = _alerting(notifier)
    thread.join(0.4)
    assert thread.is_alive()
    notifier.pressed = True
    thread.join(2.0)
    assert not thread.is_alive() and config.listener.enabled is True


def test_the_siren_ends_when_the_game_closes(notifier):
    thread = _alerting(notifier)
    config.state_manager.set_state(BotState.CLIENT_CLOSED)
    thread.join(2.0)
    assert not thread.is_alive() and config.listener.enabled is True


def test_the_siren_ends_when_the_bot_farms_again(notifier):
    """Maple 2026-12-17: the restarted game farmed for an hour while the siren of the old one held the watchers."""
    thread = _alerting(notifier)
    config.state_manager.set_state(BotState.ENABLED)
    thread.join(2.0)
    assert not thread.is_alive() and config.state_manager.state is BotState.ENABLED


def test_after_a_crash_during_the_trip_to_town_the_next_login_can_start(notifier):
    flow = LoginFlow()
    flow.full_login = lambda: True
    flow.start(on_complete=lambda ok: notifier._alert('siren'))      # what a failed trip to town does after a login
    wait_until(lambda: config.listener.enabled is False)
    assert flow.start() is False                                     # the state Maple2 was stuck in
    config.state_manager.set_state(BotState.CLIENT_CLOSED)
    wait_until(lambda: not flow.is_running())
    assert flow.start() is True
