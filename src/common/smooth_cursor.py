"""
Smooth, Human-like Cursor Movement

This module provides natural-looking cursor movement that mimics human behavior.
Uses Bézier curves with randomized control points and variable speed profiling.

Features:
- Bézier curve paths for smooth, non-linear movement
- Random jitter/wobble for human imperfection
- Variable speed (ease-in/ease-out) mimicking human motor control
- Configurable duration with randomization
- Optional overshoot and correction

Usage:
    from src.common.smooth_cursor import smooth_move_to, SmoothCursorConfig
    
    # Simple usage (default settings, ~0.3-0.8 second duration)
    smooth_move_to(500, 300)
    
    # Custom config
    config = SmoothCursorConfig(
        min_duration=0.2,
        max_duration=0.5,
        curve_intensity=0.3
    )
    smooth_move_to(500, 300, config=config)

See docs/smooth-cursor-movement.md for detailed documentation.
"""

import math
import random
import time
from dataclasses import dataclass
from typing import Optional, Tuple, List, Callable
from enum import Enum


class EasingType(Enum):
    """Types of easing functions for speed profiling."""
    LINEAR = "linear"
    EASE_IN = "ease_in"
    EASE_OUT = "ease_out"
    EASE_IN_OUT = "ease_in_out"  # Most human-like
    EASE_OUT_ELASTIC = "ease_out_elastic"  # Overshoot then settle


@dataclass
class SmoothCursorConfig:
    """
    Configuration for smooth cursor movement behavior.
    
    Attributes:
        min_duration: Minimum movement time in seconds (default: 0.15)
        max_duration: Maximum movement time in seconds (default: 0.8)
        curve_intensity: How curved the path is (0.0 = straight, 1.0 = very curved)
        jitter_amount: Random micro-movements during path (0.0-1.0)
        easing: Speed profile type (default: EASE_IN_OUT)
        steps_per_second: Number of cursor positions per second (smoothness)
        enable_overshoot: Whether to overshoot target slightly then correct
        overshoot_amount: How far to overshoot (as fraction of distance)
    """
    min_duration: float = 0.15
    max_duration: float = 0.8
    curve_intensity: float = 0.25
    jitter_amount: float = 0.02
    easing: EasingType = EasingType.EASE_IN_OUT
    steps_per_second: int = 60
    enable_overshoot: bool = True
    overshoot_amount: float = 0.03


# Default configuration instance
DEFAULT_CONFIG = SmoothCursorConfig()

# Fast click configuration (for UI interactions that need to be quick)
FAST_CONFIG = SmoothCursorConfig(
    min_duration=0.08,
    max_duration=0.25,
    curve_intensity=0.15,
    jitter_amount=0.01,
    enable_overshoot=False
)

# Slow, deliberate configuration (for precise targeting)
PRECISE_CONFIG = SmoothCursorConfig(
    min_duration=0.4,
    max_duration=1.0,
    curve_intensity=0.1,
    jitter_amount=0.005,
    easing=EasingType.EASE_OUT,
    enable_overshoot=True,
    overshoot_amount=0.02
)


# ============================================================================
# Easing Functions
# ============================================================================

def ease_linear(t: float) -> float:
    """Linear interpolation (no easing)."""
    return t


def ease_in_quad(t: float) -> float:
    """Accelerate from zero velocity (slow start)."""
    return t * t


def ease_out_quad(t: float) -> float:
    """Decelerate to zero velocity (slow end)."""
    return 1 - (1 - t) * (1 - t)


def ease_in_out_quad(t: float) -> float:
    """Accelerate then decelerate (smooth start and end)."""
    if t < 0.5:
        return 2 * t * t
    else:
        return 1 - pow(-2 * t + 2, 2) / 2


def ease_out_elastic(t: float) -> float:
    """Overshoot then settle (spring-like)."""
    if t == 0:
        return 0
    if t == 1:
        return 1
    
    c4 = (2 * math.pi) / 3
    return pow(2, -10 * t) * math.sin((t * 10 - 0.75) * c4) + 1


def get_easing_function(easing_type: EasingType) -> Callable[[float], float]:
    """Get the easing function for a given type."""
    easing_map = {
        EasingType.LINEAR: ease_linear,
        EasingType.EASE_IN: ease_in_quad,
        EasingType.EASE_OUT: ease_out_quad,
        EasingType.EASE_IN_OUT: ease_in_out_quad,
        EasingType.EASE_OUT_ELASTIC: ease_out_elastic,
    }
    return easing_map.get(easing_type, ease_in_out_quad)


# ============================================================================
# Bézier Curve Generation
# ============================================================================

def generate_control_points(
    start: Tuple[int, int],
    end: Tuple[int, int],
    intensity: float
) -> List[Tuple[float, float]]:
    """
    Generate Bézier control points for a curved path.
    
    Creates a cubic Bézier curve with two control points offset perpendicular
    to the direct path, with randomization for natural variation.
    
    Args:
        start: Starting (x, y) position
        end: Ending (x, y) position
        intensity: How curved the path should be (0.0 to 1.0)
    
    Returns:
        List of 4 points: [start, control1, control2, end]
    """
    sx, sy = start
    ex, ey = end
    
    # Calculate direct distance and angle
    dx = ex - sx
    dy = ey - sy
    distance = math.sqrt(dx * dx + dy * dy)
    
    if distance < 5:
        # For very short distances, use straight line
        return [(sx, sy), (sx, sy), (ex, ey), (ex, ey)]
    
    # Angle perpendicular to direct path (for control point offset)
    angle = math.atan2(dy, dx)
    perp_angle = angle + math.pi / 2
    
    # Randomize which side of the path the curve bows toward
    if random.random() < 0.5:
        perp_angle += math.pi
    
    # Calculate control point positions
    # Control points are placed at 1/3 and 2/3 along the path, offset perpendicularly
    offset_magnitude = distance * intensity * random.uniform(0.3, 1.0)
    
    # First control point (closer to start)
    t1 = random.uniform(0.2, 0.4)
    cp1_base_x = sx + dx * t1
    cp1_base_y = sy + dy * t1
    cp1_offset = offset_magnitude * random.uniform(0.3, 0.8)
    cp1_x = cp1_base_x + math.cos(perp_angle) * cp1_offset
    cp1_y = cp1_base_y + math.sin(perp_angle) * cp1_offset
    
    # Second control point (closer to end)
    # Slight variation in perpendicular direction for more natural curve
    perp_angle2 = perp_angle + random.uniform(-0.3, 0.3)
    t2 = random.uniform(0.6, 0.8)
    cp2_base_x = sx + dx * t2
    cp2_base_y = sy + dy * t2
    cp2_offset = offset_magnitude * random.uniform(0.3, 0.8)
    cp2_x = cp2_base_x + math.cos(perp_angle2) * cp2_offset
    cp2_y = cp2_base_y + math.sin(perp_angle2) * cp2_offset
    
    return [
        (float(sx), float(sy)),
        (cp1_x, cp1_y),
        (cp2_x, cp2_y),
        (float(ex), float(ey))
    ]


def bezier_point(
    t: float,
    control_points: List[Tuple[float, float]]
) -> Tuple[float, float]:
    """
    Calculate a point on a cubic Bézier curve.
    
    Uses De Casteljau's algorithm for numerical stability.
    
    Args:
        t: Parameter from 0.0 (start) to 1.0 (end)
        control_points: Four control points [P0, P1, P2, P3]
    
    Returns:
        (x, y) position on the curve at parameter t
    """
    p0, p1, p2, p3 = control_points
    
    # Cubic Bézier formula:
    # B(t) = (1-t)³P0 + 3(1-t)²tP1 + 3(1-t)t²P2 + t³P3
    u = 1 - t
    uu = u * u
    uuu = uu * u
    tt = t * t
    ttt = tt * t
    
    x = uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0]
    y = uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1]
    
    return (x, y)


# ============================================================================
# Path Generation
# ============================================================================

def generate_path(
    start: Tuple[int, int],
    end: Tuple[int, int],
    config: SmoothCursorConfig,
    duration: float
) -> List[Tuple[int, int, float]]:
    """
    Generate a complete movement path with timing.
    
    Args:
        start: Starting (x, y) position
        end: Target (x, y) position
        config: Movement configuration
        duration: Total movement time in seconds
    
    Returns:
        List of (x, y, timestamp) tuples representing the path
    """
    # Calculate actual target (with or without overshoot)
    if config.enable_overshoot and config.overshoot_amount > 0:
        # Calculate overshoot position
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        overshoot_dist = math.sqrt(dx * dx + dy * dy) * config.overshoot_amount
        
        if overshoot_dist > 2:  # Only overshoot if meaningful
            angle = math.atan2(dy, dx)
            overshoot_x = end[0] + int(math.cos(angle) * overshoot_dist)
            overshoot_y = end[1] + int(math.sin(angle) * overshoot_dist)
            
            # Generate two-part path: to overshoot, then correction
            overshoot_duration = duration * 0.85
            correction_duration = duration * 0.15
            
            path1 = _generate_single_segment(
                start, (overshoot_x, overshoot_y), config, overshoot_duration, 0
            )
            path2 = _generate_single_segment(
                (overshoot_x, overshoot_y), end, 
                SmoothCursorConfig(
                    curve_intensity=0.05,
                    jitter_amount=0.005,
                    easing=EasingType.EASE_OUT
                ),
                correction_duration, 
                overshoot_duration
            )
            
            return path1 + path2
    
    return _generate_single_segment(start, end, config, duration, 0)


def _generate_single_segment(
    start: Tuple[int, int],
    end: Tuple[int, int],
    config: SmoothCursorConfig,
    duration: float,
    time_offset: float
) -> List[Tuple[int, int, float]]:
    """Generate a single path segment without overshoot."""
    path = []
    
    # Generate control points for Bézier curve
    control_points = generate_control_points(start, end, config.curve_intensity)
    
    # Get easing function
    ease_func = get_easing_function(config.easing)
    
    # Calculate number of steps
    num_steps = max(2, int(duration * config.steps_per_second))
    step_time = duration / num_steps
    
    for i in range(num_steps + 1):
        # Linear progress through the path
        linear_t = i / num_steps
        
        # Apply easing to get curved progress
        eased_t = ease_func(linear_t)
        
        # Get position on Bézier curve
        x, y = bezier_point(eased_t, control_points)
        
        # Apply jitter (micro-movements)
        if config.jitter_amount > 0 and 0 < linear_t < 1:
            jitter_range = config.jitter_amount * 20  # Scale to pixels
            x += random.gauss(0, jitter_range)
            y += random.gauss(0, jitter_range)
        
        # Calculate timestamp
        timestamp = time_offset + linear_t * duration
        
        path.append((int(round(x)), int(round(y)), timestamp))
    
    return path


# ============================================================================
# Main Movement Functions
# ============================================================================

def smooth_move_to(
    x: int,
    y: int,
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None,
    move_func: Optional[Callable[[int, int], None]] = None
) -> None:
    """
    Move cursor smoothly to target position with human-like movement.
    
    This is the main entry point for smooth cursor movement. It generates
    a natural-looking path from the current cursor position to the target
    and executes it over the specified duration.
    
    Args:
        x: Target X coordinate (screen position)
        y: Target Y coordinate (screen position)
        config: Movement configuration (uses DEFAULT_CONFIG if None)
        duration: Movement duration in seconds (random within config range if None)
        move_func: Function to call for each move (defaults to interception.move_to)
    
    Example:
        # Default smooth movement
        smooth_move_to(500, 300)
        
        # Fast movement for UI clicks
        smooth_move_to(500, 300, config=FAST_CONFIG)
        
        # Custom duration
        smooth_move_to(500, 300, duration=0.5)
    """
    # Use default config if not provided
    if config is None:
        config = DEFAULT_CONFIG
    
    # Get move function (lazy import to avoid circular imports)
    if move_func is None:
        move_func = _get_default_move_func()
    
    # Get current cursor position
    current_pos = _get_cursor_position()
    
    # Skip if already at target (within 2 pixels)
    if abs(current_pos[0] - x) <= 2 and abs(current_pos[1] - y) <= 2:
        return
    
    # Calculate duration if not specified
    if duration is None:
        # Base duration on distance for more natural feel
        distance = math.sqrt((x - current_pos[0])**2 + (y - current_pos[1])**2)
        
        # Scale duration: longer distances take slightly more time
        # But with diminishing returns (log scale)
        if distance > 0:
            distance_factor = min(1.0, 0.3 + 0.7 * (math.log10(distance + 1) / math.log10(2000)))
        else:
            distance_factor = 0.3
        
        duration_range = config.max_duration - config.min_duration
        duration = config.min_duration + duration_range * distance_factor * random.uniform(0.7, 1.0)
    
    # Clamp duration to valid range
    duration = max(config.min_duration, min(config.max_duration, duration))
    
    # Generate the movement path
    path = generate_path(current_pos, (x, y), config, duration)
    
    # Execute the movement
    _execute_path(path, move_func)


def smooth_move_relative(
    dx: int,
    dy: int,
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None
) -> None:
    """
    Move cursor smoothly by a relative offset.
    
    Args:
        dx: Horizontal offset (positive = right)
        dy: Vertical offset (positive = down)
        config: Movement configuration
        duration: Movement duration in seconds
    """
    current_pos = _get_cursor_position()
    smooth_move_to(
        current_pos[0] + dx,
        current_pos[1] + dy,
        config=config,
        duration=duration
    )


def smooth_click(
    x: int,
    y: int,
    button: str = 'left',
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None,
    pre_click_delay: float = 0.02,
    post_click_delay: float = 0.01
) -> None:
    """
    Move smoothly to position then click.
    
    Combines smooth movement with a click for natural UI interaction.
    
    Args:
        x: Target X coordinate
        y: Target Y coordinate
        button: 'left' or 'right'
        config: Movement configuration (uses FAST_CONFIG by default for clicks)
        duration: Movement duration in seconds
        pre_click_delay: Delay after movement before clicking
        post_click_delay: Delay after clicking
    """
    # Use faster config for clicks by default
    if config is None:
        config = FAST_CONFIG
    
    # Move to position
    smooth_move_to(x, y, config=config, duration=duration)
    
    # Small delay before click (human reaction time)
    if pre_click_delay > 0:
        time.sleep(pre_click_delay + random.uniform(0, 0.02))
    
    # Perform click
    _perform_click(button)
    
    # Small delay after click
    if post_click_delay > 0:
        time.sleep(post_click_delay + random.uniform(0, 0.01))


# ============================================================================
# Internal Helper Functions
# ============================================================================

def _get_default_move_func() -> Callable[[int, int], None]:
    """Get the default move function (interception.move_to)."""
    try:
        from pyinterception.src.interception import inputs as interception
        return lambda x, y: interception.move_to(x, y)
    except ImportError:
        # Fallback: try direct import
        try:
            import interception
            return lambda x, y: interception.move_to(x, y)
        except ImportError:
            raise ImportError(
                "Could not import interception module. "
                "Ensure pyinterception is installed and accessible."
            )


def _get_cursor_position() -> Tuple[int, int]:
    """Get current cursor position."""
    try:
        from pyinterception.src.interception import inputs as interception
        return interception.mouse_position()
    except ImportError:
        try:
            import interception
            return interception.mouse_position()
        except ImportError:
            # Fallback to win32api
            import win32api
            return win32api.GetCursorPos()


def _perform_click(button: str = 'left') -> None:
    """Perform a mouse click at current position."""
    try:
        from pyinterception.src.interception import inputs as interception
        if button == 'left':
            interception.left_click(1)
        else:
            interception.right_click(1)
    except ImportError:
        try:
            import interception
            if button == 'left':
                interception.left_click(1)
            else:
                interception.right_click(1)
        except ImportError:
            raise ImportError("Could not import interception module for clicking.")


def _execute_path(
    path: List[Tuple[int, int, float]],
    move_func: Callable[[int, int], None]
) -> None:
    """
    Execute a movement path with precise timing.
    
    Uses sleep-based timing to maintain smooth movement regardless
    of system load.
    
    Args:
        path: List of (x, y, timestamp) tuples
        move_func: Function to call for each move
    """
    if not path:
        return
    
    start_time = time.perf_counter()
    
    for x, y, timestamp in path:
        # Calculate how long to wait before this position
        target_time = start_time + timestamp
        current_time = time.perf_counter()
        
        if current_time < target_time:
            time.sleep(target_time - current_time)
        
        # Move to position
        move_func(x, y)


# ============================================================================
# Utility Functions
# ============================================================================

def calculate_duration_for_distance(
    distance: float,
    min_duration: float = 0.15,
    max_duration: float = 0.8
) -> float:
    """
    Calculate appropriate duration for a given distance.
    
    Uses logarithmic scaling so very long distances don't take forever.
    
    Args:
        distance: Distance in pixels
        min_duration: Minimum duration
        max_duration: Maximum duration
    
    Returns:
        Recommended duration in seconds
    """
    if distance <= 0:
        return min_duration
    
    # Logarithmic scaling with some randomization
    factor = min(1.0, 0.3 + 0.7 * (math.log10(distance + 1) / math.log10(2000)))
    duration = min_duration + (max_duration - min_duration) * factor
    
    # Add small random variation
    duration *= random.uniform(0.9, 1.1)
    
    return max(min_duration, min(max_duration, duration))


def create_custom_config(
    speed: str = 'normal',
    precision: str = 'normal'
) -> SmoothCursorConfig:
    """
    Create a custom configuration based on speed and precision presets.
    
    Args:
        speed: 'fast', 'normal', or 'slow'
        precision: 'low', 'normal', or 'high'
    
    Returns:
        Configured SmoothCursorConfig instance
    """
    # Base configuration
    config = SmoothCursorConfig()
    
    # Adjust for speed
    if speed == 'fast':
        config.min_duration = 0.08
        config.max_duration = 0.25
    elif speed == 'slow':
        config.min_duration = 0.4
        config.max_duration = 1.0
    
    # Adjust for precision
    if precision == 'high':
        config.curve_intensity = 0.1
        config.jitter_amount = 0.005
        config.enable_overshoot = True
        config.overshoot_amount = 0.02
    elif precision == 'low':
        config.curve_intensity = 0.35
        config.jitter_amount = 0.04
        config.enable_overshoot = False
    
    return config
