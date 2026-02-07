"""
Template Command Book
=====================

This is a template for creating new command books. Copy this file and customize
it for your class.

The centralized movement system handles:
- Distance-based walk/skill decisions (walk for short distances, skill for long)
- Teleport timing optimization (35ms direction hold, minimal drift)
- Flash jump with stage fright (anti-detection randomization)
- Custom vertical movement (Shadow Leap, Upper Charge, etc.)
- VM-optimized flash jump (separate presses with gap)

ACTION TYPE SYSTEM:
Each command declares an ACTION_TYPE to get automatic pre/post timing:
    ActionType.SKILL        - Generic skill (default, 0.15s post-delay)
    ActionType.ATTACK       - Stationary attack (0.12s post-delay)
    ActionType.BUFF         - Buff activation (0.40s post-delay)
    ActionType.JUMP_ATTACK  - Flash jump + attack (grounded check + 0.35s)
    ActionType.FLASH_JUMP   - Flash jump only (grounded check + 0.12s)
    ActionType.SUMMON       - Placement skill (0.30s post-delay)
    ActionType.COMBO        - Multi-step sequence (0.20s post-delay)
    ActionType.DROP         - Platform drop (0.10s post-delay)
    ActionType.UTILITY      - Non-combat (0.10s post-delay)
    ActionType.RAW          - No framework timing (manual control)

Override POST_DELAY to customize post-delay for specific commands:
    class SlowSkill(Command):
        ACTION_TYPE = ActionType.ATTACK
        POST_DELAY = 0.50  # Longer than default 0.12s

QUICK START:
1. Copy this file to resources/command_books/yourclass.py
2. Update the Key class with your keybindings
3. Choose one of the step options (teleport or flash jump)
4. Customize Adjust, Buff, and Attack commands
5. Set ACTION_TYPE on each command class
"""

import time
from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.vkeys import press, key_down, key_up
from src.common.command_timing import t
from src.common.movement import teleport_step_factory, flash_jump_step_factory, rope_with_monitoring
from src.routine.components import Command, Adjust as BaseAdjust


#########################
#       Key Bindings    #
#########################
class Key:
    """
    Define your skill keybindings here.
    These can be overridden in the keybindings config file.
    """
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'       # For teleport classes
    FLASH_JUMP = 'x'     # For flash jump classes
    ROPE = 'c'
    
    # Buffs
    BUFF_1 = 'f1'
    BUFF_2 = 'f2'
    
    # Skills
    MAIN_ATTACK = 'a'
    SECONDARY_ATTACK = 's'


# =============================================================================
# MOVEMENT - Choose ONE of the following options
# =============================================================================

# ========== TELEPORT CLASSES (Kanna, Bishop, Luminous, Ice/Lightning) ==========
# Basic teleport:
# step = teleport_step_factory(Key.TELEPORT)
#
# Kanna (needs double press):
# step = teleport_step_factory(Key.TELEPORT, teleport_presses=2)

# ========== FLASH JUMP CLASSES (Most other classes) ==========
# Basic flash jump with stage fright:
# step = flash_jump_step_factory(Key.FLASH_JUMP)
#
# Without stage fright (fast classes like Hayato):
# step = flash_jump_step_factory(Key.FLASH_JUMP, stage_fright_enabled=False)
#
# VM-optimized (separate presses for reliability):
# step = flash_jump_step_factory(Key.FLASH_JUMP, flash_jump_gap=0.09)

# ========== CUSTOM VERTICAL MOVEMENT ==========
# For classes with special vertical skills (Night Lord, Paladin):
#
# def _shadow_leap_up():
#     time.sleep(0.5)
#     press(Key.SHADOW_LEAP, 1)
#     time.sleep(0.5)
#
# step = flash_jump_step_factory(Key.FLASH_JUMP, custom_vertical_up=_shadow_leap_up)

# ========== DEFAULT: Flash jump with stage fright ==========
step = flash_jump_step_factory(Key.FLASH_JUMP)


#########################
#       Commands        #
#########################

class Adjust(BaseAdjust):
    """
    Fine-tunes player position.
    Override _move_up and _move_down for class-specific vertical movement.
    """

    def _move_up(self, target_y=None):
        """
        Move upward - customize for your class.
        
        Args:
            target_y: Target Y position. Use this to cancel rope early when reached.
        
        Option 1: Active rope monitoring (recommended - use rope_with_monitoring utility)
        Option 2: Simple rope (fixed duration, no early cancel)
        Option 3: Teleport for mage classes
        """
        # Option 1: Active rope monitoring (RECOMMENDED)
        # Monitors position and cancels early when target is reached
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.ROPE)
        
        # Option 2: Simple rope (fixed duration - uncomment if needed)
        # press(Key.ROPE, 2, down_time=t.key_hold(1.0))
        # t.sleep_after_rope()
        
        # Option 3: Use teleport (uncomment if teleport class)
        # Teleport('up').main()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """
    Handles all buff management.
    Tracks cooldowns and applies buffs when ready.
    """
    ACTION_TYPE = ActionType.RAW  # Buffs have complex internal timing

    def __init__(self):
        super().__init__(locals())
        self.buff_time = 0
        self.pre_buff_enabled = True

    def main(self):
        # One-time pre-buff setup (skills that only need to be cast once)
        if self.pre_buff_enabled:
            # press(Key.TOGGLE_SKILL, 1, down_time=0.3)
            self.pre_buff_enabled = False
        
        now = time.time()
        
        # Regular buffs (check cooldown before casting)
        if self.buff_time == 0 or now - self.buff_time > settings.buff_cooldown:
            press(Key.BUFF_1, 2, down_time=t.buff_delay())
            press(Key.BUFF_2, 2, down_time=t.buff_delay())
            self.buff_time = now


class Attack(Command):
    """Basic attack command."""
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction=None, attacks=2):
        super().__init__(locals())
        if direction:
            self.direction = settings.validate_horizontal_arrows(direction)
        else:
            self.direction = None
        self.attacks = int(attacks)

    def main(self):
        if self.direction:
            key_down(self.direction)
            t.sleep_fast()
        
        for _ in range(self.attacks):
            press(Key.MAIN_ATTACK, 1, down_time=t.skill_delay())
        
        if self.direction:
            key_up(self.direction)


# ========================================
# Add more class-specific commands below
# ========================================

# class SpecialSkill(Command):
#     """Example of a skill with cooldown tracking."""
#     
#     def __init__(self):
#         super().__init__(locals())
#         self.cd = 0
#     
#     def main(self):
#         now = time.time()
#         if self.cd == 0 or now - self.cd > 60:  # 60 second cooldown
#             press(Key.SPECIAL_SKILL, 1, down_time=t.skill_delay())
#             self.cd = now


# class Teleport(Command):
#     """
#     Manual teleport command (for teleport classes).
#     Used when you need explicit control over teleport direction.
#     """
#     
#     def __init__(self, direction, jump='False'):
#         super().__init__(locals())
#         self.direction = settings.validate_arrows(direction)
#         self.jump = settings.validate_boolean(jump)
#     
#     def main(self):
#         time.sleep(0.02)
#         
#         if self.direction in ['left', 'right']:
#             key_down(self.direction)
#             time.sleep(0.035)
#             if self.jump:
#                 press(Key.JUMP, 1, down_time=0.03)
#             press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
#             key_up(self.direction)
#         elif self.direction == 'up':
#             if self.jump:
#                 press(Key.JUMP, 1, down_time=0.03)
#             key_down('up')
#             time.sleep(0.035)
#             press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
#             key_up('up')
#         elif self.direction == 'down':
#             key_down('down')
#             time.sleep(0.035)
#             if self.jump:
#                 press(Key.JUMP, 3, down_time=0.05)
#             press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
#             key_up('down')
#         
#         time.sleep(0.1)
