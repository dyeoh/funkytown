"""
Command Book Timing Helpers
===========================

This module provides easy-to-use timing functions for command books.
All timings automatically adapt to system performance (VM, low-end, high-end).

Usage in command books:
    from src.common.command_timing import t
    
    # Simple delays
    t.sleep_after_key()      # After pressing a key
    t.sleep_after_skill()    # After using a skill
    t.sleep_after_teleport() # After teleporting
    t.sleep_after_jump()     # After jumping
    
    # Get timing values
    delay = t.key_delay()    # Get key press delay
    delay = t.skill_delay()  # Get skill cast delay
    
    # Direction key helper
    t.hold_direction('left', duration=0.1)  # Hold direction key

Human-readable timing categories:
    - INSTANT:  ~0.03s - For rapid inputs
    - FAST:     ~0.05s - For quick actions  
    - NORMAL:   ~0.10s - For standard actions
    - SLOW:     ~0.20s - For animations
    - SKILL:    ~0.30s - For skill casts
    - TELEPORT: ~0.50s - For teleports
    - BUFF:     ~0.50s - For buff animations
"""

import time
from typing import Optional
from src.common.timing import timing


class CommandTiming:
    """
    Human-readable timing helper for command books.
    
    All methods automatically scale based on system performance profile.
    """
    
    # ==========================================
    # Base Timing Constants (in seconds)
    # These are multiplied by the system profile
    # ==========================================
    
    # Input timing
    _KEY_PRESS = 0.04         # Single key press
    _KEY_HOLD_MIN = 0.05      # Minimum key hold time
    _DIRECTION_HOLD = 0.08    # Direction key hold before action
    
    # Action timing
    _AFTER_JUMP = 0.10        # Recovery after jump
    _AFTER_SKILL = 0.15       # Recovery after skill
    _AFTER_ATTACK = 0.12      # Recovery after attack
    _AFTER_BUFF = 0.40        # Animation after buff
    
    # Movement timing
    _AFTER_TELEPORT = 0.15    # Recovery after teleport
    _AFTER_FLASH_JUMP = 0.12  # Recovery after flash jump
    _AFTER_ROPE = 0.30        # Recovery after rope lift
    _POSITION_SETTLE = 0.05   # Time for position to update
    
    # Combo timing
    _BETWEEN_INPUTS = 0.03    # Gap between combo inputs
    _BETWEEN_SKILLS = 0.20    # Gap between skill uses
    
    # ==========================================
    # Sleep Methods - Call these after actions
    # ==========================================
    
    def sleep_instant(self) -> None:
        """Minimal delay for rapid inputs (~30ms scaled)"""
        time.sleep(self._scale(0.03))
    
    def sleep_fast(self) -> None:
        """Fast delay for quick actions (~50ms scaled)"""
        time.sleep(self._scale(0.05))
    
    def sleep_normal(self) -> None:
        """Normal delay for standard actions (~100ms scaled)"""
        time.sleep(self._scale(0.10))
    
    def sleep_slow(self) -> None:
        """Slow delay for animations (~200ms scaled)"""
        time.sleep(self._scale(0.20))
    
    def sleep_after_key(self) -> None:
        """Sleep after pressing a single key"""
        time.sleep(self._scale(self._KEY_PRESS))
    
    def sleep_after_jump(self) -> None:
        """Sleep after jumping (airborne recovery)"""
        time.sleep(self._scale(self._AFTER_JUMP))
    
    def sleep_after_skill(self) -> None:
        """Sleep after using a skill"""
        time.sleep(self._scale(self._AFTER_SKILL))
    
    def sleep_after_attack(self) -> None:
        """Sleep after an attack"""
        time.sleep(self._scale(self._AFTER_ATTACK))
    
    def sleep_after_buff(self) -> None:
        """Sleep after activating a buff"""
        time.sleep(self._scale(self._AFTER_BUFF))
    
    def sleep_after_teleport(self) -> None:
        """Sleep after teleporting"""
        time.sleep(self._scale(self._AFTER_TELEPORT))
    
    def sleep_after_flash_jump(self) -> None:
        """Sleep after flash jumping"""
        time.sleep(self._scale(self._AFTER_FLASH_JUMP))
    
    def sleep_after_rope(self) -> None:
        """Sleep after using rope lift"""
        time.sleep(self._scale(self._AFTER_ROPE))
    
    def sleep_between_inputs(self) -> None:
        """Sleep between combo inputs"""
        time.sleep(self._scale(self._BETWEEN_INPUTS))
    
    def sleep_between_skills(self) -> None:
        """Sleep between consecutive skills"""
        time.sleep(self._scale(self._BETWEEN_SKILLS))
    
    def sleep_for_position(self) -> None:
        """Sleep to allow position to update"""
        time.sleep(self._scale(self._POSITION_SETTLE))
    
    def sleep(self, seconds: float) -> None:
        """
        Sleep for a custom duration (scaled by profile).
        
        Args:
            seconds: Base duration in seconds
        """
        time.sleep(self._scale(seconds))
    
    def sleep_raw(self, seconds: float) -> None:
        """
        Sleep for an exact duration (NOT scaled).
        Use sparingly - prefer scaled sleeps.
        
        Args:
            seconds: Exact duration in seconds
        """
        time.sleep(seconds)
    
    # ==========================================
    # Timing Value Getters - For press() calls
    # ==========================================
    
    def key_delay(self) -> float:
        """Get scaled key press delay for press() down_time"""
        return self._scale(self._KEY_PRESS)
    
    def key_hold(self, base: float = 0.1) -> float:
        """
        Get scaled key hold duration.
        
        Args:
            base: Base hold time in seconds
        """
        return self._scale(max(self._KEY_HOLD_MIN, base))
    
    def direction_delay(self) -> float:
        """Get scaled delay for direction key registration"""
        return self._scale(self._DIRECTION_HOLD)
    
    def skill_delay(self) -> float:
        """Get scaled skill cast delay"""
        return self._scale(self._AFTER_SKILL)
    
    def buff_delay(self) -> float:
        """Get scaled buff animation delay"""
        return self._scale(self._AFTER_BUFF)
    
    def teleport_delay(self) -> float:
        """Get scaled teleport recovery delay"""
        return self._scale(self._AFTER_TELEPORT)
    
    def attack_delay(self) -> float:
        """Get scaled attack recovery delay"""
        return self._scale(self._AFTER_ATTACK)
    
    # ==========================================
    # Helper Methods
    # ==========================================
    
    def hold_direction(self, direction: str, duration: float = 0.1) -> None:
        """
        Hold a direction key for a scaled duration.
        
        Args:
            direction: 'left', 'right', 'up', 'down'
            duration: Base hold duration
        """
        from src.common.vkeys import key_down, key_up
        key_down(direction)
        time.sleep(self._scale(duration))
        key_up(direction)
    
    def wait_for_animation(self, frames: int = 30) -> None:
        """
        Wait for an animation to complete.
        
        Args:
            frames: Approximate number of animation frames (at 60fps)
        """
        # Convert frames to seconds assuming 60fps base
        seconds = frames / 60.0
        time.sleep(self._scale(seconds))
    
    # ==========================================
    # Internal Methods
    # ==========================================
    
    def _scale(self, base_time: float) -> float:
        """Scale a base time by the system performance multiplier."""
        return base_time * timing.multiplier
    
    @property
    def multiplier(self) -> float:
        """Current timing multiplier (1.0 = high-end, 3.5 = VM)"""
        return timing.multiplier
    
    @property
    def profile(self) -> str:
        """Current performance profile name"""
        return timing.profile.value


# Global instance for easy import
t = CommandTiming()


# ==========================================
# Convenience Timing Decorators
# ==========================================

def with_delay_after(delay_method: str = 'sleep_after_skill'):
    """
    Decorator to add a delay after a method executes.
    
    Usage:
        @with_delay_after('sleep_after_buff')
        def main(self):
            press(Key.BUFF, 1)
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            result = func(*args, **kwargs)
            getattr(t, delay_method)()
            return result
        return wrapper
    return decorator


def with_direction_keys(direction_key: str):
    """
    Decorator to wrap a method with direction key down/up.
    
    Usage:
        @with_direction_keys('left')
        def main(self):
            press(Key.FLASH_JUMP, 2)
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            from src.common.vkeys import key_down, key_up
            key_down(direction_key)
            t.sleep_fast()  # Wait for direction to register
            try:
                result = func(*args, **kwargs)
            finally:
                key_up(direction_key)
            return result
        return wrapper
    return decorator
