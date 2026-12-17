"""PressUp: one trip through a portal, the same command in every command book."""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from src.command_book.introspection import introspect_command_book
from src.common import config
from src.common.bot_state import BotState
from src.routine import components

LOWER, UPPER = (0.868, 0.319), (0.841, 0.192)    # the portal on Maple's sunkenruins3vac, 2026-12-16
BOOKS = sorted(p.stem for p in Path('resources/command_books').glob('*.py') if not p.stem.startswith('_'))


class _Portal:
    """A portal pair on a fake clock: Up takes the character across ``travel_s`` later.

    Holding Up takes the portal at the other end too, as seen live. The first ``dead_presses``
    presses do nothing (the character is not quite on the portal).
    """

    REPEAT_S = 0.3

    def __init__(self, monkeypatch, travel_s=0.1, dead_presses=0):
        self.now, self.travel_s, self.dead = 0.0, travel_s, dead_presses
        self.held_since, self.arrivals, self.presses = None, [], 0
        self.state = SimpleNamespace(state=BotState.ENABLED)
        monkeypatch.setattr(config, 'state_manager', self.state, raising=False)
        monkeypatch.setattr(config, 'player_pos', LOWER, raising=False)
        monkeypatch.setattr(components, 'key_down', self.down)
        monkeypatch.setattr(components, 'key_up', self.up)
        monkeypatch.setattr(components, 'time', SimpleNamespace(perf_counter=lambda: self.now, sleep=self.sleep))
        monkeypatch.setattr(components.t, 'skill_delay', lambda: 0.5)

    def down(self, key):
        assert key == 'up'
        self.presses += 1
        self.held_since = self.now
        if self.presses > self.dead:
            self.arrivals.append((self.now + self.travel_s, False))

    def up(self, key):
        assert key == 'up'
        self.held_since = None

    def sleep(self, seconds):
        self.now += seconds
        if not self.arrivals or self.now < self.arrivals[0][0]:
            return
        _, only_if_held = self.arrivals.pop(0)
        if only_if_held and self.held_since is None:
            return
        config.player_pos = UPPER if config.player_pos == LOWER else LOWER
        self.arrivals.append((self.now + self.REPEAT_S, True))     # the portal at the other end


@pytest.mark.parametrize('travel_s', [0.05, 0.3, 0.45, 0.7])
def test_one_trip_up_however_long_the_portal_takes(monkeypatch, travel_s):
    portal = _Portal(monkeypatch, travel_s=travel_s)
    components.PressUp().main()
    assert config.player_pos == UPPER
    assert portal.presses == 1 and portal.held_since is None
    portal.sleep(2.0)
    assert config.player_pos == UPPER      # and nothing left over takes it back


def test_up_is_pressed_again_only_when_nothing_moved(monkeypatch):
    portal = _Portal(monkeypatch, dead_presses=1)
    components.PressUp().main()
    assert config.player_pos == UPPER and portal.presses == 2


def test_it_gives_up_where_there_is_no_portal(monkeypatch):
    portal = _Portal(monkeypatch, dead_presses=99)
    components.PressUp().main()
    assert config.player_pos == LOWER
    assert portal.presses == components.PressUp.MAX_PRESSES and portal.held_since is None
    assert portal.now < 3.0


def test_settling_on_the_portal_is_not_a_trip(monkeypatch):
    portal = _Portal(monkeypatch)
    portal.now, config.player_pos = 0.0, (0.857, 0.319)
    start, config.player_pos = config.player_pos, LOWER       # 0.011: the game puts it on the portal's middle
    assert components.PressUp()._wait_moved(start, 0.1) is False


def test_stopping_the_bot_lets_up_go_and_presses_no_more(monkeypatch):
    portal = _Portal(monkeypatch, dead_presses=99)
    sleep = portal.sleep

    def stop_soon(seconds):
        sleep(seconds)
        if portal.now > 0.1:
            portal.state.state = BotState.IDLE
    components.time.sleep = stop_soon
    components.PressUp().main()
    assert portal.presses == 1 and portal.held_since is None and portal.now < 0.2


@pytest.mark.parametrize('book', BOOKS)
def test_every_command_book_has_the_shared_press_up(book):
    found = introspect_command_book(importlib.import_module(f'resources.command_books.{book}'))
    assert found.is_loadable
    assert found.registered_commands['pressup'] is components.PressUp
