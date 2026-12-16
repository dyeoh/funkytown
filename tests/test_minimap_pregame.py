"""Which bot states count as in game and as farming, for the minimap calibration.

The calibration rules themselves (never cache a login screen, plausibility, the cache)
live in maple_vision.minimap and are tested in packages/vision and tests/parity. What
stays here is the legacy bot's side: turning its state into the phase those rules use.
"""

from types import SimpleNamespace

import pytest
from maple_vision.minimap.calibration import GamePhase
from src.common import config
from src.common.bot_state import BotState
from src.modules import capture


@pytest.mark.parametrize('state', sorted(capture.PRE_GAME_STATES, key=lambda s: s.value))
def test_login_screens_are_not_in_game(state_manager, state):
    state_manager.set_state(state)
    assert not capture.in_game()
    assert capture.game_phase() is GamePhase.PRE_GAME


@pytest.mark.parametrize('state', [BotState.IDLE, BotState.ENABLED, BotState.REVIVING, BotState.CHANGING_CHANNELS])
def test_game_states_are_in_game(state_manager, state):
    state_manager.set_state(state)
    assert capture.in_game()
    assert capture.game_phase() is not GamePhase.PRE_GAME


def test_no_state_manager_is_not_in_game(monkeypatch):
    monkeypatch.setattr(config, 'state_manager', None)
    assert not capture.in_game()
    assert capture.game_phase() is GamePhase.PRE_GAME


@pytest.mark.parametrize(('state', 'expected'), [
    (BotState.ENABLED, True), (BotState.IDLE, False), (BotState.IN_CASH_SHOP, False), (BotState.LOGIN, False),
])
def test_only_farming_may_cache_the_routines_minimap(state_manager, state, expected):
    state_manager.set_state(state)
    assert capture.farming() is expected
    assert (capture.game_phase() is GamePhase.FARMING) is expected


def test_the_phase_follows_the_state(monkeypatch):
    for state, phase in ((BotState.LOGIN, GamePhase.PRE_GAME), (BotState.IDLE, GamePhase.IN_GAME),
                         (BotState.IN_CASH_SHOP, GamePhase.IN_GAME), (BotState.ENABLED, GamePhase.FARMING)):
        monkeypatch.setattr(config, 'state_manager', SimpleNamespace(state=state))
        assert capture.game_phase() is phase
