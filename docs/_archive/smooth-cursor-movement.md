# Smooth Cursor Movement

Human-like cursor movement using Bézier curves and easing functions.

## Problem Statement

Instant cursor teleportation (using `move_to`) looks robotic and can trigger anti-bot detection. Human cursor movement follows natural curves with varying speeds - acceleration at the start, deceleration at the end, and slight imperfections throughout.

## Solution Overview

A modular smooth cursor movement system that:
- Uses **cubic Bézier curves** for naturally curved paths
- Applies **easing functions** for human-like speed profiles (slow start, fast middle, slow end)
- Adds **micro-jitter** to simulate hand tremor
- Supports **overshoot and correction** like real human targeting
- Provides **configurable presets** for different use cases

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    smooth_move_to(x, y)                      │
│                         Entry Point                          │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                    Path Generation                           │
│  ┌─────────────────┐  ┌─────────────────┐  ┌──────────────┐ │
│  │ Bézier Control  │  │ Easing Function │  │ Jitter/Noise │ │
│  │    Points       │→ │   Application   │→ │   Addition   │ │
│  └─────────────────┘  └─────────────────┘  └──────────────┘ │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                    Path Execution                            │
│         Timed steps using move_to() at 60 FPS                │
└─────────────────────────────────────────────────────────────┘
```

## Configuration

### SmoothCursorConfig

| Parameter | Default | Description |
|-----------|---------|-------------|
| `min_duration` | 0.15 | Minimum movement time in seconds |
| `max_duration` | 0.8 | Maximum movement time in seconds |
| `curve_intensity` | 0.25 | Path curvature (0.0=straight, 1.0=very curved) |
| `jitter_amount` | 0.02 | Micro-movement intensity (0.0-1.0) |
| `easing` | EASE_IN_OUT | Speed profile type |
| `steps_per_second` | 60 | Smoothness (cursor positions per second) |
| `enable_overshoot` | True | Whether to overshoot then correct |
| `overshoot_amount` | 0.03 | Overshoot distance as fraction |

### Preset Configurations

```python
from src.common.smooth_cursor import DEFAULT_CONFIG, FAST_CONFIG, PRECISE_CONFIG

# DEFAULT_CONFIG: Normal human-like movement (0.15-0.8s)
# FAST_CONFIG: Quick UI interactions (0.08-0.25s)  
# PRECISE_CONFIG: Careful, deliberate movement (0.4-1.0s)
```

## Easing Types

| Type | Behavior | Best For |
|------|----------|----------|
| `LINEAR` | Constant speed | Testing/debugging |
| `EASE_IN` | Slow start, fast end | Quick flicks |
| `EASE_OUT` | Fast start, slow end | Precise targeting |
| `EASE_IN_OUT` | Slow start and end | General use (default) |
| `EASE_OUT_ELASTIC` | Overshoot with spring | Animated feel |

## Usage

### Basic Usage

```python
from src.common.smooth_cursor import smooth_move_to, smooth_click

# Move cursor smoothly (auto-calculates duration based on distance)
smooth_move_to(500, 300)

# Move with explicit duration
smooth_move_to(500, 300, duration=0.5)

# Move and click
smooth_click(500, 300, button='left')
```

### With Configuration

```python
from src.common.smooth_cursor import (
    smooth_move_to, 
    SmoothCursorConfig,
    EasingType,
    FAST_CONFIG,
    PRECISE_CONFIG
)

# Use preset
smooth_move_to(500, 300, config=FAST_CONFIG)

# Custom configuration
my_config = SmoothCursorConfig(
    min_duration=0.2,
    max_duration=0.6,
    curve_intensity=0.3,
    jitter_amount=0.03,
    easing=EasingType.EASE_OUT,
    enable_overshoot=False
)
smooth_move_to(500, 300, config=my_config)
```

### Via Interception Module

```python
import interception

# These wrappers are available directly on the interception module
interception.smooth_move_to(500, 300)
interception.smooth_move_to(500, 300, speed='fast')
interception.smooth_click(500, 300, button='left')
```

### Via vkeys Module

```python
from src.common.vkeys import smooth_click

# For operational (menu) clicks with human-like movement
smooth_click((500, 300), button='left', speed='normal')
```

### Creating Custom Configs

```python
from src.common.smooth_cursor import create_custom_config

# Use helper function
fast_precise = create_custom_config(speed='fast', precision='high')
smooth_move_to(500, 300, config=fast_precise)
```

## Implementation Details

### Bézier Curve Generation

The path uses a **cubic Bézier curve** with four control points:
1. **Start point**: Current cursor position
2. **Control point 1**: Offset perpendicular to direct path (randomized)
3. **Control point 2**: Further along, offset in slightly different direction
4. **End point**: Target position

```
Start ──────────────────────────────── End
      \                              /
       \    Control 1              /
        ──────────●───────────────
                   \
                    ●  Control 2
```

The `curve_intensity` parameter controls how far the control points deviate from the straight line.

### Speed Profiling (Easing)

The `t` parameter (0.0 to 1.0) is transformed by the easing function:

```
EASE_IN_OUT: Slow → Fast → Slow

Speed
  ▲
  │        ╭────────╮
  │       ╱          ╲
  │      ╱            ╲
  │     ╱              ╲
  │────╱                ╲────
  └────────────────────────────▶ Time
     Start            End
```

### Overshoot and Correction

When `enable_overshoot=True`:
1. Calculate overshoot position (target + small offset in movement direction)
2. Move to overshoot position (85% of duration)
3. Correct back to actual target (15% of duration, minimal curve)

This mimics human targeting where we often slightly overshoot then adjust.

### Jitter/Noise

Small random offsets (Gaussian distribution) are added to each path point:
- More noticeable mid-path
- Reduced at start and end points
- Scaled by `jitter_amount` parameter

## Performance

| Metric | Value |
|--------|-------|
| CPU overhead | Minimal (~1-2% during movement) |
| Step interval | 16.67ms at 60 FPS |
| Path calculation | <1ms |
| Memory | ~1KB per path |

## Files

| File | Purpose |
|------|---------|
| [src/common/smooth_cursor.py](../src/common/smooth_cursor.py) | Core implementation |
| [pyinterception/src/interception/inputs.py](../pyinterception/src/interception/inputs.py) | Interception wrappers |
| [src/common/vkeys.py](../src/common/vkeys.py) | vkeys integration |

## API Reference

### smooth_move_to

```python
def smooth_move_to(
    x: int,
    y: int,
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None,
    move_func: Optional[Callable[[int, int], None]] = None
) -> None
```

Main entry point. Moves cursor from current position to (x, y) with human-like movement.

### smooth_move_relative

```python
def smooth_move_relative(
    dx: int,
    dy: int,
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None
) -> None
```

Move cursor by relative offset.

### smooth_click

```python
def smooth_click(
    x: int,
    y: int,
    button: str = 'left',
    config: Optional[SmoothCursorConfig] = None,
    duration: Optional[float] = None,
    pre_click_delay: float = 0.02,
    post_click_delay: float = 0.01
) -> None
```

Move smoothly to position then click.

### create_custom_config

```python
def create_custom_config(
    speed: str = 'normal',     # 'fast', 'normal', 'slow'
    precision: str = 'normal'  # 'low', 'normal', 'high'
) -> SmoothCursorConfig
```

Create configuration from presets.

### calculate_duration_for_distance

```python
def calculate_duration_for_distance(
    distance: float,
    min_duration: float = 0.15,
    max_duration: float = 0.8
) -> float
```

Get recommended duration for a pixel distance.

## Related

- [Movement Improvements](movement-improvements.md) - Character movement in-game
- [Menu/Window Interface](menu-window-interface.md) - UI interaction system
- [GUI Theme Updates](gui-theme-updates.md) - Interception device detection
