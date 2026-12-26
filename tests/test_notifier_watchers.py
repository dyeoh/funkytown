"""The notifier's pass: no exception may end the thread that looks for a Lie Detector or a death."""
import types
from collections import deque

import numpy as np
import pytest
from src.common import config

nm = pytest.importorskip('src.modules.notifier')

HANDLERS = (
    '_handle_room_of_truth', '_handle_lie_detector', '_handle_revive', '_handle_black_screen',
    '_handle_midnight_swap', '_handle_max_meso', '_handle_unable_cc', '_handle_end_chat',
    '_handle_stray_windows', '_handle_other_players', '_handle_rune',
)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def perf_counter(self):
        return self.now


@pytest.fixture
def notifier(monkeypatch):
    notifier = object.__new__(nm.Notifier)  # skip the heavy __init__ (threads, audio)
    notifier.called = []
    notifier.slept = []
    notifier._failures = {}
    notifier._frame_counter = 0
    notifier._rolled_at = 0.0
    notifier._recent_frames = deque(maxlen=4)
    notifier._roll_evidence = lambda frame: None
    for name in HANDLERS:
        setattr(notifier, name, lambda *args, name=name: notifier.called.append(name))
    frame = np.zeros((8, 8, 3), np.uint8)
    minimap = np.zeros((4, 4, 3), np.uint8)
    capture = types.SimpleNamespace(frame=frame, minimap={'minimap': minimap}, image_time=None)
    monkeypatch.setattr(config, 'capture', capture, raising=False)
    monkeypatch.setattr(config, 'state_manager', types.SimpleNamespace(is_active=lambda: True), raising=False)
    monkeypatch.setattr(config, 'gui', types.SimpleNamespace(settings=types.SimpleNamespace(auto=None)), raising=False)
    monkeypatch.setattr(nm.utils, 'minimap_changed', lambda minimap: False)
    notifier.clock = _Clock()
    monkeypatch.setattr(nm.time, 'perf_counter', notifier.clock.perf_counter)
    monkeypatch.setattr(nm.time, 'sleep', notifier.slept.append)
    return notifier


def _raising(notifier, name, error=RuntimeError('boom')):
    def handler(*args):
        notifier.called.append(name)
        raise error
    setattr(notifier, name, handler)


def test_a_pass_runs_every_check_in_order_and_rests(notifier):
    notifier._guarded_pass()

    assert notifier.called == list(HANDLERS)
    assert notifier.slept == [nm.Notifier.PASS_SLEEP_S]
    assert notifier.looked_at == notifier.clock.now


@pytest.mark.parametrize('name', ['_handle_room_of_truth', '_handle_lie_detector', '_handle_revive', '_handle_black_screen'])
def test_a_priority_check_that_raises_does_not_keep_the_others_from_looking(notifier, name, capsys):
    _raising(notifier, name)

    notifier._guarded_pass()

    assert notifier.called == list(HANDLERS)        # every check after the one that failed still ran
    assert notifier.slept == [nm.Notifier.PASS_SLEEP_S]
    printed = capsys.readouterr().out
    assert 'the watchers go on' in printed
    assert 'RuntimeError: boom' in printed          # the traceback, not only the message


@pytest.mark.parametrize('name', ['_handle_room_of_truth', '_handle_lie_detector', '_handle_revive', '_handle_black_screen'])
def test_a_priority_check_that_handled_something_is_followed_by_the_next_pass_at_once(notifier, name):
    setattr(notifier, name, lambda *args: True)

    notifier._guarded_pass()

    assert notifier.slept == []
    assert '_handle_rune' not in notifier.called


def test_an_exception_anywhere_else_in_a_pass_costs_that_pass_only(notifier, monkeypatch, capsys):
    def broken(minimap):
        raise ValueError('no minimap history')
    monkeypatch.setattr(nm.utils, 'minimap_changed', broken)

    notifier._guarded_pass()                                    # used to end the thread

    assert notifier.slept == [nm.Notifier.FAILED_PASS_PAUSE_S]
    assert 'ValueError: no minimap history' in capsys.readouterr().out
    monkeypatch.setattr(nm.utils, 'minimap_changed', lambda minimap: False)
    notifier.called.clear()
    notifier._guarded_pass()
    assert notifier.called == list(HANDLERS)                    # and the next pass looks again


def test_a_check_that_keeps_failing_is_reported_once_a_minute_with_its_count(notifier, capsys):
    _raising(notifier, '_handle_revive')

    for _ in range(5):
        notifier._guarded_pass()
    first = capsys.readouterr().out
    notifier.clock.now += nm.Notifier.FAILURE_LOG_EVERY_S
    notifier._guarded_pass()
    second = capsys.readouterr().out

    assert first.count('The revive check failed') == 1
    assert 'The revive check failed (5 time(s) since the last report)' in second


def test_nothing_is_looked_at_while_the_bot_is_not_active(notifier, monkeypatch):
    monkeypatch.setattr(config, 'state_manager', types.SimpleNamespace(is_active=lambda: False), raising=False)

    notifier._guarded_pass()

    assert notifier.called == []
    assert notifier.slept == [nm.Notifier.PASS_SLEEP_S]
