# Movement System

## Overview

The movement system handles all character positioning: horizontal walking, flash jumping, teleporting, rope climbing, platform dropping, and fine-grained position adjustment. It uses velocity-based predictive stopping, dead-band quantization awareness, and adaptive timing scaled to hardware profiles.

## Architecture

### Core Components

| Component | File | Responsibility |
|-----------|------|---------------|
| `Adjust` | `src/routine/components.py` | Fine-grained position adjustment (X and Y) |
| `Move` | `src/routine/components.py` | Path-based traversal between distant points |
| Movement factories | `src/common/movement.py` | `teleport_step_factory()`, `flash_jump_step_factory()` |
| `MovementConfig` | `src/common/movement.py` | Per-class movement parameters |
| Layout graph | `src/routine/layout.py` | Platform positions, edges, shortest-path (A*) |

### Movement Types

```python
class MovementType(Enum):
    FLASH_JUMP = auto()    # Double-space flash jump
    TELEPORT = auto()      # Teleport skill (Bishop, Lumi, etc.)
    ROPE_ONLY = auto()     # Walk + rope only (no movement skill)
```

### MovementConfig

Each command book configures movement behavior via `MovementConfig`:

```python
@dataclass
class MovementConfig:
    skill_distance: float = 0.12      # Distance for movement skill usage
    walk_threshold: float = 0.7       # Below this fraction, walk instead
    brake_after_flash: bool = True    # Hold opposite direction after flash jump
    brake_duration: float = 0.12      # Brake hold time (seconds)
    post_skill_delay: float = 0.12    # Settle time after flash jump landing
```

Default configs: `FLASH_JUMP_CONFIG`, `TELEPORT_CONFIG` — applied per `MovementType`.

## How It Works

### Adjust (Position Fine-Tuning)

`Adjust` positions the character at a target `(x, y)` using a priority-based loop:

```
Priority 1: Y Recovery     — If Y has drifted far from target (fell off platform)
Priority 2: X Adjustment   — Horizontal micro-walk to target X (deferred when Y should go first)
Priority 3: Y Adjustment   — Rope up or jump down to target Y
```

#### Configurable Class Variables

Command books override these class variables to customize Adjust behavior without rewriting methods:

| Variable | Default | Purpose |
|----------|---------|---------|
| `VERTICAL_METHOD` | `'rope'` | Vertical movement strategy: `'rope'` or `'teleport'` |
| `ROPE_KEY` | `'alt'` | Key for rope/ladder (matches `Key.ROPE`) |
| `ROPE_CANCEL_KEY` | `None` | Key to cancel rope (None → uses `ROPE_KEY`) |
| `JUMP_KEY` | `'space'` | Key for jumping (matches `Key.JUMP`) |

**Default `_move_up()`**: Dispatches by `VERTICAL_METHOD` — `'rope'` calls `rope_with_monitoring()` with `ROPE_KEY`/`ROPE_CANCEL_KEY`, `'teleport'` calls `Teleport('up').main()`.

**Default `_move_down()`**: Down-jump with try/finally for key safety — `key_down('down')` + `press(JUMP_KEY)` + guaranteed `key_up('down')` in finally.

#### Command Book Configuration

Three patterns for command book Adjust classes:

```python
# Standard rope (11 classes: mech, da, hayato, len, pala, shadower, viper, wh, xbow, kanna, nl):
class Adjust(Adjust):
    pass  # Defaults match: ROPE_KEY='alt', JUMP_KEY='space'

# Non-default keys (nl, db):
class Adjust(Adjust):
    ROPE_KEY = Key.ROPE    # e.g., 'f'
    JUMP_KEY = Key.JUMP    # e.g., 'x'

# Teleport (bishop, kanna, icelight, lumi):
class Adjust(Adjust):
    VERTICAL_METHOD = 'teleport'
```

**X deferral for Y priority**: X adjustment is skipped (Y goes first) when:
- **Rope First**: Y needs significant adjustment AND X is within rope-able range (`≤ adjust_tolerance × 4`). Prevents wasting steps adjusting X on the wrong platform before roping to the target Y.
- **Rope Overshot**: After rope overshoots past target (sign flip in Y direction with error > `_PLATFORM_Y_TOLERANCE`), X walks are deferred until Y is recovered. Prevents edge falls on wrong platforms after overshoot.

**Y drift detection**: After Y is settled, if the character slides off the platform (Y error exceeds `_PLATFORM_Y_TOLERANCE`), Y adjustment is re-enabled (up to `_MAX_Y_DRIFT_RESETS` times) to prevent accepting a position where the character has drifted off the target platform.

**Key behaviors**:

| Feature | Description |
|---------|-------------|
| **Character stabilization** | `_wait_for_y_stable()` at entry ensures character has landed before first position read; adaptive settle time (30ms if already on target platform, 150ms otherwise) |
| **Hybrid walking** | 70% smooth continuous hold + 30% precise short-pulse walking |
| **Velocity prediction** | Measures walking speed, compensates for capture pipeline latency, predicts stop position, releases key early. Constants are class-level for per-class tuning. |
| **Latency persistence** | `_measured_latency` persists across `_micro_walk` calls within one Adjust execution, so later walks benefit from earlier calibration |
| **Persistent decel calibration** | Calibrated deceleration persists across Adjust calls via `_shared_calibrated_decel` class variable, so each new Adjust starts with a refined estimate |
| **Dead-band** | Skips correction walks when error < `_DEAD_BAND` (1.5× pixel quantum ≈ 0.0063), since sub-pixel errors cannot be corrected; also used as success threshold for log reporting |
| **Oscillation detection** | Requires 2+ consecutive direction reversals before aborting (allows 1 correction walk) |
| **Immediate key release** | Direction key released on velocity-predicted stop, not at loop end |
| **Clean exit key release** | Direction key released on all `_micro_walk` exit paths (stuck, timeout, normal) to prevent stale `_held_direction` state |
| **Post-walk momentum settle** | `_wait_for_x_stable()` in `finally` block waits for deceleration to complete |
| **Post-rope input settle** | 30ms delay before first X walk after rope disconnect, improving key registration reliability |
| **Reversal reset after rope** | Direction tracking resets after vertical movement to avoid false oscillation |
| **Key leak safety** | try/finally blocks in `_move_down()`, `_do_vertical_move()`, `_teleport_step()`, and flash jump brake ensure keys are released on exception |
| **Instance edge tracking** | `_edge_hit_count` is per-instance (not class-level), preventing shared state between Adjust calls |

**Velocity predictor parameters** (class-level, override per command book for different walk speeds):
| Parameter | Value | Purpose |
|-----------|-------|--------|
| `_DECEL_TIME` | 0.022s | Initial deceleration coast estimate (self-calibrates at runtime, higher for conservative overshoot prevention) |
| `_DECEL_CALIBRATION_ALPHA` | 0.3 | EMA alpha for self-calibrating deceleration time |
| `_MARGIN_VELOCITY_SCALE` | 0.012 | Stop margin per unit velocity (50% wider safety margin scales with velocity) |
| `_POSITION_LATENCY` | 0.015s | Initial capture→position pipeline lag estimate (adapts at runtime) |
| `_EMA_ALPHA` | 0.35 | Base EMA smoothing factor for velocity estimation |
| `_EMA_EXPECTED_DT` | 0.005s | Expected poll interval for time-adaptive alpha normalization |
| `_MIN_VELOCITY_SAMPLES` | 3 | Minimum fresh position updates before trusting velocity |
| `_LATENCY_EMA_ALPHA` | 0.2 | EMA alpha for runtime pipeline latency estimation |
| `_PIXEL_QUANTUM` | 0.0042 | One minimap pixel in normalized units |
| `_DEAD_BAND` | 0.0063 | Sub-pixel noise threshold (1.5× quantum) |

**EMA velocity estimation**: Replaces the previous fixed sliding-window linear velocity
(dx/dt over N samples) with a time-weighted exponential moving average. Key improvements:

- **Frame-drop resilience**: Stale frames (position unchanged) are skipped entirely — only
  fresh position updates contribute to velocity. Variable dt between updates automatically
  scales the EMA alpha, so delayed frames get smoothed more heavily rather than distorting
  the estimate.
- **Adaptive latency**: Actual capture pipeline lag is measured at runtime from the gap
  between position changes and EMA-smoothed. This replaces the fixed `_POSITION_LATENCY`
  constant with a value that tracks real system performance.
- **Velocity-proportional stop margin**: Stop margin scales with current velocity
  (`max(_PIXEL_QUANTUM, |velocity| × _MARGIN_VELOCITY_SCALE)`). At low velocities (fine-tuning),
  margin shrinks to reduce undershoot. At high velocities, margin grows to account for
  greater position uncertainty.
- **Self-calibrating deceleration**: `_DECEL_TIME` is the initial estimate; actual coast
  distance is measured after each predictive stop and used to EMA-update `_calibrated_decel`.
  This eliminates the need for manual per-class deceleration tuning in most cases.
  **Persistent calibration** across Adjust calls: The calibrated value persists in
  `_shared_calibrated_decel` class variable, so every first-walk of each Adjust instance
  starts with a refined estimate instead of resetting to the default, reducing overshoot.
- **Adaptive Y settle timing**: The character stabilization wait at Adjust entry is
  conditional — if Y is already within `_PLATFORM_Y_TOLERANCE` of target, settle time is
  reduced from 150ms to 30ms to prevent momentum drift away from an already-good position.
- **Adaptive post-release settle**: The pause after key release scales with measured pipeline
  latency (`max(10ms, latency × 1.2)`) instead of a fixed 15ms, avoiding stale reads on
  high-latency systems and saving time on fast ones.
- **Adaptive polling**: Poll interval shifts from 5ms (far) to 3ms (near target < 0.02)
  for finer control during the critical stopping phase.
- **Wall-clock stuck detection**: Uses wall-clock time (not poll counts) so behavior is
  consistent regardless of adaptive poll interval. 250ms grace for VM input pipeline,
  75ms re-check interval, 50ms patience wait to confirm stuck before re-tapping (2 max).

**Per-class tuning**: Override `_DECEL_TIME` in command book `Adjust` subclasses for classes
with different walk speeds. Faster classes coast further after key release and need a larger
initial value. The self-calibrating deceleration will converge from this initial estimate
toward the actual coast time during execution.

### Rope Climbing (`rope_with_monitoring`)

`rope_with_monitoring()` in `src/common/movement.py` handles all vertical rope movement:

1. **Press rope key** and start monitoring
2. **Direction-aware movement check** — only counts movement in the correct direction (up or down)
3. **Adaptive polling** — 15ms for short distances (< 0.10), 30ms for standard
4. **Stopped detection** — 2 consecutive stable polls with target verification (tightened for native hardware)
5. **Position-based cancel** — When character is within reach tolerance of target Y
6. **Minimum elapsed time** — Prevents premature cancel (`min_start_delay + max(0.06, distance × 1.5)`)8. **Timeout cancel** — On timeout, presses cancel key to dismount from rope before returning (prevents character stuck on rope)
**Short distance handling** (< 0.08 Y gap):
- Tight reach tolerance (20% of distance) for precise landing
- Faster polling (15ms) for tighter cancel timing
- Early cancel for very short distances (<0.08): `reach_tolerance=0.045`, `min_start_delay=50ms` to compensate for ~0.05 cancel-to-stop overshoot
- Reduced stopped-time floor (60ms vs 80ms) for quicker detection

**Post-rope stabilization**:
- `_wait_for_y_stable()` with `required_stable=3` and 40ms poll interval
- Post-settle verification: extra 80ms check catches rope-disconnect float false-stables
- Secondary stabilization wait triggers only when position is still settling

### Rope Failure Recovery

Three layers handle cases where Rope Connect fails at certain X positions:

1. **Displacement retry** (§28) — After rope fails, suppress X correction and retry from displaced position (up to 3 retries)
2. **Layout-guided search walk** (§29) — After 3 local retries fail, search layout for nodes at target Y, walk to nearest known-good X position (up to 2 search walks, 3 segments each covering ~0.1 distance)
3. **Exhaustion handling** (§31) — After 8 total rope failures, accept Y and stop cycling

**Vertical dismount** — When horizontal movement is blocked (character on rope/ladder), Adjust detects zero horizontal movement and attempts vertical dismount via `_do_vertical_move()` instead of aborting.

### Teleport-Away Detection

After `_do_vertical_move()`, if position error more than doubled and exceeds 0.15, Adjust aborts immediately instead of wasting steps walking from an incorrect position.

### Move (Path Traversal)

`Move` handles long-distance traversal between routine points:

1. **Shortest path** — A* search on layout graph with visited set and 200-iteration cap (prevents infinite loops in dense quadtrees). Horizontal search radius matches `step_distance` (set from step function's `walk_threshold`) so A* can find nodes reachable by a single flash jump.
2. **Step execution** — Calls `step()` per path node (flash jump, teleport, or walk)
3. **Continuous walk** — For distances below `WALK_THRESHOLD` (0.12), uses `_continuous_walk_to()` instead of repeated `step()` calls, eliminating stuttery press-release cycles. Includes edge detection (Y threshold 0.020) to abort if character falls off a platform mid-walk.
4. **Vertical step handling** — Down: single down-jump (1 press, prevents multi-platform drop). Up: delegates to `_move_up()` via Adjust (flash jump classes can't step up).

### Step Vertical Movement

The step function trusts the caller's distance check — no internal vertical tolerance gate. Move already validates `abs(d_y) > move_tolerance / √2` before calling `step('down')`. A redundant stricter check in step would create a dead zone where Move requests movement but step does nothing.

- **Down**: Single `press(jump_key, 1)` — one platform drop per step. Previous 3-press pattern could fall through 2–3 platforms.
- **Up**: Returns immediately for flash jump classes. `custom_vertical_up` (e.g., Shadow Leap) handles ascent when configured; most classes delegate vertical positioning to `Adjust._move_up()` via rope.

### Flash Jump Braking

After flash jumping near platform edges, opposite-direction braking prevents sliding off:
- Holds opposite direction key for `brake_duration` (0.12s) while mid-air
- Configurable via `MovementConfig.brake_after_flash`
- Rope cancel uses rope key (not jump key) to avoid triggering flash jump on landing

### Mobbing Key Animation Lock

Before rope climbing, mobbing keys are released with an `input_registration` delay (~50ms scaled) to clear the animation lock. Wrapped in try/finally to guarantee `restore_all_mobbing_keys()` is called even on exception. Only applies to classes with active mobbing keys (Len, WH, etc.).

## Configuration

### Adjust Settings (via GUI)

| Setting | Default | Description |
|---------|---------|-------------|
| `adjust_tolerance` | 0.005 | Position error threshold |
| `move_tolerance` | 0.07 | Move completion threshold |

### Movement Constants

| Constant | Value | Description |
|----------|-------|-------------|
| `_MIN_Y_MOVEMENT` | 0.015 | Minimum Y distance to attempt vertical move |
| `_MAX_STEPS` | 8 | Maximum Adjust iterations (default) |
| `_MAX_CONSECUTIVE_STUCK` | 2 | Stuck detection threshold |
| `_MAX_VERTICAL_DISMOUNTS` | 2 | Max vertical dismount attempts |
| `_MAX_ROPE_RETRIES` | 3 | Local rope retry attempts |
| `_MAX_ROPE_SEARCH_WALKS` | 2 | Layout search walk attempts |
| `_MAX_SEARCH_WALK_SEGMENTS` | 3 | Walk segments per search (~0.1 each) |
| `_MAX_TOTAL_ROPE_FAILURES` | 8 | Hard rope failure limit |
| `WALK_THRESHOLD` (Move) | 0.12 | Below this, continuous walk instead of step |

### Post-Vertical Stabilization

Fixed timing — no adaptive scaling or VM profiles:

| Parameter | Value | Purpose |
|-----------|-------|--------|
| `post_vertical_stable` | 3 | Consecutive stable polls required |
| `post_vertical_poll` | 40ms | Poll interval |
| `settle_time` | 120ms | Post-stabilization settle |
| Post-settle verify | 80ms | Extra check for rope-disconnect float |

## Key Files

| File | Purpose |
|------|---------|
| [src/routine/components.py](../src/routine/components.py) | `Adjust` (priority loop, micro-walk, stabilization), `Move` (path traversal, continuous walk) |
| [src/common/movement.py](../src/common/movement.py) | `MovementConfig`, `rope_with_monitoring()`, `flash_jump_step_factory()`, `teleport_step_factory()`, `do_flash_jump()` |
| [src/routine/layout.py](../src/routine/layout.py) | Platform graph, `shortest_path()` A* with visited set |
| [src/common/utils.py](../src/common/utils.py) | `distance()`, position utilities |
| [src/common/timing.py](../src/common/timing.py) | Performance profiles, `adaptive_sleep()` |
