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
Movement Types:
    - TELEPORT: Mage-style teleport (Kanna, Bishop, Lumi, Ice/Lightning)
    - FLASH_JUMP: Standard flash jump (most classes)
    - ROPE_ONLY: No horizontal skill, rope for vertical (some classes)
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum

from src.common import config
from src.common.closed_loop import legacy as closed_loop
from src.common.command_timing import t
from src.common.timing import timing
from src.common.vkeys import key_down, key_up, press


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
    teleport_presses: int = 1

    # Flash jump-specific
    flash_jump_presses: int = 2
    flash_jump_gap: float = 0.0         # 0 = single press call with count
    jump_before_flash: bool = False
    brake_after_flash: bool = True      # Hold opposite direction to decelerate
    brake_duration: float = 0.12

    # Vertical movement
    vertical_tolerance_mult: float = 1.5

    # Custom callbacks for special class behavior
    pre_skill_callback: Callable | None = None
    post_skill_callback: Callable | None = None


# Default configs for common movement types
TELEPORT_CONFIG = MovementConfig(
    skill_distance=0.12,
    walk_threshold=0.7,
    direction_hold=0.035,
    post_skill_delay=0.10,
    teleport_presses=1,
)

FLASH_JUMP_CONFIG = MovementConfig(
    skill_distance=0.15,
    walk_threshold=0.75,             # Walk more often (up to 0.11 distance) to avoid edge overshoots
    direction_hold=0.035,
    post_skill_delay=0.12,           # Allow position to update after landing
    flash_jump_presses=2,
    flash_jump_gap=0.0,              # No delay between presses by default
)


# =============================================================================
# FLASH JUMP HELPER FOR JUMP ATTACKS
# =============================================================================

def do_flash_jump(flash_jump_key, presses: int = 2, gap: float = 0.0):
    """
    Perform flash jump key presses with gap for reliability.

    Use this in jump attack commands where you need to flash jump
    then immediately attack in the air.

    Args:
        flash_jump_key: The key to press for flash jump
        presses: Number of times to press (2 for standard, 3 for xbow triple)
        gap: Time between presses for reliable registration

    Example:
        key_down(direction)
        do_flash_jump(Key.FLASH_JUMP)
        press(Key.ATTACK, 1)
        key_up(direction)
    """
    for i in range(presses):
        if i > 0:
            time.sleep(gap)
        press(flash_jump_key, 1)


def _should_walk(distance: float, movement_config: MovementConfig) -> bool:
    """Determine if we should walk instead of using movement skill."""
    threshold = movement_config.skill_distance * movement_config.walk_threshold
    return distance < threshold


# Teleport key timing (fast tap)
_TELEPORT_DOWN_TIME = 0.03
_TELEPORT_UP_TIME = 0.01


def _walk(direction: str, walk_delay: float, settle_time: float = 0.05) -> None:
    """Walk by holding direction key briefly."""
    key_down(direction)
    time.sleep(walk_delay)
    key_up(direction)
    time.sleep(settle_time)


# =============================================================================
# ROPE CONNECT WITH ACTIVE MONITORING
# =============================================================================

def wait_for_y_stable(
    poll_interval: float = None,
    threshold: float = 0.002,
    required_stable: int = 2,
    max_checks: int = None,
    max_time: float = None,
    settle_time: float = 0.0,
) -> bool:
    """
    Wait for Y position to stabilize (character has landed/stopped moving).

    Shared utility for both rope_with_monitoring (movement.py) and Adjust
    (components.py). Supports count-based and/or time-based termination.

    Args:
        poll_interval: Time between position checks (default 0.05s).
        threshold: Y movement threshold to consider "stable"
        required_stable: Consecutive stable polls required
        max_checks: Maximum poll iterations (count-based limit)
        max_time: Maximum wall-clock time (time-based limit)
        settle_time: Extra sleep after stabilization (0 = none)

    If both max_checks and max_time are None, defaults to max_checks=10.
    If both are set, whichever limit is reached first ends the wait.

    Returns:
        True if Y stabilized, False if timed out
    """
    if poll_interval is None:
        poll_interval = 0.05

    if max_checks is None and max_time is None:
        max_checks = 10

    stable_count = 0
    prev_y = config.player_pos[1]
    start_time = time.perf_counter()
    checks = 0

    while True:
        if max_checks is not None and checks >= max_checks:
            break
        if max_time is not None and time.perf_counter() - start_time >= max_time:
            break

        time.sleep(poll_interval)
        curr_y = config.player_pos[1]
        checks += 1

        if abs(curr_y - prev_y) < threshold:
            stable_count += 1
            if stable_count >= required_stable:
                if settle_time > 0:
                    time.sleep(settle_time)
                return True
        else:
            stable_count = 0
        prev_y = curr_y

    if settle_time > 0:
        time.sleep(settle_time)
    return False


def rope_with_monitoring(
    rope_key: str,
    target_y: float = None,
    cancel_key: str = 'space',
    max_rope_time: float = 2.0,
    reach_tolerance: float = 0.015,
    poll_interval: float = None,
    min_start_delay: float = None,
    stopped_threshold: float = 0.002,
    settle_time: float = None,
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
        poll_interval: How often to check position (adaptive if None)
        min_start_delay: Minimum delay before checking position (adaptive if None)
        stopped_threshold: Y movement threshold to detect "stopped moving"
        settle_time: Time to wait after reaching target/landing (adaptive if None)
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
    # Fixed defaults — no adaptive scaling, native hardware assumed
    if poll_interval is None:
        poll_interval = timing.get('position_update')  # 0.03s
    if min_start_delay is None:
        min_start_delay = 0.10
    if settle_time is None:
        settle_time = 0.08

    # Start rope
    press(rope_key, 1, down_time=0.05)

    if target_y is None:
        # No target specified, use fallback sleep
        if fallback_sleep is not None:
            time.sleep(fallback_sleep)
        else:
            t.sleep_after_rope()
        return False

    start_time = time.perf_counter()
    start_y = config.player_pos[1]

    # Determine direction: going_up means target_y < start_y (lower Y = higher on screen)
    going_up = target_y < start_y
    y_distance = abs(target_y - start_y)

    # --- Parameters for short vs long distances ---
    base_fast_poll = timing.get('position_update') * 0.5  # 0.015s

    if y_distance < 0.08:
        # VERY SHORT rope (<0.08): Fast polling, early cancel to compensate
        # for rope cancel-to-stop overshoot (~0.05 observed).
        poll_interval = min(poll_interval, base_fast_poll)
        reach_tolerance = max(reach_tolerance, 0.045)
        min_start_delay = 0.05
    elif y_distance < 0.10:
        # SHORT rope: Fast polling, moderate tolerance
        poll_interval = min(poll_interval, base_fast_poll)
        reach_tolerance = max(reach_tolerance, y_distance * 0.30)
        min_start_delay = min(min_start_delay, 0.06)

    # Minimum CORRECT-DIRECTION movement before stopped detection can trigger
    # Higher than before (0.02 vs 0.01) to prevent jitter-triggered false stops
    MIN_MOVEMENT_REQUIRED = 0.02

    # Minimum elapsed time before stopped detection is allowed
    min_stopped_time = min_start_delay + max(0.06, y_distance * 1.5)

    # Wait minimum time for rope to start moving
    time.sleep(min_start_delay)

    # Monitor position
    prev_y = config.player_pos[1]
    stopped_count = 0
    STOPPED_REQUIRED = 2  # 2 consecutive stable polls (native hardware, no VM jitter)

    # Platform tolerance for verifying stopped position is near target
    NEAR_TARGET_TOLERANCE = 0.025

    while time.perf_counter() - start_time < max_rope_time:
        current_y = config.player_pos[1]
        elapsed = time.perf_counter() - start_time

        # Check if we've reached or passed the target Y (position-based)
        if going_up:
            reached = current_y <= target_y + reach_tolerance
        else:
            reached = current_y >= target_y - reach_tolerance

        if reached:
            press(cancel_key, 1, down_time=0.05)
            wait_for_y_stable(poll_interval, stopped_threshold, 3, max_time=0.5, settle_time=settle_time)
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

    # Timeout — cancel rope (character may still be climbing) and settle
    press(cancel_key, 1, down_time=0.05)
    time.sleep(settle_time)
    return False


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

    # Pre-skill callback
    if movement_config.pre_skill_callback:
        movement_config.pre_skill_callback()

    # HORIZONTAL MOVEMENT
    if direction in ('left', 'right'):
        if _should_walk(abs(d_x), movement_config):
            _walk(direction, movement_config.walk_delay)
        else:
            try:
                key_down(direction)
                time.sleep(movement_config.direction_hold)
                press(skill_key, movement_config.teleport_presses,
                      down_time=_TELEPORT_DOWN_TIME, up_time=_TELEPORT_UP_TIME)
            finally:
                key_up(direction)
            time.sleep(movement_config.post_skill_delay)

    # VERTICAL MOVEMENT
    elif direction in ('up', 'down'):
        press('space', 1)
        try:
            key_down(direction)
            time.sleep(movement_config.direction_hold)
            press(skill_key, movement_config.teleport_presses,
                  down_time=_TELEPORT_DOWN_TIME, up_time=_TELEPORT_UP_TIME)
        finally:
            key_up(direction)
        time.sleep(movement_config.post_skill_delay)

    # Post-skill callback
    if movement_config.post_skill_callback:
        movement_config.post_skill_callback()


def _flash_jump_step(
    direction: str, target: tuple, skill_key: str, jump_key: str, movement_config: MovementConfig
) -> None:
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

    # Pre-skill callback
    if movement_config.pre_skill_callback:
        movement_config.pre_skill_callback()

    # VERTICAL MOVEMENT — caller (Move) already validated the distance threshold.
    # No redundant tolerance check here; the caller decides when vertical movement
    # is needed. Without this, a dead zone exists between Move's threshold
    # (move_tolerance / √2 ≈ 0.050) and step's threshold (move_tolerance × 1.5 = 0.105)
    # where step(down) silently does nothing.
    if direction == 'up':
        # Regular jump can't reach upper platforms for flash jump classes.
        # Vertical positioning is handled by Adjust._move_up() via rope/teleport.
        return
    elif direction == 'down':
        press(jump_key, 1)
        time.sleep(movement_config.post_skill_delay)
        return

    # HORIZONTAL MOVEMENT
    if direction in ('left', 'right'):
        if _should_walk(abs(d_x), movement_config):
            _walk(direction, movement_config.walk_delay)
        else:
            # Use flash jump
            if movement_config.jump_before_flash:
                press(jump_key, 1)
                time.sleep(0.03)

            # Flash jump with optional gap between presses
            if movement_config.flash_jump_gap > 0:
                for i in range(movement_config.flash_jump_presses):
                    press(skill_key, 1)
                    if i < movement_config.flash_jump_presses - 1:
                        time.sleep(movement_config.flash_jump_gap)
            else:
                press(skill_key, movement_config.flash_jump_presses)

            # Brake by holding opposite direction to decelerate
            # This prevents sliding off platform edges after landing
            if movement_config.brake_after_flash:
                opposite = 'right' if direction == 'left' else 'left'
                try:
                    key_down(opposite)
                    time.sleep(movement_config.brake_duration)
                finally:
                    key_up(opposite)

            time.sleep(movement_config.post_skill_delay)

    # Post-skill callback
    if movement_config.post_skill_callback:
        movement_config.post_skill_callback()


def create_step_function(
    movement_type: MovementType,
    skill_key: str,
    jump_key: str = 'space',
    movement_config: MovementConfig | None = None,
    custom_vertical_up: Callable | None = None,
    custom_vertical_down: Callable | None = None,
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
            movement_config = replace(TELEPORT_CONFIG)
        elif movement_type == MovementType.FLASH_JUMP:
            movement_config = replace(FLASH_JUMP_CONFIG)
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
        elif movement_type == MovementType.ROPE_ONLY and direction in ('left', 'right'):
            _walk(direction, movement_config.walk_delay)

    # Attach walk threshold so Move can read it and decide
    # continuous walk vs step() (flash jump) appropriately.
    step.walk_threshold = movement_config.skill_distance * movement_config.walk_threshold
    return step


# ============================================
# Pre-built step functions for common classes
# ============================================

def _movement_step_factory(
    movement_type: MovementType,
    default_config: MovementConfig,
    primary_key: str,
    jump_key: str,
    custom_vertical_up: Callable | None,
    custom_vertical_down: Callable | None,
    config_overrides: dict,
) -> Callable:
    """Shared implementation for teleport_step_factory/flash_jump_step_factory
    — both are thin, differently-named wrappers around the same construction."""
    cfg = replace(default_config, **config_overrides)
    return create_step_function(
        movement_type,
        primary_key,
        jump_key,
        cfg,
        custom_vertical_up=custom_vertical_up,
        custom_vertical_down=custom_vertical_down
    )


def teleport_step_factory(
    teleport_key: str,
    jump_key: str = 'space',
    custom_vertical_up: Callable | None = None,
    custom_vertical_down: Callable | None = None,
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
    return _movement_step_factory(
        MovementType.TELEPORT, TELEPORT_CONFIG, teleport_key, jump_key,
        custom_vertical_up, custom_vertical_down, config_overrides
    )


def flash_jump_step_factory(
    flash_jump_key: str,
    jump_key: str = 'space',
    custom_vertical_up: Callable | None = None,
    custom_vertical_down: Callable | None = None,
    **config_overrides
) -> Callable:
    """
    Quick factory for flash jump classes (most classes).

    Usage:
        # Simple - uses defaults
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
    return _movement_step_factory(
        MovementType.FLASH_JUMP, FLASH_JUMP_CONFIG, flash_jump_key, jump_key,
        custom_vertical_up, custom_vertical_down, config_overrides
    )


# Self-calibrated deceleration coast time, shared across all MicroWalker
# instances (and therefore across command books) so the first walk of a
# fresh instance benefits from prior coast-distance observations instead
# of starting from the DECEL_TIME default every time.
_shared_calibrated_decel = None


class MicroWalker:
    """Smooth, precision walking toward an X target.

    Extracted from Adjust._micro_walk (previously ~260 lines living only on
    Adjust) so Move can share the same precision-walking behavior instead of
    reimplementing a simpler, less accurate version independently. Handles
    distance-tiered probing, EMA velocity-predictive stopping, self-
    calibrating deceleration, and stuck/edge detection.

    Instantiate once per Move/Adjust execution and call walk() repeatedly —
    edge-hit count and held-direction state persist across calls within the
    same instance; calibrated deceleration also persists globally across
    instances via the module-level _shared_calibrated_decel.
    """

    WALK_OK = 0
    WALK_EDGE = 1
    WALK_STUCK = 2
    WALK_FAILED = 3  # closed-loop walker only: gave up / timed out / lost the position

    LONG_DISTANCE = 0.06           # Skip probes, walk fast
    SHORT_DISTANCE = 0.03          # Fine-tune with small steps
    EDGE_Y_THRESHOLD = 0.020       # Y change threshold for edge detection
    EDGE_Y_THRESHOLD_STRICT = 0.010  # Stricter check for safety probe (half of normal)

    DECEL_TIME = 0.022              # Game deceleration coast after key release (seconds)
    DECEL_CALIBRATION_ALPHA = 0.3   # EMA alpha for self-calibrating deceleration time
    MARGIN_VELOCITY_SCALE = 0.012   # Stop margin per unit velocity
    POSITION_LATENCY = 0.015        # Initial capture->position pipeline lag estimate (seconds)

    EMA_ALPHA = 0.35            # Base EMA smoothing factor for velocity
    EMA_EXPECTED_DT = 0.005     # Expected poll interval for alpha normalization
    MIN_VELOCITY_SAMPLES = 3    # Minimum fresh samples before trusting velocity
    LATENCY_EMA_ALPHA = 0.2     # EMA alpha for runtime latency estimation

    PIXEL_QUANTUM = 0.0042      # One minimap pixel in normalized units (~1/238)

    def __init__(self, log=None, decel_time=None, decel_calibration_alpha=None,
                 margin_velocity_scale=None, position_latency=None):
        """
        Args:
            log: Optional callable(str) for debug logging (e.g. Adjust._log).
                 Defaults to a no-op.
            decel_time, decel_calibration_alpha, margin_velocity_scale,
            position_latency: Optional per-class velocity-prediction tuning
                overrides (e.g. a command book's Adjust subclass overriding
                the default DECEL_TIME for a faster/slower class). Each
                defaults to the matching class constant.
        """
        self._log = log or (lambda message: None)
        self._held_direction = None
        self._edge_hit_count = 0
        self._decel_time = decel_time if decel_time is not None else self.DECEL_TIME
        self._decel_calibration_alpha = (
            decel_calibration_alpha if decel_calibration_alpha is not None else self.DECEL_CALIBRATION_ALPHA)
        self._margin_velocity_scale = (
            margin_velocity_scale if margin_velocity_scale is not None else self.MARGIN_VELOCITY_SCALE)
        self._position_latency = position_latency if position_latency is not None else self.POSITION_LATENCY
        self._measured_latency = self._position_latency

        global _shared_calibrated_decel
        self._calibrated_decel = (
            _shared_calibrated_decel if _shared_calibrated_decel is not None else self._decel_time
        )

    def reset(self):
        """Reset per-run state (edge hits, held direction) for a fresh Move/Adjust execution.

        Calibrated deceleration and measured latency are intentionally NOT
        reset — they represent learned pipeline characteristics that stay
        useful across runs.
        """
        self.release_direction()
        self._edge_hit_count = 0

    def update_direction(self, new_direction):
        """Update held direction key. Only changes key state if direction changed.

        Public — callers that press a direction key outside of walk()
        (e.g. Move's flash-jump/step dispatch) should still go through this
        so there's a single source of truth for "which key is currently
        held," avoiding a desynced/stuck key between two independent
        trackers.
        """
        if self._held_direction != new_direction:
            if self._held_direction:
                key_up(self._held_direction)
            if new_direction:
                key_down(new_direction)
            self._held_direction = new_direction

    def release_direction(self):
        """Release any held direction key."""
        if self._held_direction:
            key_up(self._held_direction)
            self._held_direction = None

    # Poll-loop tuning (module-level constants — not per-instance/per-class
    # tunable, unlike the DECEL_TIME-family constructor overrides).
    _CAUTIOUS_MIN_WALK = 0.025
    _STUCK_RECHECK_SEC = 0.075      # Re-check every 75ms after grace
    _STUCK_PATIENCE_SEC = 0.05      # Brief wait to confirm stuck before re-tapping
    _STUCK_THRESHOLD = 0.002
    _MAX_RETAPS = 2                 # Allow 2 retaps before giving up
    _MAX_WALK_POLLS = 200
    _POLL_INTERVAL_FAR = 0.005      # 5ms when far from target
    _POLL_INTERVAL_NEAR = 0.003     # 3ms for fine control near target
    _NEAR_TARGET_THRESHOLD = 0.02   # Switch to fine polling below this distance

    def walk(self, direction, target_x):
        """
        Smooth walking with real-time edge detection and momentum compensation.

        Uses distance-based behavior:
        - Long distance (>LONG_DISTANCE): Fast continuous walk, skip probes for speed
        - Medium distance: Probe with opposite-direction braking, then walk
        - Short distance (<SHORT_DISTANCE): Fine-tuning with small cautious steps

        Returns:
            WALK_OK (0): Reached target normally
            WALK_EDGE (1): Edge was hit (fell off)
            WALK_STUCK (2): Character didn't move (stuck at wall/boundary)
        """
        if closed_loop.enabled():
            result = self._closed_loop_walk(target_x)
            if result is not None:
                return result

        start_x = config.player_pos[0]
        start_y = config.player_pos[1]

        walk_start, early_result = self._start_walk(direction, target_x, start_x, start_y)
        if early_result is not None:
            return early_result
        walk_start_x, walk_start_y = walk_start

        target_x = self._apply_cautious_clamp(direction, target_x, walk_start_x)
        self.update_direction(direction)

        poll_result, release_x, release_velocity = self._poll_until_stop(
            direction, target_x, walk_start_y)
        if poll_result is not None:
            return poll_result

        return self._finalize_walk(direction, start_x, target_x, release_x, release_velocity)

    def _closed_loop_walk(self, target_x):
        """Trial: walk with the monorepo's closed-loop walker (movement.closed_loop_walker).

        Returns a WALK_* code, or None when capture has no position sample yet
        (the legacy walk runs instead).
        """
        self.release_direction()
        outcome = closed_loop.walk_relative(target_x, log=self._closed_loop_log)
        if outcome is None:
            return None
        return closed_loop.to_legacy_result(
            outcome.result, self.WALK_OK, self.WALK_EDGE, self.WALK_STUCK, self.WALK_FAILED)

    @staticmethod
    def _closed_loop_log(line):
        print(line)  # once (Adjust's own debug log would print it a second time)

    def _start_walk(self, direction, target_x, start_x, start_y):
        """Decide the walk's starting position: skip straight to walking for
        long/short distances, or probe first (continuous hold + opposite-
        direction brake, preventing double-tap dash on classes like
        Mechanic) for medium distances after a prior edge hit.

        Returns:
            ((walk_start_x, walk_start_y), None) to proceed with the main
            walk, or (None, early_result) if walk() should return
            early_result immediately (edge hit or probe already reached
            target).
        """
        distance = abs(target_x - start_x)

        # Skip probes for long distances (speed), short distances (micro-adjustments),
        # and when no edges have been hit (probe overhead not justified)
        skip_probes = (distance > self.LONG_DISTANCE or distance < self.SHORT_DISTANCE
                       or self._edge_hit_count == 0)

        if skip_probes:
            # For short distances, fresh key press to avoid held-key stuck state
            if distance < self.SHORT_DISTANCE and self._held_direction == direction:
                key_up(direction)
                time.sleep(0.008)
                key_down(direction)
            else:
                self.update_direction(direction)
            return (start_x, start_y), None

        opposite = 'right' if direction == 'left' else 'left'

        key_down(direction)
        time.sleep(0.010)  # Safety checkpoint

        # Early edge detection while still holding direction key
        safety_y = config.player_pos[1]
        if safety_y - start_y > self.EDGE_Y_THRESHOLD_STRICT:
            key_up(direction)
            self._edge_hit_count += 1
            self._log(f"  ⚠ Platform edge detected! Safety check Y fell from "
                      f"{start_y:.4f} to {safety_y:.4f}")
            return None, self.WALK_EDGE

        # Continue holding for probe (total hold: ~35ms)
        time.sleep(0.025)
        key_up(direction)

        # Opposite-direction brake: decelerate before main walk
        key_down(opposite)
        time.sleep(0.008)
        key_up(opposite)
        time.sleep(0.015)  # Settle for position update

        probe_x = config.player_pos[0]
        probe_y = config.player_pos[1]

        # Check if we fell during probe
        if probe_y - start_y > self.EDGE_Y_THRESHOLD:
            self._edge_hit_count += 1
            self._log(f"  ⚠ Edge detected in probe! Y fell from {start_y:.4f} to "
                      f"{probe_y:.4f} (hit #{self._edge_hit_count})")
            return None, self.WALK_EDGE

        # Check if probe already reached target
        reached = (direction == 'left' and probe_x <= target_x) or \
                  (direction == 'right' and probe_x >= target_x)
        if reached:
            self._log(f"  Walk {direction}: {start_x:.4f} → {probe_x:.4f} (probe reached target)")
            return None, self.WALK_OK

        return (probe_x, probe_y), None

    def _apply_cautious_clamp(self, direction, target_x, walk_start_x):
        """After hitting edges before, limit this walk's distance so a
        misjudged platform boundary costs a short overshoot, not a fall."""
        if self._edge_hit_count <= 0:
            return target_x

        remaining = abs(target_x - walk_start_x)
        max_distance = min(self.LONG_DISTANCE, max(self._CAUTIOUS_MIN_WALK, remaining * 0.5))
        if remaining > max_distance:
            clamped = walk_start_x + (-max_distance if direction == 'left' else max_distance)
            self._log(f"  (Cautious mode: limiting walk to {max_distance:.3f})")
            return clamped
        return target_x

    def _poll_until_stop(self, direction, target_x, walk_start_y):
        """Poll position while walking with EMA velocity-based predictive
        stopping, wall-clock stuck detection, and edge detection.

        Time-adaptive EMA naturally handles frame drops: stale samples (no
        position change) are skipped, and variable dt between fresh samples
        adjusts the effective alpha so delayed frames don't distort the
        velocity estimate.

        Stuck detection uses wall-clock time (not poll counts) so it behaves
        consistently regardless of the adaptive poll interval (3ms near vs
        5ms far). The grace period accommodates the full VM input pipeline:
        key press -> game register -> minimap update -> screen capture ->
        position read. Adaptive stuck grace scales with VM performance
        profile — base 150ms scales to 525ms on 3.5x VMs via timing
        multiplier.

        Returns:
            (early_result, release_x, release_velocity) — early_result is
            WALK_EDGE if an edge was hit (caller should return it
            immediately), else None (caller proceeds to _finalize_walk with
            release_x/release_velocity, which are None if the walk ended via
            stuck/poll-exhaustion rather than a predictive stop).
        """
        stuck_grace_sec = 0.15 * max(1.0, timing.get('input_registration') / 0.05)

        ema_velocity = 0.0              # Exponentially-weighted velocity estimate
        fresh_sample_count = 0          # Count of distinct position updates
        last_fresh_x = config.player_pos[0]
        last_fresh_time = time.perf_counter()
        poll_start_x = config.player_pos[0]
        retap_count = 0
        next_stuck_time = time.perf_counter() + stuck_grace_sec
        release_x = None                # Position at predictive stop (for decel calibration)
        release_velocity = None         # Velocity at predictive stop (for decel calibration)

        for _i in range(self._MAX_WALK_POLLS):
            # Adaptive poll interval: faster near target for precision
            remaining_dist = abs(config.player_pos[0] - target_x)
            poll_interval = (
                self._POLL_INTERVAL_NEAR if remaining_dist < self._NEAR_TARGET_THRESHOLD
                else self._POLL_INTERVAL_FAR
            )
            time.sleep(poll_interval)

            now = time.perf_counter()
            current_x = config.player_pos[0]
            current_y = config.player_pos[1]

            # Edge detection
            if current_y - walk_start_y > self.EDGE_Y_THRESHOLD:
                self.release_direction()
                self._edge_hit_count += 1
                self._log(f"  ⚠ Edge detected! Y fell from {walk_start_y:.4f} to "
                          f"{current_y:.4f} (hit #{self._edge_hit_count})")
                time.sleep(0.15)
                return self.WALK_EDGE, None, None

            # Only update velocity from fresh position data (skip stale frames).
            # Stale = position unchanged since last read -> capture hasn't
            # delivered a new frame yet. Including these would dilute velocity
            # toward zero and cause overshoot.
            position_changed = abs(current_x - last_fresh_x) > 1e-9
            if position_changed:
                dt = now - last_fresh_time
                if dt > 0.001:  # Guard against near-zero dt
                    instantaneous_v = (current_x - last_fresh_x) / dt
                    alpha = self.EMA_ALPHA * min(1.0, self.EMA_EXPECTED_DT / dt)
                    ema_velocity = alpha * instantaneous_v + (1.0 - alpha) * ema_velocity

                    # Runtime latency estimation: the gap between polls where
                    # position finally changes is an upper-bound on pipeline lag.
                    if fresh_sample_count > 2:
                        self._measured_latency = (self.LATENCY_EMA_ALPHA * dt
                                            + (1.0 - self.LATENCY_EMA_ALPHA) * self._measured_latency)

                last_fresh_x = current_x
                last_fresh_time = now
                fresh_sample_count += 1

            # Velocity-based predictive stop with adaptive latency compensation
            should_stop = False
            if fresh_sample_count >= self.MIN_VELOCITY_SAMPLES:
                coast_time = self._calibrated_decel + self._measured_latency
                predicted_stop = current_x + ema_velocity * coast_time
                margin = max(self.PIXEL_QUANTUM, abs(ema_velocity) * self._margin_velocity_scale)
                if direction == 'left':
                    should_stop = predicted_stop <= target_x + margin
                else:
                    should_stop = predicted_stop >= target_x - margin
            else:
                # Not enough fresh data yet — use simple position check
                should_stop = (direction == 'left' and current_x <= target_x) or \
                              (direction == 'right' and current_x >= target_x)
            if should_stop:
                release_x = current_x
                release_velocity = ema_velocity
                self.release_direction()
                break

            # Zero-movement detection using wall-clock time.
            # Before re-tapping, a brief patience wait confirms the
            # character is genuinely stuck — not just slow to start on a VM.
            if now >= next_stuck_time:
                moved_since_start = abs(current_x - poll_start_x)
                if moved_since_start < self._STUCK_THRESHOLD:
                    # Patience: wait briefly and re-check before re-tapping.
                    # On VMs, the key may have just registered after the grace
                    # period; a wasteful re-tap would restart the game's input
                    # processing pipeline.
                    time.sleep(self._STUCK_PATIENCE_SEC)
                    patience_x = config.player_pos[0]
                    if abs(patience_x - poll_start_x) >= self._STUCK_THRESHOLD:
                        # Movement appeared — key registered late, skip re-tap
                        poll_start_x = patience_x
                        next_stuck_time = time.perf_counter() + self._STUCK_RECHECK_SEC
                        continue

                    if retap_count < self._MAX_RETAPS:
                        retap_count += 1
                        self._log(f"  ⚠ No movement detected, re-tapping {direction} key "
                                  f"({retap_count}/{self._MAX_RETAPS})")
                        key_up(direction)
                        time.sleep(timing.get('input_registration'))
                        key_down(direction)
                        self._held_direction = direction
                        poll_start_x = current_x  # Reset for next check
                    else:
                        self._log(f"  ✗ Still stuck after {self._MAX_RETAPS} re-tap(s), aborting walk")
                        break
                next_stuck_time = time.perf_counter() + self._STUCK_RECHECK_SEC

        # Release direction key for all exit paths (stuck break, loop exhaustion).
        # should_stop already released; release_direction is a safe no-op then.
        self.release_direction()
        return None, release_x, release_velocity

    def _finalize_walk(self, direction, start_x, target_x, release_x, release_velocity):
        """Settle, self-calibrate deceleration from observed coast distance,
        and determine the final WALK_OK/WALK_STUCK result."""
        # Adaptive pause scaled to measured pipeline latency
        time.sleep(max(0.010, self._measured_latency * 1.2))

        end_x = config.player_pos[0]

        # Persist to module-level state so future MicroWalker instances
        # (across all Move/Adjust executions and command books) start with
        # a calibrated estimate instead of the default DECEL_TIME.
        if release_x is not None and abs(release_velocity) > 0.05:
            actual_coast = abs(end_x - release_x)
            observed_decel = actual_coast / abs(release_velocity) - self._measured_latency
            if observed_decel > 0.002:
                self._calibrated_decel = (self._decel_calibration_alpha * observed_decel
                                          + (1 - self._decel_calibration_alpha) * self._calibrated_decel)
                global _shared_calibrated_decel
                _shared_calibrated_decel = self._calibrated_decel

        actual_distance = abs(end_x - start_x)
        final_error = abs(end_x - target_x)
        self._log(f"  Walk {direction}: {start_x:.4f} → {end_x:.4f} "
                  f"(moved {actual_distance:.4f}, error {final_error:.4f})")

        self._edge_hit_count = max(0, self._edge_hit_count - 1)

        if actual_distance < self._STUCK_THRESHOLD:
            self._log("  ⚠ Walk produced zero movement (stuck)")
            return self.WALK_STUCK

        return self.WALK_OK
