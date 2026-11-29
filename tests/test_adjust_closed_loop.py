"""Adjust with the closed-loop walker: trust its ARRIVED, at most one more walk, a failed walk is not OK."""

import types

import pytest
from src.common import config
from src.common.bot_state import BotState
from src.routine import components
from src.routine.components import Adjust

TARGET = (0.500, 0.240)
PX = 1 / 237  # one minimap pixel, relative


class _Walks:
    """Fake MicroWalker result sequence: each walk moves the player and returns a WALK_* code."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = 0

    def __call__(self, _direction, _target_x):
        self.calls += 1
        end_x, code = self.steps.pop(0)
        config.player_pos = (end_x, TARGET[1])
        return code


@pytest.fixture
def adjust(monkeypatch):
    monkeypatch.setattr(config, 'state_manager', types.SimpleNamespace(state=BotState.ENABLED), raising=False)
    monkeypatch.setattr(components.closed_loop, 'enabled', lambda: True)
    monkeypatch.setattr(components, 'wait_for_y_stable', lambda **kw: True)
    monkeypatch.setattr(components.time, 'sleep', lambda s: None)
    config.player_pos = (TARGET[0] - 20 * PX, TARGET[1])
    command = Adjust(*TARGET)

    def run(steps):
        walks = _Walks(steps)
        monkeypatch.setattr(command, '_micro_walk', walks, raising=False)
        command.main()
        return walks
    return run


def test_arrived_ends_x_in_one_walk(adjust):
    walks = adjust([(TARGET[0] + 1 * PX, Adjust._WALK_OK)])
    assert walks.calls == 1


def test_a_failed_walk_is_retried_once_then_x_stops(adjust):
    far = TARGET[0] - 6 * PX  # still well outside the retry band
    walks = adjust([(far, Adjust._WALK_FAILED), (far, Adjust._WALK_FAILED), (far, Adjust._WALK_FAILED)])
    assert walks.calls == Adjust._CLOSED_LOOP_MAX_X_WALKS


def test_one_more_walk_only_after_a_real_push(adjust):
    # arrived, then knocked 4 px away (beyond 1.5x dead band): one more walk, then done
    walks = adjust([(TARGET[0] - 4 * PX, Adjust._WALK_OK), (TARGET[0], Adjust._WALK_OK), (TARGET[0], Adjust._WALK_OK)])
    assert walks.calls == 2


def test_no_extra_walk_for_a_pixel_of_noise(adjust):
    # arrived 2 px off: inside 1.5x dead band (2.2 px), so X is accepted as is
    walks = adjust([(TARGET[0] - 2 * PX, Adjust._WALK_OK), (TARGET[0], Adjust._WALK_OK)])
    assert walks.calls == 1


def test_a_rope_or_drop_gives_x_a_fresh_walk_allowance(monkeypatch):
    monkeypatch.setattr(components, 'rope_with_monitoring', lambda *a, **k: None, raising=False)
    command = Adjust(*TARGET)
    command._init_adjust_state()  # noqa: SLF001
    command._x_walks = Adjust._CLOSED_LOOP_MAX_X_WALKS  # noqa: SLF001 - X budget spent before the climb
    config.player_pos = (TARGET[0], TARGET[1] + 0.05)

    def climb(*_a, **_k):
        config.player_pos = (TARGET[0] - 4 * PX, TARGET[1])
    monkeypatch.setattr(command, '_move_up', climb, raising=False)
    monkeypatch.setattr(components.time, 'sleep', lambda s: None)
    moved_correct, _ = command._do_vertical_move(-0.05)  # noqa: SLF001
    assert moved_correct
    assert command._x_walks == 0  # noqa: SLF001
