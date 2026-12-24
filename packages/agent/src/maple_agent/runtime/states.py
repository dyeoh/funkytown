"""The agent's state machine: which state follows which, in one table.

The states are the contract's (``BotState``). The table holds what the agent can know so far: from
the capture, whether there is a game window; from the minimap, whether a character is in the game;
from a person, whether it is paused; from itself, whether something went wrong. The states of the
launcher and the login, of farming and of everything done while farming have no way in yet: each
comes with the part that can tell it (``docs/plans/agent.md``).
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from enum import StrEnum

from maple_contracts.api.v1 import BotState
from maple_core.fsm import ANY, StateMachine, Transition
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_vision.minimap.calibration import GamePhase


class Trigger(StrEnum):
    """What moves the agent from one state to another."""

    WINDOW_FOUND = "window_found"
    WINDOW_LOST = "window_lost"
    GAME_SEEN = "game_seen"  # the player's marker is on a minimap: a character is in the game
    PAUSE = "pause"
    RESUME = "resume"
    FAIL = "fail"  # a turn of the bot loop ended in an error nobody expected


def transitions() -> Mapping[tuple[BotState | str, Hashable], Transition[BotState]]:
    """The table. A pair that is not in it cannot happen: ``fire`` raises.

    A pause is a person's: it outlives the game window. So does an error, until a person resumes.
    ``RESUME`` leads to CLIENT_LAUNCHED, the state in which the agent looks what is there; when there
    is no window or a character is in the game, the next turn of the loop goes on from it.
    """
    closed, launched, idle = BotState.CLIENT_CLOSED, BotState.CLIENT_LAUNCHED, BotState.IDLE
    paused, error = BotState.PAUSED, BotState.ERROR
    return {
        (closed, Trigger.WINDOW_FOUND): Transition(launched),
        (launched, Trigger.WINDOW_LOST): Transition(closed),
        (idle, Trigger.WINDOW_LOST): Transition(closed),
        (launched, Trigger.GAME_SEEN): Transition(idle),
        (closed, Trigger.PAUSE): Transition(paused),
        (launched, Trigger.PAUSE): Transition(paused),
        (idle, Trigger.PAUSE): Transition(paused),
        (paused, Trigger.RESUME): Transition(launched),
        (error, Trigger.RESUME): Transition(launched),
        (ANY, Trigger.FAIL): Transition(error),
    }


def new_state_machine(
    clock: Clock = SYSTEM_CLOCK, initial: BotState = BotState.CLIENT_CLOSED
) -> StateMachine[BotState]:
    """The agent's state machine. It starts with nothing running, until the first look says otherwise."""
    return StateMachine(initial, transitions(), clock)


def game_phase(state: BotState) -> GamePhase:
    """How far into the game the agent is, as the minimap's calibration needs to know it.

    Until the agent can tell the login screens apart it always looks for a real minimap: PRE_GAME
    would take any box and keep it. It is FARMING only when the character is on the routine's map.
    """
    return GamePhase.FARMING if state is BotState.ENABLED else GamePhase.IN_GAME
