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
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up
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
            time.sleep(0.3)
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
        press(Key.ROPE, 1, down_time=t.key_hold(1.0))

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
            press(Key.THOUSAND_SWORD, 2, down_time=0.2)
            self.thousand_sword_cd = time.time()
            time.sleep(3.5)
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

        if self.shield == 0 or now - self.shield \
            > 6:
            press(Key.SHIELD_CHASING, 2, down_time=0.2)
            time.sleep(0.3)
            self.shield = now

        if self.thousand_sword_cd == 0 or now - self.thousand_sword_cd \
            > 8:
            press(Key.THOUSAND_SWORD, 2, down_time=0.2)
            time.sleep(0.3)
            self.thousand_sword_cd = now

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.MASTEMA, 2, down_time=0.3)
            press(Key.DIMENSION_SWORD, 2, down_time=0.3)
            time.sleep(0.7)
            self.cd120_buff_time = now
        
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=0.3)
            time.sleep(0.3)
            self.cdaura_weapon = now

        if self.cd10min_buff_time == 0 or now - self.cd10min_buff_time \
            > 10 * 60:
            press('d', 1, down_time=0.3)
            self.cd10min_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=0.5)
            time.sleep(0.3)
            self.cd250_buff_time = now
        
        if self.cd10_buff_time == 0 or now - self.cd10_buff_time \
            > 10:
            try:
                frame = config.capture.frame
                demon_frenzy_icon = utils.multi_match(frame[:frame.shape[0] // 8, :], DEMON_FRENZY_ICON, threshold=1)
                min(demon_frenzy_icon, key=lambda p: p[0])
            except:
                press(Key.DEMON_FRENZY, 1, down_time=0.4)
                time.sleep(0.3)
                self.cd10_buff_time = now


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

class JumpMoonlightSlash(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.15)
        press(Key.FLASH_JUMP, 2)
        time.sleep(0.1)
        press(Key.MOONLIGHT_SLASH, 1)
        key_up(self.direction)
        time.sleep(0.3)

class MoonlightSlash(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.MOONLIGHT_SLASH, 2)
        key_up(self.direction)
        time.sleep(0.3)


class ExceedExecution(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.EXCEED_EXECUTION, 1, down_time=0.35)
        key_up(self.direction)
        time.sleep(0.1)
        

class Susanoo(Command):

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
            > 120:
            press(Key.SUSANOO, 2, down_time=0.2)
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
            self.cd60_buff_time = now

class SolJanus(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 6:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now

class ThousandSword(Command):
    def __init__(self):
        super().__init__(locals())
        self.thousand_sword_cd = 0

    def main(self):
        now = time.time()
        if self.thousand_sword_cd == 0 or now - self.thousand_sword_cd \
            > 8:
            press(Key.THOUSAND_SWORD, 2, down_time=0.2)
            self.thousand_sword_cd = now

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