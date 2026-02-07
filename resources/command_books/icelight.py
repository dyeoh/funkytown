"""
Ice Lightning Command Book
==========================
A collection of all commands that Ice Lightning can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()     # After using a skill
    t.sleep_after_teleport()  # After teleporting
    t.direction_delay()       # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import teleport_step_factory
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up


# List of key mappings
class Key:
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'

    # Buffs
    MEDITATION = 'page up'
    ELQUINES = 'page down'
    MAPLE_WARRIOR = 'u'
    HOLY_SYMBOL = 'home'
    INFINITY = 'shift'
    INFINITY_TWO = 'delete'
    SPEED_INFUSION = '4'

    # Skills
    CHAIN_LIGHTNING = 'c'
    THUNDER_BREAK = 'v'
    ICE_AGE = 'q'
    BLIZZARD = 'f'
    COLD_EMBRACE = 'r'
    THUNDER_SPEAR = 'e'
    ICE_AURA = '2'
    ERDA_SHOWER = 'h'
    FROZEN_ORB = 'a'
    SOL_JANUS = 'j'
    FROZEN_LIGHTNING = 't'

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
# Ice/Lightning uses standard mage teleport (single press).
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
        self.buff_time = 0
        self.wealth = 0
        self.cd60_buff_time = 0
        self.cd45_buff_time = 0
        self.cd180_buff_time = 0
        self.cd360_buff_time = 0
        self.infinity_2 = 0
        self.infinity_1 = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [ Key.ELQUINES ]
        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            t.sleep_normal()
            press(Key.FROZEN_LIGHTNING, 3, down_time=t.skill_delay())
            time.sleep(utils.rand_float(5.3, 5.7))
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.4, 0.6))
            self.wealth = time.time()
        
        if self.pre_buff_enabled:
            now = time.time()
            toggle_buffs = ['3', '8', '9', '0']
            for buff in toggle_buffs:
                press(buff, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.35, 0.45))
            self.pre_buff_enabled = False
        
        if self.buff_time == 0 or now - self.buff_time > 243:
            for key in buffs:
                press(key, 2, down_time=t.buff_delay())
            self.buff_time = now
        if self.infinity_2 == 0 or now - self.infinity_2 > 250:
            press(Key.INFINITY_TWO, 3, down_time=t.skill_delay())
            self.infinity_2 = now
        if now - self.infinity_2 > 80 and now - self.infinity_2 < 100:
            if self.infinity_1 == 0 or now - self.infinity_1 > 182:
                press(Key.INFINITY, 3, down_time=t.skill_delay())
                self.infinity_1 = now
        if self.cd45_buff_time == 0 or now - self.cd45_buff_time > 48:
            press(Key.BLIZZARD, 2, down_time=t.skill_delay())
            self.cd45_buff_time = now



class Teleport(Command):
    """
    Teleports in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    ACTION_TYPE = ActionType.RAW

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        x, y = config.player_pos
        # Handle jump for platform dropping
        if self.jump and self.direction == 'down':
            press(Key.JUMP, 1, down_time=0.1)
        elif self.jump:
            press(Key.JUMP, 1)
        # Use step factory for teleport
        if self.direction == 'left':
            step('left', (x - 0.5, y))
        elif self.direction == 'right':
            step('right', (x + 0.5, y))
        elif self.direction == 'up':
            step('up', (x, y - 0.5))
        else:
            step('down', (x, y + 0.5))
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class ChainLightning(Command):
    """Attacks using 'Chain Lightning' in a given direction."""
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction

    def main(self):
        valid_direction = self.direction == 'right' or self.direction == 'left'
        if valid_direction:
            t.sleep_fast()
            key_down(self.direction)
            t.sleep_fast()
        press(Key.CHAIN_LIGHTNING, 1, down_time=t.skill_delay())
        t.sleep_fast()
        if valid_direction:
            key_up(self.direction)

class FrozenOrb(Command):
    """Attacks using 'Chain Lightning' in a given direction."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction

    def main(self):
        valid_direction = self.direction == 'right' or self.direction == 'left'
        if valid_direction:
            t.sleep_fast()
            key_down(self.direction)
            t.sleep_fast()
        press(Key.FROZEN_ORB, 2, down_time=t.skill_delay())
        t.sleep_normal()
        if valid_direction:
            key_up(self.direction)


class ThunderBreak(Command):
    """Uses 'Tengu Strike' once."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 40:
            valid_direction = self.direction == 'right' or self.direction == 'left'
            if valid_direction:
                t.sleep_fast()
                key_down(self.direction)
                t.sleep_fast()
            press(Key.THUNDER_BREAK, 2, down_time=t.skill_delay())
            if valid_direction:
                key_up(self.direction)
            self.cd = now


class ColdEmbrace(Command):
    """Uses 'Tengu Strike' once."""
    ACTION_TYPE = ActionType.BUFF

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 120:
            press(Key.COLD_EMBRACE, 2, down_time=t.skill_delay())
            self.cd = now

class IceAge(Command):
    """Uses 'Tengu Strike' once."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ICE_AGE, 2, down_time=t.skill_delay())
            self.cd = now

class Blizzard(Command):
    """Uses 'Tengu Strike' once."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 45:
            press(Key.BLIZZARD, 2, down_time=t.skill_delay())
            self.cd = now

class UpJump(Command):
    """Uses 'Tengu Strike' once."""
    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        t.sleep_fast()
        key_down('up')
        press(Key.JUMP, 2, down_time=t.key_hold(0.3))
        key_up('up')    

class ThunderSpearTurret(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 30:
            press(Key.THUNDER_SPEAR, 2, down_time=t.skill_delay())
            self.cd = now  

class ErdaShower(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            t.sleep_fast()
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            self.cd = now  

class SolJanus(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            t.sleep_fast()
            press(Key.SOL_JANUS, 2, down_time=t.skill_delay())
            self.cd = now  


class IceAuraTurret(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            t.sleep_fast()
            key_down('down')
            t.sleep_normal()
            press(Key.ICE_AURA, 2, down_time=t.skill_delay())
            key_up('down')  
            self.cd = now  

class PressUp(Command):
    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        t.sleep_fast()
        press('up', 2, down_time=t.skill_delay())
