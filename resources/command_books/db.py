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

# Flash jump distance (approximate, in normalized screen units)
FLASH_JUMP_DISTANCE = 0.15

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Uses flash jump for longer distances, walks for short distances to avoid overshooting.
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # Handle vertical movement
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.JUMP, 1)
    
    # Handle horizontal movement - only flash jump if distance is large enough
    if direction in ['left', 'right']:
        if abs(d_x) > FLASH_JUMP_DISTANCE * 0.6:
            # Stage fright randomization
            if config.stage_fright and utils.bernoulli(0.75):
                time.sleep(utils.rand_float(0.075, 0.1))
            press(Key.FLASH_JUMP, 2)
        else:
            # Short distance - just walk
            time.sleep(0.15)
    


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self):
        """Use Rope to move upward."""
        press(Key.ROPE, 2, down_time=t.buff_delay())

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
            press(Key.WEALTH, 2, down_time=0.1)
            self.wealth = now

        if self.union_meso == 0 or now - self.union_meso \
            > 30.5 * 60:
            press(Key.UNION_MESO, 2, down_time=0.1)
            time.sleep(0.1)
            press(Key.UNION_LUCK, 2, down_time=0.1)
            time.sleep(0.1)
            press(Key.EXP_BUFF, 2, down_time=0.1)
            time.sleep(0.1)
            press(Key.DOUBLE_EXP, 2, down_time=0.1)
            self.union_meso = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 1)
            time.sleep(0.2)
            press(Key.CREST_OF_SOLAR, 1)
            time.sleep(0.2)
            self.cd250_buff_time = now

        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.FINAL_CUT, 1)
            time.sleep(0.3)
            self.cd90_buff_time = now


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.2)
        press(Key.FLASH_JUMP, 1)
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1)
        else:
            press(Key.FLASH_JUMP, 1)
        key_up(self.direction)
        time.sleep(0.2)


class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=0.4)
        time.sleep(1)

class JumpBladeFury(Command):

    """Uses 'JumpBladeFury' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.15)
        press(Key.FLASH_JUMP, 2)
        press(Key.BLADE_FURY, 2)
        key_up(self.direction)
        time.sleep(0.5)

class BladeFury(Command):

    """Uses 'BladeFury' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.BLADE_FURY, 2)
        key_up(self.direction)
        time.sleep(0.35)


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
            time.sleep(0.1)
            press(Key.BLADE_TORNADO, 1)
            key_up(self.direction)
            time.sleep(0.35)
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
            time.sleep(0.1)
            press(Key.KARMIC_FURY, 1)
            key_up(self.direction)
            time.sleep(0.35)
            self.cd = now

class ErdaShower(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            time.sleep(0.2)
            self.cd60_buff_time = now

class SolJanus(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 60:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            time.sleep(0.2)
            self.cd = now

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3) 

class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 2, down_time = 0.3) 	
        time.sleep(0.3)
        key_up('down')	