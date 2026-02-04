#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Mechanic Command Book
=====================
A collection of all commands that Mechanic can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

import random
from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up


# List of key mappings

class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs

    HEX = 'a'
    MECHA_CARRIER = 't'
    MFL = 'e'
    ROLL_DICE = '0'

    # Skills

    SPLASH_F = 'x'
    HOMING_MISSILE = 'c'
    LINE_INFANTRY = 'z'
    ERDA_SHOWER = 'w'
    ROCK_N_SHOCK = 'f'
    RM7 = 's'
    BOTS_N_TOTS = 'q'
    SOL_JANUS = '9'
    MICRO_MISSILES = 'r'
    GROUND_ZERO = 'v'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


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
        press(Key.ROPE, 2, down_time=t.key_hold(1.0))
        t.sleep_after_rope()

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
        self.cd80_buff_time = 0
        self.cd250_buff_time = 0
        self.cd180_buff_time = 0
        self.cd360_buff_time = 0
        self.cd10_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press('h', 2, down_time=0.2)
            time.sleep(0.5)
            press(Key.GROUND_ZERO, 2, down_time=0.2)
            self.cd360_buff_time = time.time()
            time.sleep(6)
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            time.sleep(0.2)
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.7)
            self.wealth = time.time()

        if self.cd80_buff_time == 0 or now - self.cd80_buff_time \
            > 80:
            press(Key.HEX, 2, down_time=0.4)
            time.sleep(0.8)
            self.cd80_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ROLL_DICE, 2, down_time=0.4)
            # press(Key.SPIDER_EYE, 2, down_time=0.4)
            # press(Key.CREST_OF_SOLAR, 2, down_time=0.4)
            time.sleep(1)
            self.cd250_buff_time = now

        if self.cd180_buff_time == 0 or now - self.cd180_buff_time \
            > 180:
            press(Key.MECHA_CARRIER, 2, down_time=0.4)
            press(Key.MFL, 2, down_time=0.4)
            time.sleep(0.8)
            self.cd180_buff_time = now

        if self.cd360_buff_time == 0 or now - self.cd360_buff_time \
            > 360:
            press(Key.GROUND_ZERO, 2, down_time=0.4)
            time.sleep(6)
            self.cd360_buff_time = now
        
      
            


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


class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=0.4)
        time.sleep(1)

class Dash(Command):

    """Uses 'Dash' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1)
        press(self.direction, 1)
        time.sleep(0.1)

class RockAndShopTopAdjust(Command):
    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 70:
            time.sleep(0.2)
            Adjust(self.x, self.y).main()
            time.sleep(0.2)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            key_down('down')
            time.sleep(0.1)
            press(Key.JUMP, 1, down_time=0.3)
            key_up('down')
            time.sleep(0.4)
            press('left', 1)
            press('left', 1)
            time.sleep(0.3)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            self.cd_time = now


class RockAndShopDoubleTopAdjust(Command):
    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 70:
            time.sleep(0.2)
            Adjust(self.x, self.y).main()
            time.sleep(0.2)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            key_down('down')
            time.sleep(0.2)
            press(Key.JUMP, 1, down_time=0.5)
            time.sleep(0.8)
            press(Key.JUMP, 1, down_time=0.5)
            time.sleep(0.8)
            key_up('down')
            time.sleep(0.4)
            press('left', 1)
            press('left', 1)
            time.sleep(0.3)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            time.sleep(0.5)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            self.cd_time = now

class RM7(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 70:
            press(Key.RM7, 2, down_time=0.2)
            self.cd = now

class BotsNTots(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 70:
            press(Key.BOTS_N_TOTS, 2, down_time=0.2)
            self.cd = now

class JumpSplashF(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.FLASH_JUMP, 2)
        press(Key.SPLASH_F, 1)
        time.sleep(0.1)
        press(Key.HOMING_MISSILE, 1)
        key_up(self.direction)
        time.sleep(0.4)

class SplashF(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.SPLASH_F, 1, down_time=0.35)
        press(Key.HOMING_MISSILE, 1, down_time=0.25)
        key_up(self.direction)

class ErdaShower(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            self.cd60_buff_time = now

class SolJanus(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 25:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now

class MicroMissiles(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 25:
            press(Key.MICRO_MISSILES, 2, down_time=0.2)
            self.cd = now

class Infantry(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def main(self):
        press(Key.LINE_INFANTRY, 2, down_time=0.1)
        time.sleep(0.7)

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3)


class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 1, down_time=0.4)
        key_up('down')
        time.sleep(0.4)