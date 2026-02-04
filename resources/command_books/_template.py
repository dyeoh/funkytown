"""
Template Command Book
=====================

This is a template for creating new command books. Copy this file and customize
it for your class.

The centralized movement system handles:
- Distance-based walk/skill decisions
- Teleport timing optimization
- Flash jump configuration
- Stage fright randomization
- Custom vertical movement

Just configure the movement type and keys, and you're done!
"""

import time
from src.common import config, settings, utils
from src.common.vkeys import press, key_down, key_up
from src.common.command_timing import t
from src.common.movement import (
    MovementType, 
    MovementConfig,
    create_step_function,
    teleport_step_factory,
    flash_jump_step_factory,
)
from src.routine.components import Command, BaseAdjust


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


#########################
#     Movement Setup    #
#########################

# ========== OPTION 1: Simple - Use factory function ==========
# For most classes, just pick one of these:

# Teleport class (Kanna, Bishop, Lumi, Ice/Lightning, etc.)
# step = teleport_step_factory(Key.TELEPORT)

# Flash Jump class (most other classes)
# step = flash_jump_step_factory(Key.FLASH_JUMP)


# ========== OPTION 2: Custom configuration ==========
# If you need to customize distances, timing, etc:

# step = create_step_function(
#     movement_type=MovementType.TELEPORT,
#     skill_key=Key.TELEPORT,
#     movement_config=MovementConfig(
#         skill_distance=0.15,      # Custom teleport distance
#         walk_threshold=0.6,       # Walk if < 60% of skill distance
#         direction_hold=0.04,      # Hold direction slightly longer
#         post_skill_delay=0.12,    # Wait longer after teleport
#     ),
# )


# ========== OPTION 3: Custom vertical movement ==========
# For classes with special vertical skills (Night Lord, Paladin, etc.):

# def custom_up():
#     """Custom upward movement (e.g., Shadow Leap)."""
#     time.sleep(0.5)
#     press(Key.SHADOW_LEAP, 1)
#     time.sleep(0.5)
#
# step = create_step_function(
#     movement_type=MovementType.FLASH_JUMP,
#     skill_key=Key.FLASH_JUMP,
#     custom_vertical_up=custom_up,
# )


# ========== DEFAULT: Use flash jump ==========
step = flash_jump_step_factory(Key.FLASH_JUMP)


#########################
#       Commands        #
#########################

class Adjust(BaseAdjust):
    """
    Fine-tunes player position.
    Override _move_up and _move_down for class-specific vertical movement.
    """

    def _move_up(self):
        """Move upward - customize for your class."""
        # Option 1: Use rope
        press(Key.ROPE, 2, down_time=t.key_hold(1.0))
        t.sleep_after_rope()
        
        # Option 2: Use teleport (uncomment if teleport class)
        # Teleport('up').main()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """
    Handles all buff management.
    Tracks cooldowns and applies buffs when ready.
    """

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
