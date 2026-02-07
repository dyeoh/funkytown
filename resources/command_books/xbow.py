#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Marksman/Crossbow Command Book
==============================
A collection of all commands that Marksman can use to interact with the game.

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
    ROPE = 'alt'

    # Buffs

    SEQUENCE = 'w'

    # Skills

    PIERCING = 'x'
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'
    ARROW_ILLUSION = 'b'
    SPIDER_EYE = '9'
    CREST_OF_SOLAR = '0'
    FREEZER = 'page up'
    SWIFT_SURGE = 'v'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
######################## # d

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Marksman uses standard flash jump with stage fright.
step = flash_jump_step_factory(Key.FLASH_JUMP)
    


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
        self.cd360_buff_time = 0
        self.cd120_buff_time = 0
        self.cd250_buff_time = 0
        self.union_meso = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press('8', 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.4, 0.6))
            press(Key.SPIDER_EYE, 2, down_time=t.buff_delay())
            press(Key.CREST_OF_SOLAR, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(2.8, 3.2))
            self.cd250_buff_time = time.time()
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=utils.rand_float(0.15, 0.25))
                time.sleep(utils.rand_float(0.4, 0.6))
            self.wealth = time.time()

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.SEQUENCE, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.7, 0.9))
            self.cd120_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.SPIDER_EYE, 2, down_time=t.buff_delay())
            press(Key.CREST_OF_SOLAR, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.9, 1.1))
            self.cd250_buff_time = now

        if self.cd360_buff_time == 0 or now - self.cd360_buff_time \
            > 360:
            press(Key.FREEZER, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.7, 0.9))
            self.cd360_buff_time = now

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


class Dash(Command):

    """Uses 'Dash' once."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=utils.rand_float(0.08, 0.12))
        press(Key.SWIFT_SURGE, 1, down_time=t.skill_delay())

class JumpPiercing(Command):
    """Performs a flash jump followed by Piercing attack."""
    ACTION_TYPE = ActionType.JUMP_ATTACK
    POST_DELAY = 0.60

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        do_flash_jump(Key.FLASH_JUMP, presses=3)  # Triple flash jump
        press(Key.PIERCING, 1, down_time=utils.rand_float(0.30, 0.40))
        key_up(self.direction)

class Piercing(Command):

    """Uses 'Piercing' once."""
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        press(Key.PIERCING, 1, down_time=utils.rand_float(0.30, 0.40))
        key_up(self.direction)

class ErdaShower(Command):

    """Uses 'ErdaShower' once."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=utils.rand_float(0.15, 0.25))
            self.cd60_buff_time = now

class SolJanus(Command):

    """x 
    Sol Janus
    """
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 60:
            press(Key.SOL_JANUS, 2, down_time=utils.rand_float(0.15, 0.25))
            self.cd = now

class ArrowIllusion(Command):

    """
    Arrow Illusion
    """
    ACTION_TYPE = ActionType.SUMMON
    POST_DELAY = 0.80

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 30:
            press(Key.ARROW_ILLUSION, 2, down_time=utils.rand_float(0.15, 0.25))
            self.cd = now

class PressUp(Command):
    """Uses 'Up' once."""
    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        press('up', 2, down_time=utils.rand_float(0.25, 0.35))


class JumpDown(Command):
    """Uses 'Up' once."""
    ACTION_TYPE = ActionType.DROP

    def main(self):
        key_down('down')
        time.sleep(utils.rand_float(0.15, 0.25))
        press(Key.JUMP, 1, down_time=t.buff_delay())
        key_up('down')