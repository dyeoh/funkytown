"""
Adaptive timing system for handling input lag across different hardware configurations.
Provides dynamic delays that adapt to system performance, ensuring reliable UI interactions
on both low-end VMs and high-end machines.
"""

import time
import os
from enum import Enum
from threading import Lock
from collections import deque
from typing import Dict, Tuple, Callable, Optional, Any
from dotenv import load_dotenv

load_dotenv()


class PerformanceProfile(Enum):
    """Performance profiles for different system configurations."""
    AUTO = "auto"           # Automatically detect and adapt
    HIGH_END = "high_end"   # Fast system, minimal delays
    MEDIUM = "medium"       # Average system, balanced delays
    LOW_END = "low_end"     # Slow system/VM, longer delays
    VM = "vm"               # Virtual machine, maximum tolerance


class AdaptiveTiming:
    """
    Adaptive timing manager that automatically adjusts delays based on measured system latency.
    Tracks frame capture times, input response times, and adjusts delays accordingly.
    """
    
    # Base timing values (in seconds) for HIGH_END profile
    BASE_TIMINGS = {
        'key_down': 0.04,
        'key_up': 0.04,
        'click_pre_delay': 0.08,      # Delay before click after move
        'click_post_delay': 0.05,     # Delay after click
        'menu_open_wait': 0.5,        # Wait for menu to open
        'menu_close_wait': 0.3,       # Wait for menu to close
        'button_click_wait': 0.3,     # Wait after clicking a button
        'teleport_wait': 5.0,         # Wait for teleport/map load
        'frame_stabilize': 0.1,       # Wait for frame to stabilize
        'position_update': 0.03,      # Position update poll interval
        'input_registration': 0.05,   # Time for input to register
        'ui_transition': 0.4,         # UI state transition time
        'walk_poll': 0.025,           # Walking position poll interval
        'template_retry_delay': 0.3,  # Delay between template match retries
        'idle_poll': 0.1,             # Poll interval when idle (CPU saving)
    }
    
    # Multipliers for each performance profile
    PROFILE_MULTIPLIERS = {
        PerformanceProfile.HIGH_END: 1.0,
        PerformanceProfile.MEDIUM: 1.5,
        PerformanceProfile.LOW_END: 2.5,
        PerformanceProfile.VM: 3.5,
    }
    
    _instance = None
    _lock = Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._initialized = True
        self._custom_multiplier = None  # Set by _get_initial_profile if env var exists
        self._profile = self._get_initial_profile()
        # Use custom multiplier if set, otherwise use profile default
        if self._custom_multiplier is not None:
            self._multiplier = self._custom_multiplier
        else:
            self._multiplier = self.PROFILE_MULTIPLIERS.get(self._profile, 1.5)
        
        # CPU throttling mode (reduces resource usage)
        self._low_power_mode = os.getenv('LOW_POWER_MODE', 'false').lower() == 'true'
        
        # Latency tracking for auto-adaptation
        self._latency_samples = deque(maxlen=50)
        self._frame_times = deque(maxlen=30)
        self._last_frame_time = time.time()
        
        # Performance metrics
        self._total_operations = 0
        self._slow_operations = 0
        
        print(f"[Timing] Initialized with profile: {self._profile.value}, multiplier: {self._multiplier}")
    
    def _get_initial_profile(self) -> PerformanceProfile:
        """Determine initial performance profile from environment or auto-detect."""
        env_profile = os.getenv('PERFORMANCE_PROFILE', 'auto').lower()
        
        # Check for custom multiplier override
        custom_mult = os.getenv('TIMING_MULTIPLIER')
        if custom_mult:
            try:
                self._custom_multiplier = float(custom_mult)
                print(f"[Timing] Custom multiplier override: {self._custom_multiplier}")
            except ValueError:
                self._custom_multiplier = None
        else:
            self._custom_multiplier = None
        
        if env_profile == 'auto':
            return self._auto_detect_profile()
        
        profile_map = {
            'high_end': PerformanceProfile.HIGH_END,
            'high': PerformanceProfile.HIGH_END,
            'medium': PerformanceProfile.MEDIUM,
            'low_end': PerformanceProfile.LOW_END,
            'low': PerformanceProfile.LOW_END,
            'vm': PerformanceProfile.VM,
        }
        return profile_map.get(env_profile, PerformanceProfile.MEDIUM)
    
    def _auto_detect_profile(self) -> PerformanceProfile:
        """Auto-detect system performance profile based on timing measurements."""
        # Quick benchmark: measure time for basic operations
        start = time.perf_counter()
        for _ in range(10000):
            _ = time.time()
        elapsed = time.perf_counter() - start
        
        # Check for VM indicators
        is_vm = self._detect_vm()
        
        if is_vm:
            return PerformanceProfile.VM
        elif elapsed < 0.005:
            return PerformanceProfile.HIGH_END
        elif elapsed < 0.015:
            return PerformanceProfile.MEDIUM
        else:
            return PerformanceProfile.LOW_END
    
    def _detect_vm(self) -> bool:
        """Detect if running in a virtual machine."""
        vm_indicators = [
            os.path.exists('/dev/vmware') or os.path.exists('/proc/vz'),
            'VIRTUAL' in os.environ.get('COMPUTERNAME', '').upper(),
            'VM' in os.environ.get('COMPUTERNAME', '').upper(),
        ]
        
        # Check for common VM processes on Windows
        try:
            import subprocess
            result = subprocess.run(
                ['powershell', '-Command', 
                 "Get-WmiObject Win32_ComputerSystem | Select-Object -ExpandProperty Manufacturer"],
                capture_output=True, text=True, timeout=2
            )
            manufacturer = result.stdout.lower()
            if any(vm in manufacturer for vm in ['vmware', 'virtualbox', 'hyper-v', 'qemu', 'xen']):
                return True
        except:
            pass
        
        return any(vm_indicators)
    
    def get(self, timing_key: str, extra_multiplier: float = 1.0) -> float:
        """
        Get adaptive timing value for the given key.
        
        :param timing_key: Key from BASE_TIMINGS
        :param extra_multiplier: Additional multiplier for specific situations
        :return: Adapted timing value in seconds
        """
        base = self.BASE_TIMINGS.get(timing_key, 0.1)
        result = base * self._multiplier * extra_multiplier
        
        # In low power mode, increase delays by 50% to reduce CPU usage
        if self._low_power_mode:
            result *= 1.5
        
        return result
    
    @property
    def low_power_mode(self) -> bool:
        return self._low_power_mode
    
    def set_low_power_mode(self, enabled: bool):
        """Enable or disable low power mode for reduced CPU usage."""
        self._low_power_mode = enabled
        print(f"[Timing] Low power mode: {'enabled' if enabled else 'disabled'}")
    
    def get_key_timing(self, is_direction: bool = False) -> tuple:
        """
        Get optimal key down/up timings.
        
        :param is_direction: Whether this is a direction key (may need longer hold)
        :return: Tuple of (down_time, up_time)
        """
        base_down = self.get('key_down')
        base_up = self.get('key_up')
        
        if is_direction:
            return (base_down * 1.2, base_up * 1.2)
        return (base_down, base_up)
    
    def get_click_timing(self, is_menu: bool = False) -> tuple:
        """
        Get optimal click pre/post delays.
        
        :param is_menu: Whether this is a menu click (needs longer waits)
        :return: Tuple of (pre_delay, post_delay)
        """
        pre = self.get('click_pre_delay')
        post = self.get('click_post_delay')
        
        if is_menu:
            pre = self.get('ui_transition')
            post = self.get('button_click_wait')
        
        return (pre, post)
    
    def record_frame_time(self):
        """Record a frame capture for performance tracking."""
        now = time.time()
        if self._last_frame_time > 0:
            delta = now - self._last_frame_time
            self._frame_times.append(delta)
        self._last_frame_time = now
    
    def record_latency(self, latency: float):
        """
        Record a measured latency for adaptive tuning.
        
        :param latency: Measured latency in seconds
        """
        self._latency_samples.append(latency)
        self._total_operations += 1
        
        # Consider it "slow" if latency exceeds expected by 50%
        expected = self.get('frame_stabilize')
        if latency > expected * 1.5:
            self._slow_operations += 1
        
        # Auto-adjust multiplier based on latency trends
        self._auto_adjust()
    
    def _auto_adjust(self):
        """Auto-adjust timing multiplier based on measured performance."""
        if len(self._latency_samples) < 20:
            return
        
        # Calculate average latency
        avg_latency = sum(self._latency_samples) / len(self._latency_samples)
        slow_ratio = self._slow_operations / max(1, self._total_operations)
        
        # Adjust multiplier
        old_multiplier = self._multiplier
        
        if slow_ratio > 0.3:  # More than 30% slow operations
            self._multiplier = min(4.0, self._multiplier * 1.1)
        elif slow_ratio < 0.05 and avg_latency < 0.05:  # Very few slow ops
            self._multiplier = max(0.8, self._multiplier * 0.95)
        
        if abs(old_multiplier - self._multiplier) > 0.1:
            print(f"[Timing] Auto-adjusted multiplier: {old_multiplier:.2f} -> {self._multiplier:.2f}")
    
    def set_profile(self, profile: PerformanceProfile):
        """Manually set performance profile."""
        self._profile = profile
        self._multiplier = self.PROFILE_MULTIPLIERS.get(profile, 1.5)
        print(f"[Timing] Profile set to: {profile.value}, multiplier: {self._multiplier}")
    
    @property
    def profile(self) -> PerformanceProfile:
        return self._profile
    
    @property
    def multiplier(self) -> float:
        return self._multiplier
    
    def get_stats(self) -> Dict[str, Any]:
        """Get performance statistics."""
        return {
            'profile': self._profile.value,
            'multiplier': self._multiplier,
            'total_operations': self._total_operations,
            'slow_operations': self._slow_operations,
            'slow_ratio': self._slow_operations / max(1, self._total_operations),
            'avg_latency': sum(self._latency_samples) / max(1, len(self._latency_samples)),
            'avg_frame_time': sum(self._frame_times) / max(1, len(self._frame_times)),
        }


# Global timing instance
timing = AdaptiveTiming()


def adaptive_sleep(base_time: float, min_time: float = 0.01, max_time: float = 5.0) -> None:
    """
    Sleep for an adaptive duration based on system performance.
    
    :param base_time: Base time to sleep (will be multiplied by performance factor)
    :param min_time: Minimum sleep time
    :param max_time: Maximum sleep time
    """
    adjusted = base_time * timing.multiplier
    clamped = max(min_time, min(max_time, adjusted))
    time.sleep(clamped)


def wait_with_timeout(condition_fn: Callable[[], bool], timeout: float, poll_interval: Optional[float] = None) -> bool:
    """
    Wait for a condition with adaptive polling and timeout.
    
    :param condition_fn: Function that returns True when condition is met
    :param timeout: Maximum time to wait
    :param poll_interval: Polling interval (uses adaptive default if None)
    :return: True if condition was met, False if timed out
    """
    if poll_interval is None:
        poll_interval = timing.get('position_update')
    
    start = time.time()
    while time.time() - start < timeout:
        if condition_fn():
            return True
        time.sleep(poll_interval)
    return False


def verify_with_retry(verify_fn: Callable[[], bool], max_attempts: int = 5, delay: Optional[float] = None) -> bool:
    """
    Verify a condition with retries and adaptive delays.
    
    :param verify_fn: Function that returns True if verification passes
    :param max_attempts: Maximum number of attempts
    :param delay: Delay between attempts (uses adaptive default if None)
    :return: True if verification passed, False otherwise
    """
    if delay is None:
        delay = timing.get('template_retry_delay')
    
    for attempt in range(max_attempts):
        if verify_fn():
            return True
        if attempt < max_attempts - 1:
            time.sleep(delay)
    return False
