"""The bot thread and what it owns: its state, its picture of the world, and the only way to the input (ADR-0003).

``BotLoop`` is the thread. Other threads reach it in two ways: a command through the control
surface, and an ``Intent`` through ``IntentLanes``. They never touch what it owns.
"""

from .bot import BotLoop, BotParts, LoopSettings
from .inputs import AgentInput, InputRefusedError, open_agent_input
from .lanes import Intent, IntentLanes, Lane
from .states import StateKeeper, TrackerFeed, Trigger, new_state_machine
from .steps import TICK_EVERY_S, Act, StepContext
from .stop import StopRequest
from .telling import Telling
from .world import Seen, WorldModel

__all__ = [
    "TICK_EVERY_S",
    "Act",
    "AgentInput",
    "BotLoop",
    "BotParts",
    "InputRefusedError",
    "Intent",
    "IntentLanes",
    "Lane",
    "LoopSettings",
    "Seen",
    "StateKeeper",
    "StepContext",
    "StopRequest",
    "Telling",
    "TrackerFeed",
    "Trigger",
    "WorldModel",
    "new_state_machine",
    "open_agent_input",
]
