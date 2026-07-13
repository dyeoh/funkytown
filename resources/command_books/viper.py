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

from src.common import config, utils
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory
import time
import cv2
from src.routine.components import (
    Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, JumpAttack, DirectionalAttack,
    CooldownSkill, CooldownBuff, BuffEntry,
    JumpDown as BaseJumpDown, PressUp as BasePressUp,
)
from src.common.vkeys import press
from src.common.action_types import ActionType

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
    LIBERATE_NEPTUNE = '1'
    ARACHNID = '4'
    CREST_OF_SOLAR = '3'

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
step = flash_jump_step_factory(Key.FLASH_JUMP)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    pass


def _serpent_screw_active():
    """Checks whether the Serpent Screw buff icon is still visible on-screen."""
    frame = config.capture.frame
    matches = utils.multi_match(frame[:frame.shape[0] // 8, :], SEA_SERPENT_ICON, threshold=0.75)
    return len(matches) > 0


class Buff(CooldownBuff):
    """Uses each of Viper's buffs on its own cooldown."""

    BUFFS = [
        BuffEntry(name='serpent_screw', key=Key.SERPENT_SCREW, cooldown=10,
                  presses=1, verify=_serpent_screw_active, post_sleep=False),
        BuffEntry(name='nautilus', key=Key.NAUTILUS, cooldown=60, post_sleep=False),
        BuffEntry(name='epic_adventure', key=Key.EPIC_ADVENTURE, cooldown=120, post_sleep=False),
        BuffEntry(name='stimulate_blessing', keys=(Key.STIMULATE, Key.GODDESS_BLESSING),
                  cooldown=180, post_sleep=False),
        BuffEntry(name='crest_of_solar', key=Key.CREST_OF_SOLAR, cooldown=250),
        BuffEntry(name='liberate_neptune', key=Key.LIBERATE_NEPTUNE, cooldown=360),
    ]

    def pre_buff(self):
        press('8', 1, down_time=t.buff_delay())
        t.sleep_normal()
        press(Key.LIBERATE_NEPTUNE, 2, down_time=t.buff_delay())
        time.sleep(utils.rand_float(3.8, 4.2))
        self._last_fired['liberate_neptune'] = time.time()


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class Arachnid(CooldownSkill):
    """Uses 'True Arachnid Reflection' (250s cooldown)."""
    SKILL_KEY = Key.ARACHNID
    COOLDOWN = 250
    ACTION_TYPE = ActionType.BUFF


class CrestOfSolar(CooldownSkill):
    """Uses 'Crest of Solar' (250s cooldown)."""
    SKILL_KEY = Key.CREST_OF_SOLAR
    COOLDOWN = 250
    ACTION_TYPE = ActionType.BUFF

class JumpHookBomber(JumpAttack):
    """Performs a flash jump followed by Hook Bomber attack."""
    ATTACK_KEY = Key.HOOK_BOMBER
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_DOWN_TIME = 0.35

class HookBomber(DirectionalAttack):
    """Uses 'HookBomber' once."""
    ATTACK_KEY = Key.HOOK_BOMBER
    ATTACK_DOWN_TIME = 0.35

class ErdaShower(CooldownSkill):
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class SolJanus(CooldownSkill):
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60

class PressUp(BasePressUp):
    """Uses 'Up' once."""
    pass


class JumpDown(BaseJumpDown):
    """Drops down through a platform."""
    pass