"""
Timing constants and utilities for input/UI delays.

Fixed timing values — no adaptive scaling or performance profiles.
All systems use the same timing for consistent, reproducible behavior.
"""

import time
from typing import Callable, Optional

# =============================================================================
# Base timing constants (seconds)
# =============================================================================
TIMINGS = {
    'key_down': 0.04,
    'key_up': 0.04,
    'click_pre_delay': 0.08,
    'click_post_delay': 0.05,
    'menu_open_wait': 0.5,
    'menu_close_wait': 0.3,
    'button_click_wait': 0.3,
    'teleport_wait': 5.0,
    'frame_stabilize': 0.1,
    'position_update': 0.03,
    'input_registration': 0.05,
    'ui_transition': 0.4,
    'walk_poll': 0.025,
    'template_retry_delay': 0.3,
    'idle_poll': 0.1,
}


class Timing:
    """
    Simple timing accessor.

    Provides the same API surface as the old AdaptiveTiming so that existing
    call-sites (``timing.get('key')``, ``timing.multiplier``, etc.) continue
    to work without changes — but under the hood everything is a fixed 1.0×
    multiplier with no auto-detection, no VM scaling, and no low-power mode.
    """

    def get(self, timing_key: str, extra_multiplier: float = 1.0) -> float:
        """Return the fixed timing value for *timing_key*."""
        base = TIMINGS.get(timing_key, 0.1)
        return base * extra_multiplier

    def get_key_timing(self, is_direction: bool = False) -> tuple:
        """Return ``(down_time, up_time)`` for key presses."""
        base_down = TIMINGS['key_down']
        base_up = TIMINGS['key_up']
        if is_direction:
            return (base_down * 1.2, base_up * 1.2)
        return (base_down, base_up)

    def get_click_timing(self, is_menu: bool = False) -> tuple:
        """Return ``(pre_delay, post_delay)`` for mouse clicks."""
        if is_menu:
            return (TIMINGS['ui_transition'], TIMINGS['button_click_wait'])
        return (TIMINGS['click_pre_delay'], TIMINGS['click_post_delay'])

    # Kept for backward compatibility — always 1.0
    @property
    def multiplier(self) -> float:
        return 1.0

    @property
    def profile(self):
        """Compatibility stub — returns a simple object with a ``.value`` attr."""
        class _Profile:
            value = "fixed"
        return _Profile()


# Global singleton — import with ``from src.common.timing import timing``
timing = Timing()


def adaptive_sleep(base_time: float, **_kwargs) -> None:
    """Sleep for *base_time* seconds.

    Accepts (and ignores) the old ``min_time`` / ``max_time`` keyword
    arguments so existing call-sites don't need updating.
    """
    time.sleep(base_time)


def wait_with_timeout(
    condition_fn: Callable[[], bool],
    timeout: float,
    poll_interval: Optional[float] = None,
) -> bool:
    """Poll *condition_fn* until it returns ``True`` or *timeout* elapses."""
    if poll_interval is None:
        poll_interval = TIMINGS['position_update']
    start = time.time()
    while time.time() - start < timeout:
        if condition_fn():
            return True
        time.sleep(poll_interval)
    return False


def verify_with_retry(
    verify_fn: Callable[[], bool],
    max_attempts: int = 5,
    delay: Optional[float] = None,
) -> bool:
    """Call *verify_fn* up to *max_attempts* times with a fixed delay between."""
    if delay is None:
        delay = TIMINGS['template_retry_delay']
    for attempt in range(max_attempts):
        if verify_fn():
            return True
        if attempt < max_attempts - 1:
            time.sleep(delay)
    return False
