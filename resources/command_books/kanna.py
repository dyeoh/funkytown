"""
Kanna Command Book
==================
A collection of all commands that a Kanna can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()     # After using a skill
    t.sleep_after_teleport()  # After teleporting
    t.direction_delay()       # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import teleport_step_factory
import time
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    Teleport as BaseTeleport, CooldownSkill, CooldownBuff, BuffEntry, DirectionalAttack
)
from src.common.vkeys import press, key_down, key_up
from src.common.action_types import ActionType

# List of key mappings
class Key:
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'

    # Buffs
    SEQUENCE_120 = 'q'
    SEQUENCE_60 = 'w'

    # Skills
    SHIKIGAMI = 'c'
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    ARDENT = 'n'


#########################
#       Commands        #
#########################

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Kanna uses teleport with double press for horizontal movement.
# Config: teleport_presses=2 because Kanna's teleport works better with 2 presses.
step = teleport_step_factory(Key.TELEPORT, teleport_presses=2)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Teleport for vertical movement."""
    VERTICAL_METHOD = 'teleport'


class Buff(CooldownBuff):
    """Uses each of Kanna's buffs on its own cooldown. Uses 'Haku Reborn'
    whenever it is available."""

    BUFFS = [
        BuffEntry(name='sequence_120', key=Key.SEQUENCE_120, cooldown=120, post_sleep=False),
        BuffEntry(name='sequence_60', key=Key.SEQUENCE_60, cooldown=60, post_sleep=False),
    ]


class ErdaShower(CooldownSkill):
    """Uses 'Erda Shower' (60s cooldown)."""
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 60


class SolJanus(CooldownSkill):
    """Uses 'Sol Janus' (60s cooldown)."""
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60

class Teleport(BaseTeleport):
    """
    Teleports in a given direction, jumping if specified.
    Uses step factory for consistent timing.
    """
    JUMP_KEY = Key.JUMP

class Shikigami(DirectionalAttack):
    """Uses 'Shikigami Haunting' once."""
    ATTACK_KEY = Key.SHIKIGAMI
    ATTACK_DOWN_TIME = 0.25