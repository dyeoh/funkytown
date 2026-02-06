"""
Centralized Movement System
===========================

This module provides base movement functions for command books.
Instead of duplicating step/teleport/flash jump logic in each command book,
use the factory functions to generate properly configured step functions.

QUICK START - Add to your command book:
    
    from src.common.movement import teleport_step_factory, flash_jump_step_factory
    
    # For teleport classes (Kanna, Bishop, Lumi, Ice/Lightning):
    step = teleport_step_factory(Key.TELEPORT)
    
    # For flash jump classes (most other classes):
    step = flash_jump_step_factory(Key.FLASH_JUMP)
    
    # With custom vertical movement (Night Lord has Shadow Leap):
    def shadow_leap_up():
        time.sleep(0.5)
        press(Key.SHADOW_LEAP, 1)
        time.sleep(0.5)
    
    step = flash_jump_step_factory(
        Key.FLASH_JUMP,
        custom_vertical_up=shadow_leap_up
    )

CONFIGURATION OPTIONS (pass to factory):
    skill_distance=0.12      # How far the skill moves you (0-1 normalized)
    walk_threshold=0.7       # Walk if distance < this * skill_distance
    direction_hold=0.035     # How long to hold direction before skill
    post_skill_delay=0.10    # Delay after skill for position update
    teleport_presses=1       # For Kanna use 2
    stage_fright_enabled=True  # Random delays for anti-detection

Movement Types:
    - TELEPORT: Mage-style teleport (Kanna, Bishop, Lumi, Ice/Lightning)
    - FLASH_JUMP: Standard flash jump (most classes)
    - ROPE_ONLY: No horizontal skill, rope for vertical (some classes)
"""

import time
from enum import Enum
from dataclasses import dataclass, field
from typing import Callable, Optional, Any
from src.common import config, settings, utils
from src.common.vkeys import press, key_down, key_up
from src.common.command_timing import t  # Adaptive timing helper


class MovementType(Enum):
    """Types of horizontal movement skills."""
    TELEPORT = "teleport"       # Mage teleport - instant, short distance
    FLASH_JUMP = "flash_jump"   # Standard flash jump - momentum-based
    ROPE_ONLY = "rope_only"     # No horizontal skill - walk + rope


@dataclass
class MovementConfig:
    """
    Configuration for movement behavior.
    Adjust these values to tune movement for specific classes.
    """
    # Skill distances (in normalized screen units 0-1)
    skill_distance: float = 0.12        # How far the skill moves you
    walk_threshold: float = 0.7         # Walk if distance < this * skill_distance
    
    # Timing (in seconds)
    direction_hold: float = 0.035       # How long to hold direction before skill
    post_skill_delay: float = 0.10      # Delay after skill for position to update
    walk_delay: float = 0.15            # Delay when walking (lets auto-walk happen)
    
    # Teleport-specific
    teleport_presses: int = 1           # Number of times to press teleport key
    
    # Flash jump-specific
    flash_jump_presses: int = 2         # Number of times to press flash jump key
    flash_jump_gap: float = 0.0         # Gap between flash jump presses (0 = single press call)
    jump_before_flash: bool = False     # Press jump before flash jump
    brake_after_flash: bool = True      # Hold opposite direction after flash to decelerate
    brake_duration: float = 0.12        # How long to hold brake direction (seconds)
    
    # Vertical movement
    vertical_tolerance_mult: float = 1.5  # Multiplier for move_tolerance on Y axis
    
    # Stage fright (anti-detection randomization)
    stage_fright_enabled: bool = True
    stage_fright_probability: float = 0.75
    stage_fright_delay_min: float = 0.075
    stage_fright_delay_max: float = 0.10
    
    # Custom callbacks for special class behavior
    pre_skill_callback: Optional[Callable] = None   # Called before using skill
    post_skill_callback: Optional[Callable] = None  # Called after using skill


# Default configs for common movement types
TELEPORT_CONFIG = MovementConfig(
    skill_distance=0.12,
    walk_threshold=0.7,
    direction_hold=0.035,
    post_skill_delay=0.10,
    teleport_presses=1,
    stage_fright_enabled=False,  # Teleport classes usually don't use stage fright
)

FLASH_JUMP_CONFIG = MovementConfig(
    skill_distance=0.15,
    walk_threshold=0.75,             # Walk more often (up to 0.11 distance) to avoid edge overshoots
    direction_hold=0.035,
    post_skill_delay=0.10,
    flash_jump_presses=2,
    stage_fright_enabled=True,
)


def _should_walk(distance: float, config: MovementConfig) -> bool:
    """Determine if we should walk instead of using movement skill."""
    threshold = config.skill_distance * config.walk_threshold
    return distance < threshold


# =============================================================================
# ROPE CONNECT WITH ACTIVE MONITORING
# =============================================================================

def _wait_for_y_stable(
    poll_interval: float = 0.05,
    threshold: float = 0.002,
    required_stable: int = 2,
    max_time: float = 0.5,
    settle_time: float = 0.15
) -> bool:
    """
    Wait for Y position to stabilize (character has landed).
    
    This is a reusable utility for both rope_with_monitoring and Adjust.
    
    Args:
        poll_interval: Time between position checks (seconds)
        threshold: Y movement threshold to consider "stable"
        required_stable: Number of consecutive stable checks required
        max_time: Maximum time to wait for stabilization
        settle_time: Additional settle time after detecting stable
    
    Returns:
        True if stable, False if timed out while still moving
    """
    stable_count = 0
    start_time = time.time()
    prev_y = config.player_pos[1]
    
    while time.time() - start_time < max_time:
        time.sleep(poll_interval)
        curr_y = config.player_pos[1]
        if abs(curr_y - prev_y) < threshold:
            stable_count += 1
            if stable_count >= required_stable:
                time.sleep(settle_time)
                return True
        else:
            stable_count = 0
        prev_y = curr_y
    
    # Timeout - wait settle time anyway
    time.sleep(settle_time)
    return False


def rope_with_monitoring(
    rope_key: str,
    target_y: float = None,
    cancel_key: str = 'space',
    max_rope_time: float = 2.0,
    reach_tolerance: float = 0.015,
    poll_interval: float = 0.05,
    min_start_delay: float = 0.15,
    stopped_threshold: float = 0.002,
    settle_time: float = 0.15,
    fallback_sleep: float = None
) -> bool:
    """
    Use Rope Connect with active position monitoring for precise vertical movement.
    
    Monitors player Y position during rope ascent and cancels early when target
    is reached OR when player stops moving (landed on platform).
    
    Args:
        rope_key: Key to press for rope skill (e.g., Key.ROPE)
        target_y: Target Y position (normalized 0-1). If None, uses fallback_sleep.
        cancel_key: Key to press to cancel rope (default: 'space' for jump)
        max_rope_time: Maximum time to wait for rope (safety timeout)
        reach_tolerance: How close to target before cancelling (lower Y = higher)
        poll_interval: How often to check position (seconds)
        min_start_delay: Minimum delay before checking position (let rope start)
        stopped_threshold: Y movement threshold to detect "stopped moving"
        settle_time: Time to wait after reaching target/landing
        fallback_sleep: Sleep duration when target_y is None. If None, uses
                       adaptive timing via t.sleep_after_rope()
    
    Returns:
        True if rope was cancelled early/landed, False if timed out or no target
    
    Usage:
        from src.common.movement import rope_with_monitoring
        
        class Adjust(BaseAdjust):
            def _move_up(self, target_y=None):
                rope_with_monitoring(Key.ROPE, target_y)
        
        # With custom cancel key (e.g., teleport to cancel):
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.TELEPORT)
        
        # With custom timing:
        rope_with_monitoring(Key.ROPE, target_y, max_rope_time=3.0, poll_interval=0.03)
    
    Notes:
        - In MapleStory, lower Y values = higher position on screen
        - Jump is the most reliable cancel method for most classes
        - Some classes may prefer teleport or another skill to cancel
        - Stopped detection catches landing on intermediate platforms
    """
    # Start rope
    press(rope_key, 1, down_time=0.05)
    
    if target_y is None:
        # No target specified, use fallback sleep
        if fallback_sleep is not None:
            time.sleep(fallback_sleep)
        else:
            t.sleep_after_rope()
        return False
    
    start_time = time.time()
    start_y = config.player_pos[1]
    
    # Determine direction: going_up means target_y < start_y (lower Y = higher on screen)
    going_up = target_y < start_y
    y_distance = abs(target_y - start_y)
    
    # --- Adaptive parameters for short vs long distances ---
    # Short platform gaps (< 0.12) need faster polling to catch the target window
    # and longer minimum time before stopped detection can fire
    if y_distance < 0.12:
        poll_interval = min(poll_interval, 0.025)
        # Widen cancel window slightly to compensate for fast rope traversal
        reach_tolerance = max(reach_tolerance, y_distance * 0.25)
    
    # Minimum CORRECT-DIRECTION movement before stopped detection can trigger
    # Higher than before (0.02 vs 0.01) to prevent jitter-triggered false stops
    MIN_MOVEMENT_REQUIRED = 0.02
    
    # Minimum elapsed time before stopped detection is allowed
    # Scales with distance: short distances need more time to ensure rope completes
    min_stopped_time = min_start_delay + max(0.10, y_distance * 2.0)
    
    # Wait minimum time for rope to start moving
    time.sleep(min_start_delay)
    
    # Monitor position
    prev_y = config.player_pos[1]
    stopped_count = 0
    STOPPED_REQUIRED = 3  # Require 3 consecutive stable polls (was 2)
    
    # Platform tolerance for verifying stopped position is near target
    NEAR_TARGET_TOLERANCE = 0.035
    
    while time.time() - start_time < max_rope_time:
        current_y = config.player_pos[1]
        elapsed = time.time() - start_time
        
        # Check if we've reached or passed the target Y
        if going_up:
            reached = current_y <= target_y + reach_tolerance
        else:
            reached = current_y >= target_y - reach_tolerance
        
        if reached:
            press(cancel_key, 1, down_time=0.05)
            _wait_for_y_stable(poll_interval, stopped_threshold, 2, 0.5, settle_time)
            return True
        
        # Direction-aware movement check: only count movement in the CORRECT direction
        # This prevents downward jitter (e.g., +0.012) from falsely triggering has_moved
        # when the rope is supposed to go UP
        if going_up:
            has_moved = (start_y - current_y) >= MIN_MOVEMENT_REQUIRED
        else:
            has_moved = (current_y - start_y) >= MIN_MOVEMENT_REQUIRED
        
        # Stopped detection: only after minimum time AND after meaningful correct movement
        if has_moved and elapsed >= min_stopped_time and abs(current_y - prev_y) < stopped_threshold:
            stopped_count += 1
            if stopped_count >= STOPPED_REQUIRED:
                # Verify we actually landed near the target platform
                # If not, the character stopped on an intermediate surface — don't accept
                if abs(current_y - target_y) <= NEAR_TARGET_TOLERANCE:
                    time.sleep(settle_time)
                    return True
                else:
                    # Stopped but NOT near target — rope failed to reach destination
                    # Stop monitoring; let the Adjust loop handle retry
                    time.sleep(settle_time)
                    return False
        else:
            stopped_count = 0
        
        prev_y = current_y
        time.sleep(poll_interval)
    
    # Timeout - wait settle time anyway
    time.sleep(settle_time)
    return False


def _apply_stage_fright(movement_config: MovementConfig) -> None:
    """Apply random delay for anti-detection if enabled globally and in config."""
    # Check both global setting (GUI toggle) and per-class setting
    if config.stage_fright and movement_config.stage_fright_enabled:
        if utils.bernoulli(movement_config.stage_fright_probability):
            delay = utils.rand_float(movement_config.stage_fright_delay_min, movement_config.stage_fright_delay_max)
            time.sleep(delay)


def _teleport_step(direction: str, target: tuple, skill_key: str, movement_config: MovementConfig) -> None:
    """
    Step function for teleport-based classes.
    
    Args:
        direction: 'left', 'right', 'up', or 'down'
        target: (x, y) target position
        skill_key: Key to press for teleport
        movement_config: Movement configuration
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # Pre-skill callback
    if movement_config.pre_skill_callback:
        movement_config.pre_skill_callback()
    
    # HORIZONTAL MOVEMENT
    if direction in ['left', 'right']:
        if _should_walk(abs(d_x), movement_config):
            # Short distance - walk by holding direction key
            key_down(direction)
            time.sleep(movement_config.walk_delay)
            key_up(direction)
            time.sleep(0.05)  # Brief settle time
        else:
            # Use teleport
            key_down(direction)
            time.sleep(movement_config.direction_hold)
            press(skill_key, movement_config.teleport_presses, down_time=0.03, up_time=0.01)
            key_up(direction)
            time.sleep(movement_config.post_skill_delay)
    
    # VERTICAL MOVEMENT
    elif direction == 'up':
        if abs(d_y) > settings.move_tolerance * movement_config.vertical_tolerance_mult:
            press('space', 1)  # Jump
        key_down('up')
        time.sleep(movement_config.direction_hold)
        press(skill_key, movement_config.teleport_presses, down_time=0.03, up_time=0.01)
        key_up('up')
        time.sleep(movement_config.post_skill_delay)
    
    elif direction == 'down':
        if abs(d_y) > settings.move_tolerance * movement_config.vertical_tolerance_mult:
            press('space', 3)  # Jump down
        key_down('down')
        time.sleep(movement_config.direction_hold)
        press(skill_key, movement_config.teleport_presses, down_time=0.03, up_time=0.01)
        key_up('down')
        time.sleep(movement_config.post_skill_delay)
    
    # Post-skill callback
    if movement_config.post_skill_callback:
        movement_config.post_skill_callback()


def _flash_jump_step(direction: str, target: tuple, skill_key: str, jump_key: str, movement_config: MovementConfig) -> None:
    """
    Step function for flash jump-based classes.
    
    Args:
        direction: 'left', 'right', 'up', or 'down'
        target: (x, y) target position
        skill_key: Key to press for flash jump
        jump_key: Key to press for regular jump
        movement_config: Movement configuration
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # Pre-skill callback
    if movement_config.pre_skill_callback:
        movement_config.pre_skill_callback()
    
    # Handle vertical movement first
    if abs(d_y) > settings.move_tolerance * movement_config.vertical_tolerance_mult:
        if direction == 'down':
            press(jump_key, 3)
        elif direction == 'up':
            press(jump_key, 1)
    
    # HORIZONTAL MOVEMENT
    if direction in ['left', 'right']:
        if _should_walk(abs(d_x), movement_config):
            # Short distance - walk by holding direction key
            key_down(direction)
            time.sleep(movement_config.walk_delay)
            key_up(direction)
            time.sleep(0.05)  # Brief settle time
        else:
            # Apply stage fright randomization
            _apply_stage_fright(movement_config)
            
            # Use flash jump
            if movement_config.jump_before_flash:
                press(jump_key, 1)
                time.sleep(0.03)
            
            # Flash jump with optional gap between presses (for VM reliability)
            if movement_config.flash_jump_gap > 0:
                # Separate presses with gap (more reliable in VM)
                for i in range(movement_config.flash_jump_presses):
                    press(skill_key, 1)
                    if i < movement_config.flash_jump_presses - 1:
                        time.sleep(movement_config.flash_jump_gap)
            else:
                # Single press call (standard)
                press(skill_key, movement_config.flash_jump_presses)
            
            # Brake by holding opposite direction to decelerate
            # This prevents sliding off platform edges after landing
            if movement_config.brake_after_flash:
                opposite = 'right' if direction == 'left' else 'left'
                key_down(opposite)
                time.sleep(movement_config.brake_duration)
                key_up(opposite)
            
            time.sleep(movement_config.post_skill_delay)
    
    # Post-skill callback
    if movement_config.post_skill_callback:
        movement_config.post_skill_callback()


def create_step_function(
    movement_type: MovementType,
    skill_key: str,
    jump_key: str = 'space',
    movement_config: Optional[MovementConfig] = None,
    custom_vertical_up: Optional[Callable] = None,
    custom_vertical_down: Optional[Callable] = None,
) -> Callable:
    """
    Create a step function for a command book.
    
    This is the main factory function - use this in your command books to create
    a properly configured step function without duplicating logic.
    
    Args:
        movement_type: Type of movement (TELEPORT, FLASH_JUMP, etc.)
        skill_key: The key to press for the movement skill
        jump_key: The key to press for jumping (default: 'space')
        movement_config: Custom MovementConfig, or None for defaults
        custom_vertical_up: Custom function for moving up (e.g., Shadow Leap)
        custom_vertical_down: Custom function for moving down
    
    Returns:
        A step(direction, target) function to use in the command book
    
    Example:
        # In kanna.py:
        from src.common.movement import MovementType, create_step_function
        
        step = create_step_function(
            movement_type=MovementType.TELEPORT,
            skill_key=Key.TELEPORT,
        )
        
        # In nl.py with custom vertical:
        def shadow_leap_up():
            time.sleep(0.5)
            press(Key.SHADOW_LEAP, 1)
            time.sleep(0.5)
        
        step = create_step_function(
            movement_type=MovementType.FLASH_JUMP,
            skill_key=Key.FLASH_JUMP,
            custom_vertical_up=shadow_leap_up,
        )
    """
    # Use default config based on movement type if not provided
    if movement_config is None:
        if movement_type == MovementType.TELEPORT:
            movement_config = MovementConfig(**TELEPORT_CONFIG.__dict__)
        elif movement_type == MovementType.FLASH_JUMP:
            movement_config = MovementConfig(**FLASH_JUMP_CONFIG.__dict__)
        else:
            movement_config = MovementConfig()
    
    def step(direction: str, target: tuple) -> None:
        """
        Performs one movement step in the given DIRECTION towards TARGET.
        Auto-generated by create_step_function().
        """
        # Handle custom vertical movement
        if direction == 'up' and custom_vertical_up:
            custom_vertical_up()
            return
        if direction == 'down' and custom_vertical_down:
            custom_vertical_down()
            return
        
        # Use appropriate step implementation
        if movement_type == MovementType.TELEPORT:
            _teleport_step(direction, target, skill_key, movement_config)
        elif movement_type == MovementType.FLASH_JUMP:
            _flash_jump_step(direction, target, skill_key, jump_key, movement_config)
        elif movement_type == MovementType.ROPE_ONLY:
            # Just walk - no horizontal skill
            if direction in ['left', 'right']:
                key_down(direction)
                time.sleep(movement_config.walk_delay)
                key_up(direction)
                time.sleep(0.05)
    
    return step


# ============================================
# Pre-built step functions for common classes
# ============================================

def teleport_step_factory(
    teleport_key: str, 
    jump_key: str = 'space',
    custom_vertical_up: Optional[Callable] = None,
    custom_vertical_down: Optional[Callable] = None,
    **config_overrides
) -> Callable:
    """
    Quick factory for teleport classes (Kanna, Bishop, Lumi, Ice/Lightning).
    
    Usage:
        # Simple - uses defaults
        step = teleport_step_factory(Key.TELEPORT)
        
        # Kanna with double teleport press
        step = teleport_step_factory(Key.TELEPORT, teleport_presses=2)
    
    Args:
        teleport_key: Key to press for teleport skill
        jump_key: Key to press for regular jump (default: 'space')
        custom_vertical_up: Custom function for moving up
        custom_vertical_down: Custom function for moving down  
        **config_overrides: Any MovementConfig fields to override
    """
    cfg = MovementConfig(**{**TELEPORT_CONFIG.__dict__, **config_overrides})
    return create_step_function(
        MovementType.TELEPORT, 
        teleport_key, 
        jump_key, 
        cfg,
        custom_vertical_up=custom_vertical_up,
        custom_vertical_down=custom_vertical_down
    )


def flash_jump_step_factory(
    flash_jump_key: str, 
    jump_key: str = 'space',
    custom_vertical_up: Optional[Callable] = None,
    custom_vertical_down: Optional[Callable] = None,
    **config_overrides
) -> Callable:
    """
    Quick factory for flash jump classes (most classes).
    
    Usage:
        # Simple - uses defaults with stage fright
        step = flash_jump_step_factory(Key.FLASH_JUMP)
        
        # Night Lord with Shadow Leap for vertical
        def shadow_leap_up():
            time.sleep(0.5)
            press(Key.SHADOW_LEAP, 1)
            time.sleep(0.5)
        
        step = flash_jump_step_factory(
            Key.FLASH_JUMP,
            custom_vertical_up=shadow_leap_up
        )
        
        # Paladin with Upper Charge for vertical
        def upper_charge():
            time.sleep(0.15)
            press(Key.UPPER_CHARGE, 1)
            time.sleep(1.5)
        
        step = flash_jump_step_factory(
            Key.FLASH_JUMP,
            custom_vertical_up=upper_charge
        )
    
    Args:
        flash_jump_key: Key to press for flash jump skill
        jump_key: Key to press for regular jump (default: 'space')
        custom_vertical_up: Custom function for moving up (e.g., Shadow Leap, Upper Charge)
        custom_vertical_down: Custom function for moving down
        **config_overrides: Any MovementConfig fields to override
    """
    cfg = MovementConfig(**{**FLASH_JUMP_CONFIG.__dict__, **config_overrides})
    return create_step_function(
        MovementType.FLASH_JUMP, 
        flash_jump_key, 
        jump_key, 
        cfg,
        custom_vertical_up=custom_vertical_up,
        custom_vertical_down=custom_vertical_down
    )


# =============================================================================
# STANDALONE MOVEMENT COMMANDS
# =============================================================================
# These are for use in routine Command classes (FlashJump, Teleport)
# The step factory is for pathfinding; these are for explicit directional movement.

def flash_jump(direction: str, flash_jump_key: str, gap: float = 0.09, 
               brake: bool = True, stage_fright: bool = True) -> None:
    """
    Perform a flash jump in the given direction.
    
    Use this in FlashJump Command classes instead of duplicating key press logic.
    Uses the same timing as the step factory for consistency.
    
    Args:
        direction: 'left', 'right', 'up', or 'down'
        flash_jump_key: Key to press for flash jump
        gap: Gap between flash jump presses for reliability (default: 0.09)
        brake: Whether to hold opposite direction after jump to stop momentum
        stage_fright: Whether to apply anti-detection randomization
    
    Example:
        from src.common.movement import flash_jump
        
        class FlashJump(Command):
            def __init__(self, direction):
                super().__init__(locals())
                self.direction = settings.validate_arrows(direction)
            
            def main(self):
                flash_jump(self.direction, Key.FLASH_JUMP)
    """
    # Apply stage fright randomization
    if stage_fright and config.stage_fright:
        if utils.bernoulli(0.75):
            time.sleep(utils.rand_float(0.075, 0.10))
    
    # Hold direction before flash jump
    key_down(direction)
    time.sleep(0.035)  # Direction hold time
    
    # Flash jump with gap between presses for reliability
    press(flash_jump_key, 1)
    time.sleep(gap)
    press(flash_jump_key, 1)
    
    key_up(direction)
    
    # Brake by holding opposite direction to decelerate (prevents sliding)
    if brake and direction in ['left', 'right']:
        opposite = 'right' if direction == 'left' else 'left'
        key_down(opposite)
        time.sleep(0.12)
        key_up(opposite)
    
    time.sleep(0.10)  # Post skill delay


def teleport(direction: str, teleport_key: str, jump_key: str = 'space',
             jump: bool = False, presses: int = 1) -> None:
    """
    Teleport in the given direction.
    
    Use this in Teleport Command classes instead of duplicating key press logic.
    
    Args:
        direction: 'left', 'right', 'up', or 'down'
        teleport_key: Key to press for teleport
        jump_key: Key for jump (used for jump+teleport combos)
        jump: Whether to jump before teleporting
        presses: Number of teleport key presses (Kanna uses 2)
    
    Example:
        from src.common.movement import teleport
        
        class Teleport(Command):
            def __init__(self, direction, jump='False'):
                super().__init__(locals())
                self.direction = settings.validate_arrows(direction)
                self.jump = settings.validate_boolean(jump)
            
            def main(self):
                teleport(self.direction, Key.TELEPORT, jump=self.jump)
    """
    time.sleep(0.02)  # Initial stabilization
    
    # For up/down, use 2 presses minimum unless specified
    actual_presses = presses
    if presses == 1 and direction in ['up', 'down']:
        actual_presses = 2
    
    # Hold direction before teleport (except 'up' which is held after jump)
    if direction != 'up':
        key_down(direction)
        time.sleep(0.035)  # Direction delay
    
    # Optional jump for platform interaction
    if jump:
        if direction == 'down':
            press(jump_key, 3, down_time=0.1)
        else:
            press(jump_key, 1)
    
    # 'Up' direction is held after jump
    if direction == 'up':
        key_down(direction)
        time.sleep(0.035)
    
    # Execute teleport
    press(teleport_key, actual_presses)
    key_up(direction)
    
    time.sleep(0.10)  # Post skill delay
