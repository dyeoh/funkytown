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
from src.common.movement import flash_jump_step_factory
import time
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, CooldownBuff, BuffEntry,
    KeyDownMob as BaseKeyDownMob, KeyUpMob as BaseKeyUpMob,
    CooldownSkill
)
from src.common.vkeys import press, key_down, key_up, hold_mobbing_key, release_mobbing_key, release_all_mobbing_keys, restore_all_mobbing_keys
from src.common.action_types import ActionType


# List of key mappings
class Key:

    # Movement
    JUMP = 'space'
    FLASH_JUMP = 'space'
    ROPE = '4'

    # Buffs
    SEQUENCE = '3'

    # Skills
    WAB = 'x'
    ERDA_SHOWER = '`'
    LINE_INFANTRY = 'z'
    JAGUAR_RUSH = 'alt'
    JAGUAR_RIDER = 'j'

    # Summons
    TRAP_SEEDER = 'r'
    SPIDER_IN_MIRROR = '0'
    CREST_OF_SOLAR = '-'
    GUIDED_ARROW = '9'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'


# Keys held continuously during mobbing (auto-released before Buff/Adjust/Rune)
MOBBING_KEYS = [Key.WAB]


#########################
#       Commands        #
######################### 

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Wild Hunter flash jump covers ~0.12 distance (shorter than default 0.15).
# Lower walk_threshold ratio so step() flash jumps at shorter distances.
step = flash_jump_step_factory(Key.FLASH_JUMP, skill_distance=0.12, walk_threshold=0.45)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    ROPE_KEY = Key.ROPE


class Buff(CooldownBuff):
    """Uses each of Wild Hunter's buffs on its own cooldown."""

    BUFFS = [
        BuffEntry(name='sequence', key=Key.SEQUENCE, cooldown=120, presses=1),
    ]

    def pre_buff(self):
        press(Key.GUIDED_ARROW, 1, down_time=t.buff_delay())
        press(Key.JAGUAR_RIDER, 1, down_time=t.buff_delay())


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP



class TrapSeeder(CooldownSkill):

    """Uses 'Trap Seeder' once."""

    ACTION_TYPE = ActionType.SUMMON
    SKILL_KEY = Key.TRAP_SEEDER
    COOLDOWN = 60


class SpiderInMirror(CooldownSkill):

    """Uses 'Spider in Mirror' once."""

    ACTION_TYPE = ActionType.SUMMON
    SKILL_KEY = Key.SPIDER_IN_MIRROR
    COOLDOWN = 250


class CrestOfSolar(CooldownSkill):

    """Uses 'Crest of Solar' once."""

    ACTION_TYPE = ActionType.SUMMON
    SKILL_KEY = Key.CREST_OF_SOLAR
    COOLDOWN = 250


class ErdaShower(CooldownSkill):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class LineInfantry(CooldownSkill):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    SKILL_KEY = Key.LINE_INFANTRY
    COOLDOWN = 60

class KeyDownWAB(BaseKeyDownMob):
    """Starts holding the WAB mobbing key."""
    MOB_KEY = Key.WAB

class KeyUpWAB(BaseKeyUpMob):
    """Stops holding the WAB mobbing key."""
    MOB_KEY = Key.WAB
        
class JaguarRush(Command):
    """Dashes forward with Jaguar Rush."""

    ACTION_TYPE = ActionType.SKILL
    SKILL_KEY = Key.JAGUAR_RUSH