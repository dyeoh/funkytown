"""
Luminous Command Book
=====================
A collection of all commands that Luminous can use to interact with the game.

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
    Teleport as BaseTeleport, CooldownSkill,
    UpJump as BaseUpJump, PressUp as BasePressUp,
)
from src.common.vkeys import press, key_down, key_up
from src.common.action_types import ActionType


# List of key mappings
class Key:
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'

    # Buffs
    TELEPORT_MASTERY = '8'
    OVERLOAD_MANA = '9'
    SHADOW_SHELL = '0'
    SEQUENCE = 'r'

    # Skills
    REFLECTION = 'c'
    APOCALYPSE = 'a'
    DEATH_SCYTHE = 'f'
    TWILIGHT_NOVA = 'a'

    #Summons
    GATE_OF_TRUTH = 's'
    PUNISHING_RESONATOR = 'w'
    ARACHNID = '3'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
#########################

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Luminous uses standard mage teleport (single press).
step = teleport_step_factory(Key.TELEPORT)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Teleport for vertical movement."""

    def _move_up(self, target_y=None):
        """
        Use Teleport to move upward.
        
        Args:
            target_y: Target Y position (unused for teleport - instant movement)
        """
        Teleport('up').main()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Uses each of Kanna's buffs once. Uses 'Haku Reborn' whenever it is available."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self):
        super().__init__(locals())
        self.wealth = 0
        self.sequence = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            toggle_buffs = [Key.TELEPORT_MASTERY, Key.OVERLOAD_MANA, Key.SHADOW_SHELL]
            for buff in toggle_buffs:
                press(buff, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.35, 0.45))
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.DEATH_SCYTHE, 1, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.35, 0.45))
            press(Key.TWILIGHT_NOVA, 1, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.35, 0.45))
            time.sleep(utils.rand_float(4.3, 4.7))
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.6, 0.8))
            self.wealth = time.time()

        if self.sequence == 0 or now - self.sequence \
            > 120:
            press(Key.SEQUENCE, 1, down_time=t.skill_delay())
            t.sleep_fast()
            press(Key.GATE_OF_TRUTH, 1, down_time=t.skill_delay())
            t.sleep_fast()
        


class Teleport(BaseTeleport):
    """
    Teleports in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    JUMP_KEY = Key.JUMP


class Reflection(Command):
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction) if direction is not None else None

    def main(self):
        if(self.direction is not None):
            key_down(self.direction)
            time.sleep(t.direction_delay())
        press(Key.REFLECTION, 1, down_time=t.skill_delay())
        if(self.direction is not None):
            key_up(self.direction)

class UpJump(BaseUpJump):
    """Performs an upward jump."""
    pass

class Fountain(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 50:
            press(Key.FOUNTAIN, 2, down_time=t.skill_delay()) 
            self.cd = now  

class ErdaShower(CooldownSkill):
    """Uses 'Erda Shower' (60s cooldown)."""
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 60

class SolJanus(CooldownSkill):
    """Uses 'Sol Janus' (60s cooldown)."""
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' once."""
    ACTION_TYPE = ActionType.BUFF

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 180:
            press(Key.ARACHNID, 2, down_time=t.skill_delay())
            self.cd = now

class PressUp(BasePressUp):
    """Presses the up key briefly."""
    pass