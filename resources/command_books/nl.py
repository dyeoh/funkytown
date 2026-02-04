#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Night Lord Command Book
=======================
A collection of all commands that Night Lord can use to interact with the game.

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

    JUMP = 'x'
    FLASH_JUMP = 'x'
    ROPE = 'f'
    SHADOW_LEAP = 'space'

    # Buffs

    EXPLOSIVE_SHURIKEN = 'w'

    # Skills

    SHOWDOWN = 'c'
    FOUR_SEASONS = 'a'
    FUMA = 'd'
    ERDA_SHOWER = '8'
    SOL_JANUS = '9'
    DARK_LORD_SCROLL = 'q'
    DARK_FLARE = 'ctrl'
    SPIDER_EYE = 'u'
    CREST_OF_SOLAR = 'y'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = '5'
    MUSH_BUFF = '6'
    DOUBLE_EXP = '9'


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
            press(Key.FLASH_JUMP, 2)
            return
        elif direction == 'up':
            time.sleep(0.5)
            press(Key.SHADOW_LEAP, 1)
            time.sleep(0.5)
            return
    
    # Handle horizontal movement - only flash jump if distance is large enough
    if direction in ['left', 'right']:
        if abs(d_x) > FLASH_JUMP_DISTANCE * 0.6:
            press(Key.FLASH_JUMP, 2)
        else:
            # Short distance - just walk
            time.sleep(0.15)
    
    


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self):
        """Use Rope to move upward."""
        press(Key.ROPE, 2, down_time=t.buff_delay())
        t.sleep_after_rope()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 3, down_time=t.skill_delay())
        key_up('down')


class Buff(Command):
    """Uses each of Night Lord's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.cd250_buff_time = 0
        self.cd180_buff_time = 0
        self.union_meso = 0
        self.wealth = 0

    def main(self):
        now = time.time()

        # Wealth potion (~7200s cooldown)
        if self.wealth == 0 or now - self.wealth > 7215:
            press(Key.WEALTH, 2, down_time=t.key_delay())
            self.wealth = now

        # Union Meso (~31 min cooldown)
        if self.union_meso == 0 or now - self.union_meso > 31 * 60:
            press(Key.UNION_MESO, 2, down_time=t.key_delay())
            press(Key.EXP_BUFF, 1, down_time=t.buff_delay())
            press(Key.MUSH_BUFF, 1, down_time=t.buff_delay())
            press(Key.DOUBLE_EXP, 1, down_time=t.buff_delay())
            self.union_meso = now

        # Spider Eye + Crest of Solar (250s cooldown)
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time > 250:
            press(Key.SPIDER_EYE, 2, down_time=t.buff_delay())
            press(Key.CREST_OF_SOLAR, 2, down_time=t.buff_delay())
            self.cd250_buff_time = now

        # Explosive Shuriken (180s cooldown)
        if self.cd180_buff_time == 0 or now - self.cd180_buff_time > 180:
            press(Key.EXPLOSIVE_SHURIKEN, 2, down_time=t.buff_delay())
            self.cd180_buff_time = now


class FlashJump(Command):
    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_normal()
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.18, 0.25))
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.18, 0.25))
        else:
            press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.18, 0.25))
        key_up(self.direction)


class Rope(Command):
    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=t.key_hold(0.7))
        time.sleep(1)  # Wait for rope animation


class ShadowLeap(Command):
    """Uses 'Shadow Leap' once."""

    def main(self):
        press(Key.SHADOW_LEAP, 1, down_time=t.key_hold(0.7))
        t.sleep_after_buff()


class DarkFlare(Command):
    """Uses 'Dark Flare' in a given direction (60s cooldown)."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            key_down(self.direction)
            t.sleep_fast()
            press(Key.DARK_FLARE, 2, down_time=t.key_hold(0.2))
            key_up(self.direction)
            t.sleep(0.3)
            self.cd = now


class FumaShuriken(Command):
    """Uses 'Fuma Shuriken' (25s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 25:
            press(Key.FUMA, 2, down_time=t.key_hold(0.2))
            t.sleep(0.3)
            self.cd = now


class FourSeasons(Command):
    """Uses 'Four Seasons' (14s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 14:
            press(Key.FOUR_SEASONS, 2, down_time=t.key_hold(0.2))
            self.cd = now


class DarkLordScroll(Command):
    """Uses 'Dark Lord Scroll' (90s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 90:
            press(Key.DARK_LORD_SCROLL, 2, down_time=t.key_hold(0.2))
            t.sleep(0.3)
            self.cd = now


class JumpShowdown(Command):
    """Performs a flash jump followed by Showdown attack."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_normal()
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.18, 0.25))
        t.sleep_fast()
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.18, 0.25))
        press(Key.SHOWDOWN, 1, down_time=utils.rand_float(0.18, 0.25))
        key_up(self.direction)
        t.sleep_normal()


class Showdown(Command):
    """Uses 'Showdown' in a given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        press(Key.SHOWDOWN, 1, down_time=t.skill_delay())
        key_up(self.direction)
        t.sleep(0.3)


class ErdaShower(Command):
    """Uses 'Erda Shower' (60s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time > 60:
            press(Key.ERDA_SHOWER, 2, down_time=t.key_hold(0.2))
            self.cd60_buff_time = now
            t.sleep(0.3)


class SolJanus(Command):
    """Uses 'Sol Janus' (60s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time > 60:
            press(Key.SOL_JANUS, 2, down_time=t.key_hold(0.2))
            t.sleep_normal()
            self.cd60_buff_time = now


class PressUp(Command):
    """Presses the up key briefly."""

    def main(self):
        press('up', 2, down_time=t.skill_delay())


class JumpDown(Command):
    """Drops down through a platform."""

    def main(self):
        key_down('down')
        t.sleep_normal()
        press(Key.JUMP, 1, down_time=t.skill_delay())
        key_up('down')