"""
Action Type System
==================

Centralized action categorization for command book timing.

Each Command subclass declares an ACTION_TYPE to get automatic, profile-scaled
pre-conditions and post-delays. This eliminates scattered time.sleep() calls
and ensures consistent behavior across all classes and hardware profiles.

Usage in command books:
    from src.common.action_types import ActionType

    class JumpSplashF(Command):
        ACTION_TYPE = ActionType.JUMP_ATTACK
        
        def main(self):
            # ... just the action logic, no trailing sleep needed
    
    class BotsNTots(Command):
        ACTION_TYPE = ActionType.SUMMON
        
        def main(self):
            press(Key.BOTS_N_TOTS, 2, down_time=t.skill_delay())
            # framework handles post-delay automatically

    class Buff(Command):
        ACTION_TYPE = ActionType.BUFF
        POST_DELAY = 0.40   # override default if needed

Categories:
    SKILL        - Generic skill cast (default)
    ATTACK       - Stationary attack, key-hold
    BUFF         - Buff activation, long animation
    JUMP_ATTACK  - Flash jump + attack mid-air (needs grounded check)
    FLASH_JUMP   - Flash jump movement only (needs grounded check)
    SUMMON       - Summon/placement skill
    COMBO        - Multi-input sequence (timing is internal)
    DROP         - Platform drop-down
    UTILITY      - Non-combat actions (potions, toggles)
    RAW          - Full manual control, framework does nothing
"""

from enum import Enum, auto
from dataclasses import dataclass


class ActionType(Enum):
    """Categories of actions with distinct timing needs."""
    SKILL = auto()          # Generic skill cast
    ATTACK = auto()         # Stationary attack (hold key)
    BUFF = auto()           # Buff activation (long animation)
    JUMP_ATTACK = auto()    # Flash jump + attack mid-air
    FLASH_JUMP = auto()     # Flash jump (movement only)
    SUMMON = auto()         # Summon/placement skill
    COMBO = auto()          # Multi-input combo sequence
    DROP = auto()           # Drop down through platform
    UTILITY = auto()        # Non-combat (potions, toggles)
    RAW = auto()            # No framework timing (manual control)


@dataclass(frozen=True)
class ActionTiming:
    """Timing configuration for an action category.
    
    All durations are base values in seconds, scaled by the performance
    profile multiplier at runtime (1.0× high-end to 3.5× VM).
    """
    pre_settle: float       # Delay before command starts
    post_delay: float       # Delay after command completes
    needs_grounded: bool    # Whether to verify grounded state before executing
    jitter: float = 0.15    # ±jitter fraction for anti-detection (0.15 = ±15%)


# =============================================================================
# Timing Configuration Table
# =============================================================================
# Single source of truth for all action category timing.
# To tune a category, edit ONLY this table — all command books inherit changes.
#
# Guidelines:
#   pre_settle  — time for preceding animation to finish before this command
#   post_delay  — time for this command's animation/movement to complete
#   needs_grounded — True = poll Y-position until stable before executing
#   jitter      — randomization fraction for anti-detection
#
# Note: Commands can override post_delay via POST_DELAY class attribute.
# Note: needs_grounded replaces pre_settle — the grounded check IS the settle.

ACTION_TIMING = {
    ActionType.SKILL:       ActionTiming(pre_settle=0.015, post_delay=0.15, needs_grounded=False),
    ActionType.ATTACK:      ActionTiming(pre_settle=0.015, post_delay=0.12, needs_grounded=False),
    ActionType.BUFF:        ActionTiming(pre_settle=0.015, post_delay=0.40, needs_grounded=False),
    ActionType.JUMP_ATTACK: ActionTiming(pre_settle=0.000, post_delay=0.35, needs_grounded=True),
    ActionType.FLASH_JUMP:  ActionTiming(pre_settle=0.000, post_delay=0.12, needs_grounded=True),
    ActionType.SUMMON:      ActionTiming(pre_settle=0.050, post_delay=0.30, needs_grounded=False),
    ActionType.COMBO:       ActionTiming(pre_settle=0.015, post_delay=0.20, needs_grounded=False),
    ActionType.DROP:        ActionTiming(pre_settle=0.015, post_delay=0.10, needs_grounded=False),
    ActionType.UTILITY:     ActionTiming(pre_settle=0.010, post_delay=0.10, needs_grounded=False),
    ActionType.RAW:         ActionTiming(pre_settle=0.000, post_delay=0.00, needs_grounded=False, jitter=0.0),
}


def get_timing(action_type: ActionType) -> ActionTiming:
    """Get timing configuration for an action type."""
    return ACTION_TIMING[action_type]
