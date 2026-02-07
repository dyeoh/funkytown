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
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, JumpAttack, DirectionalAttack,
    CooldownSkill, JumpDown as BaseJumpDown, PressUp as BasePressUp,
)
from src.common.vkeys import press, key_down, key_up
from src.common.action_types import ActionType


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


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class JumpBladeFury(JumpAttack):
    """Performs a flash jump followed by Blade Fury attack."""
    ATTACK_KEY = Key.BLADE_FURY
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_COUNT = 2
    POST_DELAY = 0.50

class BladeFury(DirectionalAttack):
    """Uses 'BladeFury' once."""
    ATTACK_KEY = Key.BLADE_FURY
    ATTACK_COUNT = 2
    POST_DELAY = 0.35


class BladeTornado(Command):

    """Uses 'BladeTornado' once."""
    ACTION_TYPE = ActionType.SKILL
    POST_DELAY = 0.35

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
            self.cd = now
        
class KarmicFury(Command):

    """Uses 'BladeTornado' once."""
    ACTION_TYPE = ActionType.SKILL
    POST_DELAY = 0.35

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
            self.cd = now

class ErdaShower(CooldownSkill):
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class SolJanus(CooldownSkill):
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60
    SKILL_PRESSES = 1
    ACTION_TYPE = ActionType.SKILL

class PressUp(BasePressUp):
    """Uses 'Up' once."""
    pass

class JumpDown(BaseJumpDown):
    """Drops down through a platform."""
    JUMP_KEY = Key.JUMP