#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Demon Avenger Command Book
==========================
A collection of all commands that Demon Avenger can use to interact with the game.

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
import cv2

DEMON_FRENZY_ICON = cv2.imread('assets/skills/demon_frenzy.png', 0)

# List of key mappings

class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs
    AURA_WEAPON = '2'
    DEMON_FRENZY = '1'
    DIMENSION_SWORD = 's'

    # Skills

    MOONLIGHT_SLASH = 'x'
    EXCEED_EXECUTION = 'c'
    SHIELD_CHASING = 'ctrl'
    THOUSAND_SWORD = 'f'
    

    #Summons
    ARACHNID = 'r'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'j'
    MASTEMA = 'z'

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
# Demon Avenger uses standard flash jump with stage fright.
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
        self.shield = 0
        self.cd120_buff_time = 0
        self.cdaura_weapon = 0
        self.cd90_buff_time = 0
        self.cd10min_buff_time = 0
        self.cd10_buff_time = 0
        self.cd250_buff_time = 0
        self.thousand_sword_cd = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.THOUSAND_SWORD, 2, down_time=t.skill_delay())
            self.thousand_sword_cd = time.time()
            time.sleep(utils.rand_float(3.3, 3.7))
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            t.sleep_fast()
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.6, 0.8))
            self.wealth = time.time()

        if self.shield == 0 or now - self.shield \
            > 6:
            press(Key.SHIELD_CHASING, 2, down_time=t.skill_delay())
            t.sleep_fast()
            self.shield = now

        if self.thousand_sword_cd == 0 or now - self.thousand_sword_cd \
            > 8:
            press(Key.THOUSAND_SWORD, 2, down_time=t.skill_delay())
            t.sleep_fast()
            self.thousand_sword_cd = now

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.MASTEMA, 2, down_time=t.buff_delay())
            press(Key.DIMENSION_SWORD, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.6, 0.8))
            self.cd120_buff_time = now
        
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=t.buff_delay())
            t.sleep_fast()
            self.cdaura_weapon = now

        if self.cd10min_buff_time == 0 or now - self.cd10min_buff_time \
            > 10 * 60:
            press('d', 1, down_time=t.buff_delay())
            self.cd10min_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=t.key_hold(0.5))
            t.sleep_fast()
            self.cd250_buff_time = now
        
        if self.cd10_buff_time == 0 or now - self.cd10_buff_time \
            > 10:
            try:
                frame = config.capture.frame
                demon_frenzy_icon = utils.multi_match(frame[:frame.shape[0] // 8, :], DEMON_FRENZY_ICON, threshold=1)
                min(demon_frenzy_icon, key=lambda p: p[0])
            except:
                press(Key.DEMON_FRENZY, 1, down_time=t.buff_delay())
                t.sleep_fast()
                self.cd10_buff_time = now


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


class JumpMoonlightSlash(Command):
    """Performs a flash jump followed by Moonlight Slash attack."""
    ACTION_TYPE = ActionType.JUMP_ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(utils.rand_float(0.12, 0.18))
        do_flash_jump(Key.FLASH_JUMP)
        t.sleep_fast()
        press(Key.MOONLIGHT_SLASH, 1, down_time=t.skill_delay())
        key_up(self.direction)

class MoonlightSlash(Command):

    """Uses 'SplashF' once."""
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        press(Key.MOONLIGHT_SLASH, 2, down_time=t.skill_delay())
        key_up(self.direction)


class ExceedExecution(Command):

    """Uses 'SplashF' once."""
    ACTION_TYPE = ActionType.ATTACK
    POST_DELAY = 0.20

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        press(Key.EXCEED_EXECUTION, 1, down_time=t.key_hold(0.35))
        key_up(self.direction)
        

class Susanoo(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    ACTION_TYPE = ActionType.BUFF

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 120:
            press(Key.SUSANOO, 2, down_time=t.skill_delay())
            self.cd = now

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
    ACTION_TYPE = ActionType.SKILL

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:  # 60 second cooldown
            press(Key.SOL_JANUS, 1, down_time=t.skill_delay())
            self.cd = now

class ThousandSword(Command):
    ACTION_TYPE = ActionType.SKILL

    def __init__(self):
        super().__init__(locals())
        self.thousand_sword_cd = 0

    def main(self):
        now = time.time()
        if self.thousand_sword_cd == 0 or now - self.thousand_sword_cd \
            > 8:
            press(Key.THOUSAND_SWORD, 2, down_time=t.skill_delay())
            self.thousand_sword_cd = now

class PressUp(Command):
    """Uses 'Up' once."""
    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        press('up', 2, down_time=t.buff_delay())

class JumpDown(Command):
    """Uses 'Up' once."""
    ACTION_TYPE = ActionType.DROP

    def main(self):
        key_down('down')
        t.sleep_normal()
        press(Key.JUMP, 2, down_time=t.key_hold(0.3))
        t.sleep_normal()
        key_up('down')	