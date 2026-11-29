"""Listener._post_login_start: start in town, or return to town first."""

import importlib

from src.common import config

listener_mod = importlib.import_module('src.modules.listener')
Listener = listener_mod.Listener


class _Notifier:
    def __init__(self, ok):
        self.ok = ok
        self.calls = []

    def travel_to_town(self, label):
        self.calls.append(label)
        return self.ok


def _setup(monkeypatch, in_town, notifier):
    started = []
    monkeypatch.setattr(Listener, '_wait_in_town', staticmethod(lambda timeout, poll: in_town))
    monkeypatch.setattr(Listener, 'travel_and_start', staticmethod(lambda: started.append(True)))
    monkeypatch.setattr(listener_mod.time, 'sleep', lambda s: None)
    monkeypatch.setattr(config, 'notifier', notifier, raising=False)
    return started


def test_in_town_starts_directly(monkeypatch):
    notifier = _Notifier(ok=True)
    started = _setup(monkeypatch, True, notifier)
    Listener._post_login_start()
    assert started == [True]
    assert notifier.calls == []


def test_field_returns_to_town_then_starts(monkeypatch):
    notifier = _Notifier(ok=True)
    started = _setup(monkeypatch, False, notifier)
    Listener._post_login_start()
    assert notifier.calls == ['PostLogin']
    assert started == [True]


def test_failed_return_does_not_start(monkeypatch):
    notifier = _Notifier(ok=False)
    started = _setup(monkeypatch, False, notifier)
    Listener._post_login_start()
    assert started == []
