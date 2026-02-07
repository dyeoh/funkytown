"""
Paladin Command Book
====================
A collection of all commands that Paladin can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory, rope_with_monitoring, do_flash_jump
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up
from src.common.action_types import ActionType


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space'

    # Buffs
    BLESSED_HAMMER = 'a'
    UPPER_CHARGE = 'z'
    HOLY_UNITY = 'q'
    HEAL = 'u'
    AURA_WEAPON = '2'

    # Skills
    DIVINE_CHARGE = 'x' 
    MIGHTY_MJOLNIR = 's'
    SANCTUARY = "v"
    ROPE = 'alt'

    #Summons
    ARACHNID = 'r'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    WEALTH_POTION = 'y'
    UNION_MESO = '7'


#########################
#       Commands        #
#########################

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Paladin uses flash jump horizontally, Upper Charge for vertical movement.
# flash_jump_gap=0.09 adds delay between presses for more reliable registration.

def _upper_charge_up():
    """Custom vertical movement using Upper Charge."""
    press(Key.UPPER_CHARGE, 1)

step = flash_jump_step_factory(
    Key.FLASH_JUMP,
    custom_vertical_up=_upper_charge_up,
    flash_jump_gap=0.09
)

class UpperCharge(Command):
    ACTION_TYPE = ActionType.SKILL
    POST_DELAY = 1.50

    def main(self):
        t.sleep_fast()
        press(Key.UPPER_CHARGE, 1, down_time=t.key_hold(0.5))


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self, target_y=None):
        """Use Rope Connect with active position monitoring."""
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.ROPE)

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):

    """Uses each of Adele's buffs once."""

    ACTION_TYPE = ActionType.RAW

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0
        self.cd12_buff_time = 0
        self.cd250_buff_time = 0
        self.cdaura_weapon = 0
        self.cd90_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.SANCTUARY, 2, down_time=t.buff_delay())
            press(Key.MIGHTY_MJOLNIR, 2, down_time=t.buff_delay())
            press('8', 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(1.8, 2.2))
            press(Key.HEAL, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(1.8, 2.2))
            self.cd12_buff_time = time.time()
            self.pre_buff_enabled = False

        now = time.time()
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.skill_delay())
                t.sleep_normal()
            self.wealth = now
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.HOLY_UNITY, 3, down_time=t.buff_delay())
            t.sleep_fast()
            self.cd90_buff_time = now
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 60:
            press(Key.BLESSED_HAMMER, 3, down_time=t.buff_delay())
            press(Key.HEAL, 3, down_time=t.buff_delay())
            t.sleep_fast()
            self.cd60_buff_time = now
        if self.cd12_buff_time == 0 or now - self.cd12_buff_time \
            > 10:
            press(Key.MIGHTY_MJOLNIR, 2, down_time=t.buff_delay())
            press(Key.SANCTUARY, 2, down_time=t.buff_delay())
            t.sleep_fast()
            self.cd12_buff_time = now
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=t.buff_delay())
            t.sleep_fast()
            self.cd250_buff_time = now
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=t.buff_delay())
            t.sleep_fast()
            self.cdaura_weapon = now
			
class FlashJump(Command):
    """Performs a flash jump in the given direction."""

    ACTION_TYPE = ActionType.FLASH_JUMP

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.035)
        do_flash_jump(Key.FLASH_JUMP)
        key_up(self.direction)


class DivineCharge(Command):
    """Attacks using 'CruelStab' in a given direction."""

    ACTION_TYPE = ActionType.ATTACK
    POST_DELAY = 0.20

    def __init__(self, direction, attacks=2, repetitions=1):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)

    def main(self):
        t.sleep_fast()
        key_down(self.direction)
        t.sleep_fast()
        if config.stage_fright and utils.bernoulli(0.7):
            time.sleep(utils.rand_float(0.1, 0.3))
        for _ in range(self.repetitions):
            press(Key.DIVINE_CHARGE, self.attacks, down_time=t.key_hold(0.6))
        key_up(self.direction)

class JumpDivineCharge(Command):
    """Performs a flash jump followed by Divine Charge attack."""

    ACTION_TYPE = ActionType.JUMP_ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        do_flash_jump(Key.FLASH_JUMP)
        t.sleep_fast()
        press(Key.DIVINE_CHARGE, 1, down_time=t.skill_delay())
        key_up(self.direction)


class BlessedHammer(Command):
    """Uses 'MesoExplosion' once."""

    ACTION_TYPE = ActionType.SKILL

    def main(self):
        press(Key.BLESSED_HAMMER, 1, up_time=0.05)

class MightyMjolnir(Command):
    """Uses 'MightyMjolnir' once."""

    ACTION_TYPE = ActionType.SKILL

    def main(self):
        press(Key.MIGHTY_MJOLNIR, 3, down_time=t.skill_delay())
		
class Sanctuary(Command):
    """Uses 'Sanctuary' once."""

    ACTION_TYPE = ActionType.SKILL

    def main(self):
        press(Key.SANCTUARY, 3, down_time=t.skill_delay())

class ErdaShower(Command):
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            self.cd60_buff_time = now

class SolJanus(Command):
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:  # 60 second cooldown
            press(Key.SOL_JANUS, 1, down_time=t.skill_delay())
            self.cd = now


class JumpDown(Command):
    """Uses 'Up' once."""

    ACTION_TYPE = ActionType.DROP

    def main(self):
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 2, down_time=t.key_hold(0.3))
        t.sleep_fast()
        key_up('down')

class PressUp(Command):
    """Uses 'Up' once."""

    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        press('up', 2, down_time=t.key_hold(0.3))