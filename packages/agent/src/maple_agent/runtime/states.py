"""The agent's state machine: which state follows which, in one table, and who moves it.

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
from maple_core.fsm import ANY, StateChange, StateMachine, Transition
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_vision.minimap.calibration import GamePhase
from maple_vision.minimap.tracker import TrackContext

from .lanes import IntentLanes
from .world import Seen

HELD = frozenset({BotState.PAUSED, BotState.ERROR})  # only a person leads out of these
FLUSHED = HELD | {BotState.CLIENT_CLOSED}  # what was planned before one of these begins is not done after it


class Trigger(StrEnum):
    """What moves the agent from one state to another."""

    WINDOW_FOUND = "window_found"
    WINDOW_LOST = "window_lost"
    GAME_SEEN = "game_seen"  # the player's marker is on a minimap: a character is in the game
    PAUSE = "pause"
    RESUME_CLOSED = "resume_closed"  # a resume, to what the world shows at that moment
    RESUME_LAUNCHED = "resume_launched"
    RESUME_IDLE = "resume_idle"
    RESUME_PAUSED = "resume_paused"  # out of an error, back to the pause it came in
    FAIL = "fail"  # a turn of the bot loop ended in an error nobody expected


def transitions() -> Mapping[tuple[BotState | str, Hashable], Transition[BotState]]:
    """The table. A pair that is not in it cannot happen: ``fire`` raises.

    A pause is a person's: it outlives the game window, and an error too.
    """
    closed, launched, idle = BotState.CLIENT_CLOSED, BotState.CLIENT_LAUNCHED, BotState.IDLE
    paused, error = BotState.PAUSED, BotState.ERROR
    table: dict[tuple[BotState | str, Hashable], Transition[BotState]] = {
        (closed, Trigger.WINDOW_FOUND): Transition(launched),
        (launched, Trigger.WINDOW_LOST): Transition(closed),
        (idle, Trigger.WINDOW_LOST): Transition(closed),
        (launched, Trigger.GAME_SEEN): Transition(idle),
        (closed, Trigger.PAUSE): Transition(paused),
        (launched, Trigger.PAUSE): Transition(paused),
        (idle, Trigger.PAUSE): Transition(paused),
        (BotState.ENABLED, Trigger.PAUSE): Transition(paused),  # nothing leads there yet
        (error, Trigger.RESUME_PAUSED): Transition(paused),
        (ANY, Trigger.FAIL): Transition(error),
    }
    for held in (paused, error):
        table[held, Trigger.RESUME_CLOSED] = Transition(closed)
        table[held, Trigger.RESUME_LAUNCHED] = Transition(launched)
        table[held, Trigger.RESUME_IDLE] = Transition(idle)
    return table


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


class TrackerFeed:
    """What the trackers on the capture worker have to know of the bot's state.

    One frozen value that the bot thread replaces whole. The worker reads it here and never the state.
    """

    def __init__(self, state: BotState = BotState.CLIENT_CLOSED) -> None:
        self.context = TrackContext(game_phase(state), None)

    def put(self, state: BotState) -> None:
        """The state has changed. Called by the bot thread."""
        self.context = TrackContext(game_phase(state), None)


class StateKeeper:
    """The one hand on the state machine, on the bot thread."""

    def __init__(self, fsm: StateMachine[BotState], lanes: IntentLanes, feed: TrackerFeed) -> None:
        self._fsm = fsm
        self._lanes = lanes
        self._feed = feed
        self._failed_while_paused = False
        fsm.on_change(self._changed)

    @property
    def now(self) -> BotState:
        """The state."""
        return self._fsm.state

    def follow(self, seen: Seen) -> None:
        """Move to what the last look has shown, one step after the other."""
        shown = (
            (Trigger.WINDOW_LOST, not seen.has_window),
            (Trigger.WINDOW_FOUND, seen.has_window),
            (Trigger.GAME_SEEN, seen.has_window and seen.player is not None),
        )
        for trigger, so in shown:
            if so and self._fsm.can_fire(trigger):
                self._fsm.fire(trigger)

    def pause(self) -> bool:
        """Pause; False when the state does not allow it, as an error does not."""
        if self.now is not BotState.PAUSED:
            if not self._fsm.can_fire(Trigger.PAUSE):
                return False
            self._fsm.fire(Trigger.PAUSE)
        return True

    def resume(self, seen: Seen) -> None:
        """End a pause or an error, straight to the state the world shows. Elsewhere it does nothing.

        An error that came during a pause gives way to the pause: the person who paused the agent
        has not taken that back, and may not be the one who clears the error.
        """
        if self.now not in HELD:
            return
        if self.now is BotState.ERROR and self._failed_while_paused:
            self._fsm.fire(Trigger.RESUME_PAUSED)
            return
        self._fsm.fire(_resume_to(seen))

    def fail(self) -> None:
        """Something nobody expected has happened."""
        if self.now is not BotState.ERROR:
            self._fsm.fire(Trigger.FAIL)

    def _changed(self, change: StateChange[BotState]) -> None:
        self._feed.put(change.current)
        if change.current is BotState.ERROR:
            self._failed_while_paused = change.previous is BotState.PAUSED
        if change.current in FLUSHED or change.previous in HELD:  # the second: what came in meanwhile is as old
            self._lanes.flush()


def _resume_to(seen: Seen) -> Trigger:
    if not seen.has_window:
        return Trigger.RESUME_CLOSED
    return Trigger.RESUME_LAUNCHED if seen.player is None else Trigger.RESUME_IDLE
