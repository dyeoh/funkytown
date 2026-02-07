#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Hayato Command Book
===================
A collection of all commands that Hayato can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory, rope_with_monitoring
import time
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, JumpAttack, DirectionalAttack,
    CooldownSkill, JumpDown as BaseJumpDown, PressUp as BasePressUp,
)
from src.common.vkeys import press, key_down, key_up

auto_tachyon_enabled = True


# List of key mappings

class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs
    AURA_WEAPON = '2'

    # Skills

    RAI_SANRENZAN = 'x'
    HYORU_GETSUKEN = 'c'
    ERDA_SHOWER = 'w'
    FALCONS_HONOR = 'a'
    TACHYON_SLASH = 's'
    SUMMERS_RAIN = '`'
    SUSANOO = 'q'
    SENGOKU_ALLY = 'z'
    GOD_OF_BLADES = '1'
    SOL_JANUS = 'j'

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
# Hayato uses standard flash jump with stage fright disabled (fast class).
step = flash_jump_step_factory(Key.FLASH_JUMP, stage_fright_enabled=False)
    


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
        self.falcon = 0
        self.cd120_buff_time = 0
        self.cdaura_weapon = 0
        self.cd90_buff_time = 0
        self.cd10min_buff_time = 0
        self.tachyon = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.TACHYON_SLASH, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(4.3, 4.7))
            self.tachyon = time.time()
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.TACHYON_SLASH, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(5.3, 5.7))
            self.tachyon = time.time()
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.skill_delay())
                time.sleep(utils.rand_float(0.5, 0.7))
            self.wealth = now

        if self.falcon == 0 or now - self.falcon \
            > 8:
            press(Key.FALCONS_HONOR, 2, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.9, 1.1))
            self.falcon = now

        if self.tachyon == 0 or now - self.tachyon \
            > 10:
            if(auto_tachyon_enabled == True):
                press(Key.TACHYON_SLASH, 2, down_time=t.skill_delay())
                time.sleep(utils.rand_float(0.6, 0.8))
            self.tachyon = now

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.SENGOKU_ALLY, 2, down_time=t.buff_delay())
            press(Key.SUMMERS_RAIN, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.9, 1.1))
            self.cd120_buff_time = now
        
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.6, 0.8))
            self.cdaura_weapon = now
        
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.GOD_OF_BLADES, 1, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.6, 0.8))
            self.cd90_buff_time = now

        if self.cd10min_buff_time == 0 or now - self.cd10min_buff_time \
            > 10 * 60:
            press('d', 1, down_time=t.buff_delay())
            self.cd10min_buff_time = now
        
      
            


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class JumpRaiSanrenzan(JumpAttack):
    """Performs a flash jump followed by Rai Sanrenzan attack."""
    ATTACK_KEY = Key.RAI_SANRENZAN
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)

class RaiSanrenzan(DirectionalAttack):
    """Uses 'RaiSanrenzan' once."""
    ATTACK_KEY = Key.RAI_SANRENZAN
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)


class HyoruGetsuken(DirectionalAttack):
    """Uses 'HyoruGetsuken' once."""
    ATTACK_KEY = Key.HYORU_GETSUKEN

class TachyonSlash(Command):

    """Uses 'SplashF' once."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        if(auto_tachyon_enabled == False):
                key_down(self.direction)
                t.sleep_normal()
                press(Key.TACHYON_SLASH, 1, down_time=t.skill_delay())
                key_up(self.direction)
        
        

class Susanoo(CooldownSkill):
    """Susanoo buff (120s cooldown)."""
    SKILL_KEY = Key.SUSANOO
    COOLDOWN = 120
    ACTION_TYPE = ActionType.BUFF

class SengokuAlly(CooldownSkill):
    """Sengoku Ally buff (120s cooldown)."""
    SKILL_KEY = Key.SENGOKU_ALLY
    COOLDOWN = 120
    ACTION_TYPE = ActionType.BUFF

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
    pass