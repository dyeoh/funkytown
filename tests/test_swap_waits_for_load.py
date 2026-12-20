"""A character swap is complete only when the new character has loaded (Maple2, 2026-12-20)."""

import importlib

import pytest

from src.common import config

cs = importlib.import_module('src.game.character_swap')     # the module: src.game.character_swap is its object


class _Clock:
    """Time that only moves when the code sleeps."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _loading_for(clock, seconds):
    return lambda: clock.now < seconds


def test_a_load_of_46_seconds_is_waited_out():
    # the old wait gave up at 30 s and reported the swap complete under the loading screen
    clock = _Clock()
    assert cs.wait_until_loaded(_loading_for(clock, 46.0), clock=clock, sleep=clock.sleep)
    assert 46.0 <= clock.now <= 46.0 + cs._LOADED_CHECKS * cs._LOADING_POLL_S


def test_an_ordinary_load_is_not_waited_on_longer_than_it_takes():
    clock = _Clock()
    assert cs.wait_until_loaded(_loading_for(clock, 9.0), clock=clock, sleep=clock.sleep)
    assert clock.now <= 9.0 + cs._LOADED_CHECKS * cs._LOADING_POLL_S


def test_a_load_that_never_ends_stops_at_the_time_limit():
    clock = _Clock()
    assert not cs.wait_until_loaded(lambda: True, clock=clock, sleep=clock.sleep)
    assert cs._LOADING_TIMEOUT <= clock.now <= cs._LOADING_TIMEOUT + cs._LOADING_POLL_S


def test_one_check_without_the_loading_screen_is_not_loaded_yet():
    # the screen fades out: a check in the fade can miss it once before it is seen again
    clock = _Clock()
    seen = iter([True, False, True, True, False, False, False])
    checks = []

    def showing():
        checks.append(clock.now)
        return next(seen)

    assert cs.wait_until_loaded(showing, clock=clock, sleep=clock.sleep)
    assert len(checks) == 7     # not after the second check, when it was gone once


def _swap_with(monkeypatch, loaded):
    saved = []
    monkeypatch.setattr(cs, 'wait_until_loaded', lambda showing: loaded)
    monkeypatch.setattr(config, 'save_preset', saved.append)
    monkeypatch.setattr(cs.time, 'sleep', lambda seconds: None)
    return saved


def test_a_loaded_character_completes_the_swap(monkeypatch, capsys):
    saved = _swap_with(monkeypatch, loaded=True)
    cs.character_swap._finish_swap(3)
    assert saved == [3]
    assert 'Character swap complete. Now on preset 3.' in capsys.readouterr().out


def test_a_character_that_never_loads_fails_the_swap_and_keeps_the_new_preset(monkeypatch, capsys):
    saved = _swap_with(monkeypatch, loaded=False)
    with pytest.raises(cs.SwapError, match='still loading'):
        cs.character_swap._finish_swap(3)
    assert saved == [3]                 # the game is on the new character whatever the loading screen does
    assert 'swap complete' not in capsys.readouterr().out
