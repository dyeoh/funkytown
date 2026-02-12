# X-Axis Oscillation: Root Cause Analysis & Fix Approaches

**Date:** February 7, 2026  
**Status:** Research Complete  
**Related:** `docs/movement-improvements.md` §13, §16

---

## Table of Contents

1. [Root Cause Analysis](#1-root-cause-analysis)
2. [Code Line References](#2-code-line-references)
3. [Fix Approaches Comparison](#3-fix-approaches-comparison)
4. [Recommended Approach](#4-recommended-approach)
5. [Control Theory Context](#5-control-theory-context)
6. [Opposite-Direction Braking Analysis](#6-opposite-direction-braking-analysis)

---

## 1. Root Cause Analysis

### The Fundamental Problem: Quantized Position Feedback

The minimap position is detected via template matching on a cropped minimap image (`src/modules/capture.py` L273):

```python
config.player_pos = utils.convert_to_relative(player[0], minimap)
```

Which normalizes pixel coordinates (`src/common/utils.py` L192):

```python
x = point[0] / frame.shape[1]     # e.g., pixel 169 / 238 = 0.7101
```

For a typical minimap width of ~238 pixels, the **position quantum** (smallest detectable movement) is:

$$\Delta x_{min} = \frac{1}{\text{minimap\_width}} \approx \frac{1}{238} \approx 0.0042$$

This means the player's apparent X position can only take discrete values: `..., 0.7089, 0.7131, 0.7173, ...`

### Why Velocity Prediction Fails at Micro-Distances

The velocity prediction system (`src/routine/components.py` L512-560) uses:

```python
_VELOCITY_WINDOW = max(8, int(8 * timing.multiplier))  # 8 samples × 5ms = 40ms window
_DECEL_TIME = 0.012 * timing.multiplier                # 12ms deceleration estimate
_STOP_MARGIN = 0.003 * timing.multiplier               # 3ms safety margin
```

The prediction algorithm:
1. Collects (timestamp, x_position) samples at 5ms intervals
2. Computes velocity: `velocity = dx / dt`
3. Predicts stop point: `predicted_stop = current_x + velocity × _DECEL_TIME`
4. Releases key when `predicted_stop` crosses target

**This fails at micro-distances for three interconnected reasons:**

#### Reason 1: Zero-Velocity Delusion

At a distance of 0.0042 (1 pixel), the character needs to move from pixel N to pixel N+1. During the walk, the position stays at `0.7089` for several consecutive polls (the character is physically between pixels, but the discrete position hasn't updated yet). The velocity calculation sees:

```
t=0ms:  x=0.7089  →  velocity samples: [(0, 0.7089)]
t=5ms:  x=0.7089  →  velocity: (0.7089 - 0.7089) / 0.005 = 0.0
t=10ms: x=0.7089  →  velocity: 0.0
t=15ms: x=0.7089  →  velocity: 0.0        ← still zero, key still held!
t=20ms: x=0.7173  →  velocity jumps to positive  ← but we ALREADY overshot
```

The position jumps atomically from 0.7089 to 0.7173 (skipping 0.7131) because at walking speed, the character crosses 2 pixels during the sample window where velocity appeared to be zero.

#### Reason 2: Velocity Estimation Lag

The `_VELOCITY_WINDOW` of 8 samples (40ms) means the velocity estimate represents average movement over the **past** 40ms. For a 1-pixel correction that should take ~20ms of key-hold, the velocity signal is too latent:

- In the first 20ms: velocity = 0 (no pixel boundary crossed yet, key stays held)
- At 25ms: position jumps 2 pixels, velocity suddenly spikes
- Prediction fires, but the character is already past the target

The minimum controllable distance is roughly: `velocity × _VELOCITY_WINDOW_time + velocity × _DECEL_TIME`, which at typical walk speed (~0.2 units/s) is:

$$d_{min} \approx 0.2 \times 0.040 + 0.2 \times 0.012 \approx 0.010$$

Any target within 0.010 of the current position is **below the prediction system's resolution**.

#### Reason 3: The STOP_MARGIN Arms Race

`_STOP_MARGIN = 0.003` was tuned to stop *before* the target to compensate for momentum overshoot. But for micro-distances, this margin means the system releases the key when predicted_stop is within 0.003 of target. Since position is quantized to 0.0042, a margin of 0.003 is insufficient to guarantee landing on the correct pixel.

### Why Oscillation Detection Fails Across Rope

The oscillation tracking in `main()` (L663-664):

```python
last_walk_direction = None
direction_reversals = 0
```

These variables are **initialized once** at the top of `main()` and **never reset after vertical movement**. The code flow:

1. Pre-rope: Walk RIGHT to X=0.7131 → `last_walk_direction = 'right'`
2. Rope UP (Priority 3, L843-870) → `last_walk_direction` remains `'right'`
3. Post-rope: X drifted, needs walk LEFT → direction reversal detected!
4. `direction_reversals` increments to 1 (or 2 if pre-rope had corrections)

After rope, any X correction in the opposite direction from the last pre-rope walk counts as a "reversal," even though the rope fundamentally changes the character's position context. This causes **premature oscillation abort**.

### The Oscillation Cascade

Combining both issues creates a specific failure pattern:

```
Step 1: Walk RIGHT from 0.7089 → overshoot to 0.7173 (2px instead of 1px)
Step 2: Walk LEFT to correct → lands at 0.7131 or 0.7089 (reversal 1/2)
Step 3: Walk RIGHT again → overshoot to 0.7173 again (reversal 2/2)
Step 4: ⊘ Oscillation detected, abort with error 0.0042
```

Or with rope in the mix:

```
Step 1: Walk RIGHT to 0.7131, last_walk_direction='right'
Step 2: Rope UP
Step 3: Walk LEFT for post-rope X correction → direction_reversals=1
Step 4: Walk RIGHT for fine-tune → direction_reversals=2, ABORT
```

---

## 2. Code Line References

| Issue | File | Lines | Description |
|-------|------|-------|-------------|
| Velocity constants | `src/routine/components.py` | L512-514 | `_VELOCITY_WINDOW`, `_DECEL_TIME`, `_STOP_MARGIN` definitions |
| Velocity sampling | `src/routine/components.py` | L529-534 | Sample collection in walk poll loop |
| Predicted stop calc | `src/routine/components.py` | L546-558 | Velocity calculation and directional stop check |
| Key release on stop | `src/routine/components.py` | L559-563 | `_release_direction()` + break |
| Short-distance re-tap | `src/routine/components.py` | L451-456 | Fresh key press for short distances |
| Position quantization | `src/common/utils.py` | L192 | `x = point[0] / frame.shape[1]` |
| `adjust_tolerance` | `src/common/settings.py` | L91 | `adjust_tolerance = 0.005` |
| Oscillation init | `src/routine/components.py` | L663-664 | `last_walk_direction = None`, `direction_reversals = 0` |
| Oscillation check | `src/routine/components.py` | L791-808 | Reversal detection and abort logic |
| Priority 3 (rope) | `src/routine/components.py` | L843-870 | Normal Y adjustment — no reversal reset |
| Post-rope X walk | `src/routine/components.py` | L874-888 | X correction after rope, also no reversal reset |
| Distance thresholds | `src/routine/components.py` | L319-320 | `_LONG_DISTANCE = 0.06`, `_SHORT_DISTANCE = 0.03` |
| Short-distance probe skip | `src/routine/components.py` | L444 | `distance < _SHORT_DISTANCE` skips probes |
| Mech probe braking | `src/routine/components.py` | L500-520 | Continuous hold + opposite-direction brake |
| Timing multipliers | `src/common/timing.py` | L55-60 | Profile multiplier table |
| Position update timing | `src/common/timing.py` | L48 | `position_update: 0.03` base value |
| Input registration timing | `src/common/timing.py` | L49 | `input_registration: 0.05` base value |

---

## 3. Fix Approaches Comparison

### Approach A: Dead-Band Tolerance (Accept Quantization)

**How it works:** Recognize that `adjust_tolerance = 0.005` is close to the position quantum (`0.0042`). The character is often *already on the best possible pixel* but the system rejects it because `error = 0.0041 > 0.005 × 0.75 = 0.00375`. The fix: compute the nearest-pixel error and accept if the character is on the closest achievable pixel.

```python
# In main(), before walking:
PIXEL_QUANTUM = 1.0 / 238  # ~0.0042, or detect dynamically from minimap width
nearest_pixel_error = abs(d_x) % PIXEL_QUANTUM
at_nearest_pixel = nearest_pixel_error < PIXEL_QUANTUM * 0.25 or \
                   nearest_pixel_error > PIXEL_QUANTUM * 0.75

# If we're on the nearest pixel and error is < 1.5 pixels, accept it
if at_nearest_pixel and abs(d_x) < PIXEL_QUANTUM * 1.5:
    # This is the best we can do — accept
    break
```

**Alternatively (simpler):** Just increase `_STOP_MARGIN` for short distances:

```python
if distance < _SHORT_DISTANCE:
    effective_margin = PIXEL_QUANTUM * 0.5  # Half a pixel
else:
    effective_margin = _STOP_MARGIN
```

| Criterion | Rating | Notes |
|-----------|--------|-------|
| Precision | ★★★★★ | Mathematically optimal — accepts best achievable position |
| Input lag | ★★★★★ | None — reduces unnecessary walks |
| Cross-platform | ★★★☆☆ | Assumes ~238px minimap; needs dynamic detection or safe default |
| Complexity | ★★★★☆ | Simple concept, needs careful threshold tuning |

**Pros:**
- Eliminates oscillation at root cause (stops trying to achieve impossible precision)
- Zero additional input lag
- Reduces wasted steps

**Cons:**
- Minimap width varies by map; hardcoded quantum may be wrong
- Slightly less precise on very wide minimaps (larger pixel quantum)
- Doesn't fix the oscillation tracking across rope (separate fix needed)

---

### Approach B: Fixed-Duration Micro-Step

**How it works:** For distances below a threshold (~0.006, 1.5 pixels), abandon velocity prediction entirely and use a calibrated fixed-duration key tap. The tap duration is tuned to produce exactly 1 pixel of movement.

```python
if distance < 0.006:
    # Micro-step: fixed duration tap, no velocity prediction
    MICRO_TAP_DURATION = 0.015 * timing.multiplier  # ~15ms produces ~1px
    self._update_direction(direction)
    time.sleep(MICRO_TAP_DURATION)
    self._release_direction()
    time.sleep(0.020)  # Wait for position update
    return self._WALK_OK
```

| Criterion | Rating | Notes |
|-----------|--------|-------|
| Precision | ★★★☆☆ | Depends on tap calibration; map speed varies |
| Input lag | ★★★★☆ | Adds ~35ms per micro-step |
| Cross-platform | ★★☆☆☆ | Tap duration must be tuned per system speed; VM needs different value |
| Complexity | ★★★★★ | Very simple to implement |

**Pros:**
- Simple, obvious behavior
- No complex velocity math at small scale
- Predictable timing

**Cons:**
- Walk speed varies by class, buffs, and map
- VM/slow systems may need completely different tap duration
- Hard to guarantee exactly 1 pixel of movement
- May still oscillate if calibration is off

---

### Approach C: Dead-Band + Reversal Reset After Rope (Combined Fix)

**How it works:** Two independent, complementary fixes:

1. **Dead-band for micro-distances:** If `abs(d_x) < PIXEL_QUANTUM * 1.2` (~0.005), accept the position. The character is within ±1 pixel of target — the closest achievable.

2. **Reset oscillation tracking after rope:** After any vertical movement (rope/drop), reset `last_walk_direction` and `direction_reversals` since the position context has changed.

```python
# Fix 1: Dead-band in main() walk decision
PIXEL_QUANTUM = 0.0042  # ~1/238
x_threshold = max(settings.adjust_tolerance, PIXEL_QUANTUM * 1.2)
# ...or scale the X threshold to be quantization-aware

# Fix 2: After any vertical movement in Priority 1 or Priority 3
if d_y < 0:
    self._move_up(target_y=self.target[1])
    # ... existing position update code ...
    
# Reset walk tracking after vertical movement
last_walk_direction = None
direction_reversals = 0
```

| Criterion | Rating | Notes |
|-----------|--------|-------|
| Precision | ★★★★★ | Optimal — accepts best pixel, allows post-rope correction |
| Input lag | ★★★★★ | None — reduces unnecessary walks AND prevents false oscillation |
| Cross-platform | ★★★★☆ | PIXEL_QUANTUM can use safe constant; reversal reset is universal |
| Complexity | ★★★★☆ | Two small, independent changes |

**Pros:**
- Fixes BOTH root causes (quantization + false oscillation)
- Zero additional latency
- Each fix is independently testable
- Safe — only makes the system more tolerant, doesn't change walk mechanics

**Cons:**
- Dead-band may accept positions that are technically improvable on wider minimaps
- Needs slight thought about where to place the reversal reset (multiple code paths)

---

### Approach D: Adaptive Velocity Window + Clamped Minimum Walk

**How it works:** Dynamically shrink the velocity window for short distances and clamp the minimum walk distance to prevent sub-pixel attempts.

```python
# Dynamic velocity window based on distance
if distance < 0.006:
    _VELOCITY_WINDOW = 3       # Only 15ms — faster response
    _DECEL_TIME = 0.005        # Minimal deceleration expectation
    _STOP_MARGIN = 0.001       # Tight margin
elif distance < _SHORT_DISTANCE:
    _VELOCITY_WINDOW = 5
    # ... medium values
else:
    _VELOCITY_WINDOW = max(8, int(8 * timing.multiplier))
    _DECEL_TIME = 0.012 * timing.multiplier
    _STOP_MARGIN = 0.003 * timing.multiplier

# Minimum sensible walk: if remaining distance < half a pixel quantum, don't walk
if abs(d_x) < PIXEL_QUANTUM * 0.5:
    break  # Can't improve further
```

| Criterion | Rating | Notes |
|-----------|--------|-------|
| Precision | ★★★☆☆ | Better than static, but still fundamentally limited by quantization |
| Input lag | ★★★☆☆ | Shorter window = noisier velocity estimate = risk of overshoot |
| Cross-platform | ★★★☆☆ | Constants still need tuning per platform |
| Complexity | ★★☆☆☆ | More branching logic, harder to verify correct behavior |

**Pros:**
- Faster response at micro-distances
- Works within existing velocity framework

**Cons:**
- Shorter velocity window = noisier, less reliable
- Adds complexity without addressing the fundamental issue (discrete position)
- Still prone to the "zero then sudden jump" problem
- Doesn't fix rope-crossing oscillation detection

---

## 3.1 Approach Ranking

| Rank | Approach | Precision | Input Lag | Cross-Platform | Complexity | Final Score |
|------|----------|-----------|-----------|----------------|------------|-------------|
| **1** | **C: Dead-Band + Reversal Reset** | ★★★★★ | ★★★★★ | ★★★★☆ | ★★★★☆ | **18/20** |
| 2 | A: Dead-Band Only | ★★★★★ | ★★★★★ | ★★★☆☆ | ★★★★☆ | 17/20 |
| 3 | B: Fixed-Duration Micro-Step | ★★★☆☆ | ★★★★☆ | ★★☆☆☆ | ★★★★★ | 14/20 |
| 4 | D: Adaptive Velocity Window | ★★★☆☆ | ★★★☆☆ | ★★★☆☆ | ★★☆☆☆ | 11/20 |

**Winner: Approach C** — fixes both root causes with minimal code change and zero latency impact.

---

## 4. Recommended Approach

### Approach C: Dead-Band + Reversal Reset — Implementation Pseudocode

#### Change 1: Quantization-Aware X Threshold

In `main()`, around L688 (where `x_needs_adjust` is computed):

```python
# Current code:
x_threshold = settings.adjust_tolerance * 0.75 if y_needs_adjust else settings.adjust_tolerance
x_needs_adjust = abs(d_x) > x_threshold

# New code:
PIXEL_QUANTUM = 0.0042  # 1 minimap pixel ≈ 1/238
x_threshold = settings.adjust_tolerance * 0.75 if y_needs_adjust else settings.adjust_tolerance

# Dead-band: if error is less than 1.2 pixels AND we're on the nearest achievable pixel,
# don't attempt further X correction — it will overshoot
if abs(d_x) < PIXEL_QUANTUM * 1.5 and abs(d_x) > 0:
    # We're within 1.5 pixels of target. Walking will likely overshoot to 2px away.
    # Accept this as "close enough" — it IS the closest pixel or one pixel off.
    x_needs_adjust = False
else:
    x_needs_adjust = abs(d_x) > x_threshold
```

**Rationale:** The condition `abs(d_x) < 0.0063` (1.5 × quantum) catches exactly the case where the character is on the nearest or adjacent pixel. Walking from here will cross 0-2 pixels, landing on a position that's no better (and often worse) than current.

The `adjust_tolerance = 0.005` already implies that 0.005 error is acceptable. The dead-band just prevents the system from futilely trying to improve a 0.0041 error that maps to 0.0 or 0.0042 after walking.

#### Change 2: Reset Oscillation Tracking After Vertical Movement

After **Priority 3** rope/drop (around L870) and after **Priority 1** Y recovery (around L759):

```python
# After vertical movement, reset walk direction tracking
# Rationale: rope changes position context entirely; pre-rope walk directions
# are irrelevant and would falsely trigger oscillation detection
last_walk_direction = None
direction_reversals = 0
```

This should be inserted in **three locations**:
1. After Priority 1 Y recovery (after rope/drop in recovery path, ~L759)
2. After Priority 3 normal Y adjustment (after rope/drop, ~L870)
3. After the post-rope X walk in Priority 3 (`~L888`) — reset again since this was a post-rope context

#### Change 3: (Optional Enhancement) Dynamic PIXEL_QUANTUM

Instead of hardcoding `0.0042`, derive it from the actual minimap width:

```python
# In Adjust.__init__ or main():
if hasattr(config, 'capture') and hasattr(config.capture, 'mm_tl') and hasattr(config.capture, 'mm_br'):
    minimap_width = config.capture.mm_br[0] - config.capture.mm_tl[0]
    PIXEL_QUANTUM = 1.0 / max(minimap_width, 100)  # Safety floor
else:
    PIXEL_QUANTUM = 0.0042  # Conservative default
```

This makes the fix accurate regardless of map/minimap size.

---

## 5. Control Theory Context

### Dead-Band (Dead Zone)

The core concept from control theory. A **dead-band** is a range of input values where the controller output is zero — no corrective action is taken. It prevents oscillation in systems where the sensor resolution is coarser than the controller's setpoint precision.

**Application here:** The minimap position sensor has resolution of ~0.0042 (1 pixel). The controller (Adjust) targets precision of 0.005. Since `0.005 ≈ 0.0042 × 1.2`, the target precision is *barely above sensor resolution*. Any control action at this scale will  overshoot because the actuator (walking) cannot produce sub-pixel displacements.

The dead-band of `±0.0063` (1.5 pixels) prevents futile correction attempts.

### Hysteresis (Schmitt Trigger) 

From the hysteresis research: a **Schmitt trigger** uses different thresholds for activation vs. deactivation to prevent chattering. The current oscillation detection is already a form of hysteresis (requires 2 reversals to trigger), but it lacks **state reset** — the hysteresis memory persists across context changes (rope), causing false triggers.

The reversal reset after rope is analogous to clearing the Schmitt trigger's memory when the system undergoes a discontinuous state change.

### Quantization Error

In digital control, **quantization error** is the difference between a continuous value and its nearest discrete representation. For the minimap:

$$e_{quantization} = \frac{\Delta x_{min}}{2} = \frac{0.0042}{2} = 0.0021$$

The maximum achievable precision is ±0.0021, which is well within `adjust_tolerance = 0.005`. The system's current problem is that it doesn't recognize this limit and keeps attempting corrections that can only make things worse.

### Deadbeat Control

A **deadbeat controller** drives the error to zero in the minimum number of steps. For the discrete minimap system, the theoretical minimum is 1 step (walk to nearest pixel). The current velocity prediction tries to be a deadbeat controller but fails because:
1. The plant model (character physics) is unknown and variable
2. The sensor (minimap) has quantization that the controller doesn't account for
3. The actuator (key hold duration) has a minimum effective distance of ~1-2 pixels

The dead-band approach is more appropriate: it recognizes the **irreducible error** and doesn't chase it.

---

## 6. Opposite-Direction Braking Analysis

### Question: Would briefly tapping the opposite direction before a micro-correction help?

**Concept:** Before walking RIGHT from 0.7089 to 0.7131, briefly tap LEFT to "zero out" any residual rightward momentum from a previous walk, making the subsequent RIGHT walk more predictable.

### Analysis

**In MapleStory physics:**
- Walking has no meaningful momentum/acceleration curve — characters reach walk speed almost instantly and stop almost instantly
- The `_DECEL_TIME = 0.012s` is mostly input processing lag, not physical deceleration
- There is no residual velocity from a previous walk if the key was released cleanly

**Where braking DOES help (and is already used):**
- Flash jump braking (`movement.py`, `brake_after_flash`) — this works because flash jump has significant airborne momentum that persists after key release. Walking does not.

**Risks of opposite-direction tap before micro-walk:**
1. **Double-tap dash trigger:** Previously handled by `_skip_walk_probes = True`, now solved at the probe level with continuous direction hold + opposite-direction braking. A same-direction double-tap is no longer possible during probes.
2. **Added input lag:** ~25-40ms for the tap + settle, on every micro-walk
3. **Position regression:** The brake tap itself causes a small movement AWAY from target, increasing the required correction distance
4. **Game physics inconsistency:** Some maps have different friction/speed; a brake tap might cause noticeable regression on low-friction maps

### Verdict: **Not recommended**

Walking momentum is negligible in MapleStory. The overshoot problem is caused by **position quantization and velocity estimation lag**, not residual momentum. Adding an opposite-direction brake would:
- Add 25-40ms latency per micro-walk with no benefit
- Risk double-tap dash for some classes
- Potentially worsen positioning by moving away from target

The dead-band approach (Approach C) solves the root cause without any additional key presses.

---

## Summary

| Finding | Detail |
|---------|--------|
| **Root cause 1** | Position quantized to ~0.0042 intervals; velocity prediction cannot control sub-pixel movement |
| **Root cause 2** | Oscillation tracking (`direction_reversals`) persists across rope, falsely aborting post-rope corrections |
| **Best fix** | Approach C: Dead-band (skip X correction when within 1.5 pixels) + Reset reversals after rope |
| **Lines to change** | L688 (x_needs_adjust threshold), L759/L870/L888 (reversal reset after vertical) |
| **Braking approach** | Not useful — walking has no momentum; latency cost > benefit |
| **Control theory** | Classic dead-band problem: controller precision exceeds sensor resolution |
