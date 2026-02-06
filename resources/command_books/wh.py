#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Wild Hunter Command Book
========================
A collection of all commands that Wild Hunter can use to interact with the game.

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
from src.common.movement import flash_jump_step_factory, rope_with_monitoring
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

    END = 'end'
    HOME = 'home'
    PG_DWN = 'pagedown'
    PG_UP = 'pageup'

    # Skills

    WAB = 'x'
    GRENADE = 'c'
    ERDA_SHOWER = 'w'
    DRILL_CONTAINER = '`'
    DASH = 'v'
    POTION = 'd'
    LINE_INFANTRY = 'z'
    CALL_HUNTER = 'q'
    ASSISTANT_HUNTING_UNIT = 'delete'
    SPIDER_EYE = 'r'
    JAGUAR_RUSH = '4'
    CREST_OF_SOLAR = 'l'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = '9'
    DOUBLE_EXP = '0'


#########################
#       Commands        #
######################## # d

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Wild Hunter uses standard flash jump with stage fright.
step = flash_jump_step_factory(Key.FLASH_JUMP)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def main(self):
        key_up(Key.WAB)
        super().main()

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

    def __init__(self):
        super().__init__(locals())
        self.cd120_buff_time = 0
        self.cd250_buff_time = 0
        self.cd150_buff_time = 0
        self.cd10_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            key_up(Key.WAB)
            press('j', 1, down_time=t.buff_delay())
            t.sleep_normal()
            press('8', 1, down_time=t.buff_delay())
            self.pre_buff_enabled = False

        now = time.time()

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            key_up(Key.WAB)
            press(Key.PG_UP, 1, down_time=t.buff_delay())
            press(Key.HOME, 1, down_time=t.buff_delay())
            press(Key.END, 1, down_time=t.buff_delay())
            press('t', 1, down_time=t.buff_delay())
            press(Key.PG_DWN, 2, down_time=t.skill_delay())
            self.cd120_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            key_up(Key.WAB)
            press(Key.SPIDER_EYE, 2, down_time=t.buff_delay())
            press(Key.CREST_OF_SOLAR, 2, down_time=t.buff_delay())
            self.cd250_buff_time = now

        if self.cd150_buff_time == 0 or now - self.cd150_buff_time \
            > 150:
            key_up(Key.WAB)
            press('q', 2, down_time=t.buff_delay())
            self.cd150_buff_time = now

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            key_up(Key.WAB)
            t.sleep_fast()
            press('a', 1, down_time=t.skill_delay())
            time.sleep(utils.rand_float(5.4, 5.6))
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.skill_delay())
                time.sleep(utils.rand_float(0.65, 0.75))
            self.wealth = time.time()

        # if self.cd10_buff_time == 0 or now - self.cd10_buff_time \
        #     > 12:
        #     key_up(Key.WAB)
        #     press('a', 1, down_time=0.1)
        #     self.cd10_buff_time = now

            


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        # key_up(Key.WAB)
        # key_down(Key.WAB)
        key_down(self.direction)
        t.sleep_fast()
        press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        else:
            press(Key.FLASH_JUMP, 1, down_time=t.skill_delay())
        key_up(self.direction)
        # key_up(Key.WAB)


class Teleport(Command):

    """
    Teleports in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(
        self,
        direction,
        orientation,
        jump='False',
        ):

        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.orientation = settings.validate_arrows(orientation)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 3
        time.sleep(utils.rand_float(0.04, 0.06))
        if self.direction in ['up', 'down']:
            num_presses = 2
        if self.direction != 'up':
            key_down(self.direction)
            key_down(self.orientation)
            time.sleep(utils.rand_float(0.04, 0.06))
        if self.jump:
            if self.direction == 'down':
                press(Key.JUMP, 3, down_time=t.skill_delay())
            else:
                press(Key.JUMP, 1, down_time=t.skill_delay())
        if self.direction == 'up':
            key_down(self.direction)
            key_down(self.orientation)
            time.sleep(utils.rand_float(0.04, 0.06))
        time.sleep(utils.rand_float(0.28, 0.32))
        press(Key.TELEPORT, num_presses, down_time=t.skill_delay())
        time.sleep(utils.rand_float(0.95, 1.05))
        key_up(self.direction)
        key_up(self.orientation)
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class Rope(Command):

    """Uses 'Storm' once."""

    def main(self):
        press(Key.ROPE, 2, down_time=t.key_hold(0.8))
        # time.sleep(0.5)

class AHU(Command):

    """Uses 'Storm' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=t.buff_delay())
        t.sleep_fast()
        press(Key.ASSISTANT_HUNTING_UNIT, 1, down_time=utils.rand_float(0.32, 0.38))

class ErdaShower(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd120_buff_time = 0
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            key_down('down')
            t.sleep_fast()
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            key_up('down')
            self.cd60_buff_time = now
        press(Key.GRENADE, 1, down_time=t.key_hold(0.5))
        # press('right', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('left', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('right', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('left', 1, up_time=1)
        # time.sleep(0.2)
        press(Key.GRENADE, 1, down_time=t.key_hold(0.5))
        # if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
        #     > 120:
        #     press(Key.PG_DWN, 1, down_time=0.55)
        #     self.cd120_buff_time = now
        # press('b', 1, down_time=0.35)


class DrillContainer(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=utils.rand_float(0.22, 0.28))
        press(Key.DRILL_CONTAINER, 2, down_time=t.skill_delay())

class Infantry(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def main(self):
        press(Key.LINE_INFANTRY, 2, down_time=t.skill_delay())

class CALL_HUNTER(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """
    def __init__(self):
        super().__init__(locals())
        self.cd_time = 0

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 60:
            press(Key.CALL_HUNTER, 2, down_time=utils.rand_float(0.28, 0.32))
            self.cd_time = now
        
class Dash(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.DASH)
        press(Key.DASH, 1, down_time=t.buff_delay())
         


class WAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.WAB)
        key_down(Key.WAB)
        time.sleep(utils.rand_float(0.22, 0.28))
        key_up(Key.WAB)

class KeyDownWAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_down(Key.WAB)

class KeyUpWAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.WAB)

class Grenade(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        press(Key.GRENADE, 2, down_time=t.skill_delay())

class RAND_EXPRESSION(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        exp = random.randrange(1, 5)	
        key_down('f%d' % exp)
        
class JaguarRush(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_up(Key.WAB)
        press(self.direction, 1, down_time=t.buff_delay())
        press(Key.JAGUAR_RUSH, 1, down_time=t.buff_delay())