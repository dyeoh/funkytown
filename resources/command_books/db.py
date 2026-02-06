#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Dual Blade Command Book
=======================
A collection of all commands that Dual Blade can use to interact with the game.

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
from src.common.movement import flash_jump_step_factory, rope_with_monitoring
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up


# List of key mappings

class Key:

    # Movement

    JUMP = 'x'
    FLASH_JUMP = 'x'
    ROPE = 'f'

    # Buffs
    FINAL_CUT = 'end'

    # Skills
    BLADE_FURY = 'v'
    BLADE_TORNADO = 'q'
    KARMIC_FURY = 'w'
    SUDDEN_RAID = 'pagedown'

    #Summons
    ARACHNID = '8'
    CREST_OF_SOLAR = '9'
    ERDA_SHOWER = 'o'
    SOL_JANUS = 'pageup'

    #Potions
    WEALTH = '2'
    UNION_MESO = '3'
    UNION_LUCK = '4'
    EXP_BUFF = '5'
    DOUBLE_EXP = '6'
    


#########################
#       Commands        #
######################## # d

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Dual Blade uses standard flash jump with stage fright.
step = flash_jump_step_factory(Key.FLASH_JUMP)
    


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self, target_y=None):
        """Use Rope Connect with active position monitoring."""
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.JUMP)

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):

    """Uses each of Adele's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.wealth = 0
        self.union_meso = 0
        self.cd90_buff_time = 0
        self.cd250_buff_time = 0

    def main(self):
        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 7210:
            press(Key.WEALTH, 2, down_time=t.buff_delay())
            self.wealth = now

        if self.union_meso == 0 or now - self.union_meso \
            > 30.5 * 60:
            press(Key.UNION_MESO, 2, down_time=t.buff_delay())
            t.sleep_fast()
            press(Key.UNION_LUCK, 2, down_time=t.buff_delay())
            t.sleep_fast()
            press(Key.EXP_BUFF, 2, down_time=t.buff_delay())
            t.sleep_fast()
            press(Key.DOUBLE_EXP, 2, down_time=t.buff_delay())
            self.union_meso = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 1, down_time=t.skill_delay())
            t.sleep_normal()
            press(Key.CREST_OF_SOLAR, 1, down_time=t.skill_delay())
            t.sleep_normal()
            self.cd250_buff_time = now

        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.FINAL_CUT, 1, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.25, 0.35))
            self.cd90_buff_time = now


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_normal()
        press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        else:
            press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        key_up(self.direction)
        t.sleep_normal()


class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=t.key_hold(0.4))
        time.sleep(utils.rand_float(0.9, 1.1))

class JumpBladeFury(Command):

    """Uses 'JumpBladeFury' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(utils.rand_float(0.1, 0.2))
        press(Key.FLASH_JUMP, 2, down_time=t.skill_delay())
        press(Key.BLADE_FURY, 2, down_time=t.skill_delay())
        key_up(self.direction)
        time.sleep(utils.rand_float(0.45, 0.55))

class BladeFury(Command):

    """Uses 'BladeFury' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        press(Key.BLADE_FURY, 2, down_time=t.skill_delay())
        key_up(self.direction)
        time.sleep(utils.rand_float(0.3, 0.4))


class BladeTornado(Command):

    """Uses 'BladeTornado' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.cd = 0
        self.direction = settings.validate_arrows(direction)

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 12:
            key_down(self.direction)
            t.sleep_fast()
            press(Key.BLADE_TORNADO, 1, down_time=t.skill_delay())
            key_up(self.direction)
            time.sleep(utils.rand_float(0.3, 0.4))
            self.cd = now
        
class KarmicFury(Command):

    """Uses 'BladeTornado' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.cd = 0
        self.direction = settings.validate_arrows(direction)

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 10:
            key_down(self.direction)
            t.sleep_fast()
            press(Key.KARMIC_FURY, 1, down_time=t.skill_delay())
            key_up(self.direction)
            time.sleep(utils.rand_float(0.3, 0.4))
            self.cd = now

class ErdaShower(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            t.sleep_normal()
            self.cd60_buff_time = now

class SolJanus(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 60:
            press(Key.SOL_JANUS, 2, down_time=t.skill_delay())
            t.sleep_normal()
            self.cd = now

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time=t.key_hold(0.3)) 

class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        t.sleep_normal()
        press(Key.JUMP, 2, down_time=t.key_hold(0.3))
        time.sleep(utils.rand_float(0.25, 0.35))
        key_up('down')	