#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Buccaneer/Viper Command Book
============================
A collection of all commands that Buccaneer can use to interact with the game.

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
import cv2
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up

SEA_SERPENT_ICON = cv2.imread('assets/skills/serpent_screw.png', 0)

# List of key mappings
class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    ROPE = 'alt'

    # Buffs

    STIMULATE = 'shift'
    GODDESS_BLESSING = 'page up'
    EPIC_ADVENTURE = 'end'
    SERPENT_SCREW = '9'

    # Skills

    HOOK_BOMBER = 'c'
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'
    NAUTILUS = 'r'
    LIBERATE_NEPTUNE = 'f3'
    ARACHNID = 'ctrl'
    CREST_OF_SOLAR = 'f2'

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
        if abs(d_x) > FLASH_JUMP_DISTANCE * 0.6:  # ~0.09 threshold
            press(Key.FLASH_JUMP, 2)
        else:
            # Short distance - just walk
            time.sleep(0.15)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self):
        """Use Rope to move upward."""
        press(Key.ROPE, 2, down_time=t.buff_delay())
        t.sleep_after_buff()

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
        self.cd10_buff_time = 0
        self.cd60_buff_time = 0
        self.cd120_buff_time = 0
        self.cd360_buff_time = 0
        self.cd180_buff_time = 0
        self.cd250_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press('8', 1, down_time=0.4)
            time.sleep(0.5)
            press(Key.LIBERATE_NEPTUNE, 2, down_time=0.4)
            time.sleep(4)
            self.cd360_buff_time = time.time()
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.6)
            self.wealth = now
        
        if self.cd10_buff_time == 0 or now - self.cd10_buff_time \
            > 10:
            try:
                frame = config.capture.frame
                sea_serpent_icon = utils.multi_match(frame[:frame.shape[0] // 8, :], SEA_SERPENT_ICON, threshold=0.75)
                min(sea_serpent_icon, key=lambda p: p[0])
            except:
                press(Key.SERPENT_SCREW, 1, down_time=0.4)
                self.cd10_buff_time = now

        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 60:
            press(Key.NAUTILUS, 2, down_time=0.4)
            self.cd60_buff_time = now

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.EPIC_ADVENTURE, 2, down_time=0.4)
            self.cd120_buff_time = now

        if self.cd180_buff_time == 0 or now - self.cd180_buff_time \
            > 180:
            press(Key.STIMULATE, 2, down_time=0.4)
            press(Key.GODDESS_BLESSING, 2, down_time=0.4)
            self.cd180_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.CREST_OF_SOLAR, 2, down_time=0.4)
            time.sleep(0.5)
            self.cd250_buff_time = now

        if self.cd360_buff_time == 0 or now - self.cd360_buff_time \
            > 360:
            press(Key.LIBERATE_NEPTUNE, 2, down_time=0.4)
            time.sleep(0.5)
            self.cd360_buff_time = now


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.2)
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.1, 0.15))
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.1, 0.15))
        else:
            press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.1, 0.15))
        key_up(self.direction)


class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=1)
        time.sleep(0.6)

class Arachnid(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 250:
            press(Key.ARACHNID, 2, down_time=0.2)
            time.sleep(0.5)
            self.cd = now

class CrestOfSolar(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 250:
            press(Key.CREST_OF_SOLAR, 2, down_time=0.2)
            time.sleep(0.5)
            self.cd = now

class JumpHookBomber(Command):

    """Uses jump 'HookBomber' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.FLASH_JUMP, 2)
        press(Key.HOOK_BOMBER, 1, down_time=0.35)
        key_up(self.direction)
        time.sleep(0.4)

class HookBomber(Command):

    """Uses 'HookBomber' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.HOOK_BOMBER, 1, down_time=0.35)
        key_up(self.direction)
        time.sleep(0.2)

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
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 60:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd60_buff_time = now

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3)


class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.1)
        press(Key.JUMP, 1, down_time=0.3)
        key_up('down')