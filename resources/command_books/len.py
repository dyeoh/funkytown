"""
Lynn Command Book
=================
A collection of all commands that Lynn can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory
from src.routine.components import (
    Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, CooldownSkill, CooldownBuff, BuffEntry,
    JumpDown as BaseJumpDown,
    KeyDownMob as BaseKeyDownMob, KeyUpMob as BaseKeyUpMob,
)
from src.common.action_types import ActionType


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space'

    # Buffs
    SEQUENCE = 'e'

    # Skills
    PLUM_BLOSSOM = 'x' 
    ARTFUL_BLADE = 'a'
    LOST_SOUL = "s"
    ROPE = 'alt'

    #Summons
    ARACHNID = 'r'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    WEALTH_POTION = 'y'
    UNION_MESO = '7'


# Keys held continuously during mobbing (auto-released before Buff/Adjust/Rune)
MOBBING_KEYS = [Key.PLUM_BLOSSOM]


#########################
#       Commands        #
#########################

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Lynn uses standard flash jump with stage fright.
step = flash_jump_step_factory(Key.FLASH_JUMP)

class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    pass


class Buff(CooldownBuff):
    """Uses each of Leinhart's buffs on its own cooldown."""

    BUFFS = [
        BuffEntry(name='lost_soul', key=Key.LOST_SOUL, cooldown=30 * 60, repeat=2, extra_sleep=5.0),
        BuffEntry(name='sequence', key=Key.SEQUENCE, cooldown=120, presses=1),
        BuffEntry(name='arachnid', key=Key.ARACHNID, cooldown=250, down_time=t.key_hold(0.5)),
    ]


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class KeyDownPB(BaseKeyDownMob):
    """Starts holding the Plum Blossom mobbing key."""
    MOB_KEY = Key.PLUM_BLOSSOM

class KeyUpPB(BaseKeyUpMob):
    """Stops holding the Plum Blossom mobbing key."""
    MOB_KEY = Key.PLUM_BLOSSOM

class ArtfulBlade(CooldownSkill):
    """Uses 'Artful Blade' (10s cooldown)."""
    SKILL_KEY = Key.ARTFUL_BLADE
    COOLDOWN = 10
    ACTION_TYPE = ActionType.SKILL

class ErdaShower(CooldownSkill):
    """Uses 'Erda Shower' (56s cooldown)."""
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class SolJanus(CooldownSkill):
    """Uses 'Sol Janus' (60s cooldown)."""
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60


class JumpDown(BaseJumpDown):
    """Drops down through a platform."""
    pass