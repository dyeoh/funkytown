"""
Timing constants and utilities for input/UI delays.

Adaptive timing — delays scale with a performance-profile multiplier so the
same base constants work across bare metal and higher-latency environments
(e.g. Hyper-V VM containers). Profile is auto-detected once at import via
`src.common.vm_detect.is_vm_environment()`, with a manual override available
through FUNKYTOWN_PERFORMANCE_PROFILE / FUNKYTOWN_TIMING_MULTIPLIER env vars
for cases auto-detection gets wrong (matches this project's existing
FUNKYTOWN_* env var convention for VM-deployment overrides, e.g.
FUNKYTOWN_API_HOST/PORT in local_settings.py).
"""

import os
import time
from collections.abc import Callable
from enum import Enum

from src.common.vm_detect import is_vm_environment

# =============================================================================
# Base timing constants (seconds) — tuned for a HIGH_END (1.0x) profile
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


class PerformanceProfile(Enum):
    """Performance profiles — how much to multiply base TIMINGS by."""
    HIGH_END = 'high_end'
    MEDIUM = 'medium'
    LOW_END = 'low_end'
    VM = 'vm'


# Same values as the profile system this project used before it was
# temporarily simplified to fixed timing (see git history on this file) —
# already-tuned numbers, not re-derived here.
PROFILE_MULTIPLIERS = {
    PerformanceProfile.HIGH_END: 1.0,
    PerformanceProfile.MEDIUM: 1.5,
    PerformanceProfile.LOW_END: 2.5,
    PerformanceProfile.VM: 3.5,
}

_PROFILE_NAME_MAP = {
    'high_end': PerformanceProfile.HIGH_END,
    'high': PerformanceProfile.HIGH_END,
    'medium': PerformanceProfile.MEDIUM,
    'low_end': PerformanceProfile.LOW_END,
    'low': PerformanceProfile.LOW_END,
    'vm': PerformanceProfile.VM,
}


def _resolve_profile_and_multiplier() -> tuple[PerformanceProfile, float]:
    """Resolve the active profile/multiplier once at import time.

    Priority: FUNKYTOWN_TIMING_MULTIPLIER (exact value) >
    FUNKYTOWN_PERFORMANCE_PROFILE (named profile) > auto-detected VM > HIGH_END.
    """
    custom_multiplier = os.environ.get('FUNKYTOWN_TIMING_MULTIPLIER')
    if custom_multiplier:
        try:
            return PerformanceProfile.VM, float(custom_multiplier)
        except ValueError:
            print(f"[Timing] Invalid FUNKYTOWN_TIMING_MULTIPLIER={custom_multiplier!r}, ignoring")

    env_profile = os.environ.get('FUNKYTOWN_PERFORMANCE_PROFILE', '').lower()
    if env_profile:
        profile = _PROFILE_NAME_MAP.get(env_profile)
        if profile is not None:
            return profile, PROFILE_MULTIPLIERS[profile]
        print(f"[Timing] Unknown FUNKYTOWN_PERFORMANCE_PROFILE={env_profile!r}, ignoring")

    if is_vm_environment():
        return PerformanceProfile.VM, PROFILE_MULTIPLIERS[PerformanceProfile.VM]

    return PerformanceProfile.HIGH_END, PROFILE_MULTIPLIERS[PerformanceProfile.HIGH_END]


class Timing:
    """Timing accessor — applies the resolved performance-profile multiplier."""

    def __init__(self):
        self._profile, self._multiplier = _resolve_profile_and_multiplier()
        print(f"[Timing] Profile: {self._profile.value}, multiplier: {self._multiplier}")

    def get(self, timing_key: str, extra_multiplier: float = 1.0) -> float:
        """Return the profile-scaled timing value for *timing_key*."""
        base = TIMINGS.get(timing_key, 0.1)
        return base * self._multiplier * extra_multiplier

    def get_key_timing(self, is_direction: bool = False) -> tuple:
        """Return ``(down_time, up_time)`` for key presses."""
        base_down = self.get('key_down')
        base_up = self.get('key_up')
        if is_direction:
            return (base_down * 1.2, base_up * 1.2)
        return (base_down, base_up)

    def get_click_timing(self, is_menu: bool = False) -> tuple:
        """Return ``(pre_delay, post_delay)`` for mouse clicks."""
        if is_menu:
            return (self.get('ui_transition'), self.get('button_click_wait'))
        return (self.get('click_pre_delay'), self.get('click_post_delay'))

    @property
    def multiplier(self) -> float:
        return self._multiplier

    @property
    def profile(self) -> PerformanceProfile:
        return self._profile


# Global singleton — import with ``from src.common.timing import timing``
timing = Timing()


def adaptive_sleep(base_time: float, min_time: float = 0.01, max_time: float = 5.0) -> None:
    """Sleep for *base_time* scaled by the performance-profile multiplier,
    clamped to [*min_time*, *max_time*]."""
    adjusted = base_time * timing.multiplier
    clamped = max(min_time, min(max_time, adjusted))
    time.sleep(clamped)


def wait_with_timeout(
    condition_fn: Callable[[], bool],
    timeout: float,
    poll_interval: float | None = None,
) -> bool:
    """Poll *condition_fn* until it returns ``True`` or *timeout* elapses."""
    if poll_interval is None:
        poll_interval = timing.get('position_update')
    start = time.time()
    while time.time() - start < timeout:
        if condition_fn():
            return True
        time.sleep(poll_interval)
    return False


def verify_with_retry(
    verify_fn: Callable[[], bool],
    max_attempts: int = 5,
    delay: float | None = None,
) -> bool:
    """Call *verify_fn* up to *max_attempts* times with a fixed delay between."""
    if delay is None:
        delay = timing.get('template_retry_delay')
    for attempt in range(max_attempts):
        if verify_fn():
            return True
        if attempt < max_attempts - 1:
            time.sleep(delay)
    return False
