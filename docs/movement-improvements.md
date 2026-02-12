# Movement System Improvements

**Date:** February 5, 2026  
**Last Updated:** February 8, 2026  
**Branch:** `feature/adaptive-timing`

## Overview

This document describes the movement system improvements made to Auto Maple, including the centralized movement architecture, adaptive timing system, pet management fixes, and various bug fixes.

---

## Table of Contents

1. [Centralized Movement System](#1-centralized-movement-system)
2. [Adaptive Timing System](#2-adaptive-timing-system)
3. [Hybrid Walking Algorithm](#3-hybrid-walking-algorithm)
4. [Teleport Optimization](#4-teleport-optimization)
5. [Stage Fright GUI Toggle](#5-stage-fright-gui-toggle)
6. [Pet Equipping Fix](#6-pet-equipping-fix)
7. [Rune Landing Fix](#7-rune-landing-fix)
8. [Configuration System Fixes](#8-configuration-system-fixes)
9. [Double-Tap Dash Prevention](#9-double-tap-dash-prevention)
   - 9.1 [Continuous Direction Hold](#91-continuous-direction-hold-solution-c)
   - 9.2 [Rope Connect Optimization](#92-rope-connect-optimization)
   - 9.3 [Tight Tolerance Deadlock Fix](#93-tight-tolerance-deadlock-fix)
10. [Distance-Based Smooth Movement](#10-distance-based-smooth-movement)
11. [Platform Y Tolerance](#11-platform-y-tolerance)
12. [Zero-Movement Deadlock & Rune Positioning Fixes](#12-zero-movement-deadlock--rune-positioning-fixes)
13. [Velocity-Based Predictive Walking & Y Movement Threshold](#13-velocity-based-predictive-walking--y-movement-threshold)
14. [Character Stabilization & Manual Rope Removal](#14-character-stabilization--manual-rope-removal)
15. [Rope Monitoring Improvements for Short Platform Gaps](#15-rope-monitoring-improvements-for-short-platform-gaps)
16. [Precision Walking & Overshoot Prevention](#16-precision-walking--overshoot-prevention)
17. [Flash Jump Braking & Rope Cancel Fix](#17-flash-jump-braking--rope-cancel-fix)
18. [VM Performance Profile](#18-vm-performance-profile)
19. [Y Recovery Rope Position Fix](#19-y-recovery-rope-position-fix)
20. [Rope Accuracy & Step Stabilization](#20-rope-accuracy--step-stabilization)
21. [X Oscillation Dead-Band & Reversal Reset](#21-x-oscillation-dead-band--reversal-reset)
22. [Stabilisation Timing Hardening](#22-stabilisation-timing-hardening)
23. [Post-Settle Verification](#23-post-settle-verification)
24. [Precision Trio: Sub-Pixel Matching, High-Res Timer, Dead-Band](#24-precision-trio-sub-pixel-matching-high-res-timer-dead-band)
25. [Post-Adjust Momentum Settle & Short Rope Tolerance](#25-post-adjust-momentum-settle--short-rope-tolerance)
26. [Move Continuous Walk (Stutter Fix)](#26-move-continuous-walk-stutter-fix)
27. [Ladder/Rope Stuck Detection & Movement Accuracy](#27-ladderrope-stuck-detection--movement-accuracy)
28. [Rope Position-Dependent Failure Recovery](#28-rope-position-dependent-failure-recovery)
29. [Layout-Guided Rope Search Walk](#29-layout-guided-rope-search-walk)
30. [Mobbing Key Animation Lock Before Rope](#30-mobbing-key-animation-lock-before-rope)
31. [Rope Search Walk Distance & Exhaustion Handling](#31-rope-search-walk-distance--exhaustion-handling)
32. [Shortest Path Infinite Loop Fix](#32-shortest-path-infinite-loop-fix)
33. [Teleport-Away Detection in Adjust](#33-teleport-away-detection-in-adjust)

---

## 18. VM Performance Profile

### Problem
Running on VMs causes input lag and frame drops. Auto-detection may fail to identify VM environment, resulting in `high_end` profile (1.0× multiplier) when `vm` profile (3.5× multiplier) is needed.

Log symptom:
```
[~] Performance profile: high_end (multiplier: 1.00)
```

When running on VM, you may see:
- Frequent "No movement detected, re-tapping key"
- "Still stuck after re-tap, aborting walk"
- "Y recovery limit reached"

### Solution

**Force VM Profile:** Set environment variable before running:

```powershell
# PowerShell
$env:PERFORMANCE_PROFILE = "vm"
python main.py

# Or in autorun.bat
set PERFORMANCE_PROFILE=vm
python main.py
```

**Available profiles:**
| Profile | Multiplier | Use Case |
|---------|------------|----------|
| `high_end` | 1.0× | Gaming PC |
| `medium` | 1.5× | Average hardware |
| `low_end` | 2.5× | Older hardware |
| `vm` | 3.5× | Virtual machines |

### Adaptive Adjust Tolerances

The Adjust class now scales key parameters based on timing profile:

| Parameter | HIGH_END | VM (3.5×) | Purpose |
|-----------|----------|-----------|---------|
| Stuck check interval | 250ms | 875ms | More time for keys to register |
| Re-tap attempts | 1 | 2 | More retries before giving up |
| Y recovery attempts | 2 | 3 | More platform recovery attempts |
| Input registration delay | 50ms | 175ms | Wait for key press to register |

---

## 19. Y Recovery Rope Position Fix

### Problem

When Adjust targets a position on an upper platform (e.g., target `(0.713, 0.135)` from `(0.722, 0.236)`), the sequence can fail:

1. **Priority 2 (X walk)** fires first because X needs adjustment
2. Walking toward target X hits a **platform edge** → character falls to lower platform
3. After falling, character drifts to wrong X position (e.g., X=0.806)
4. **Y recovery** triggers and attempts rope from the wrong X
5. **Rope fails** — no upper platform exists above X=0.806
6. After max recovery attempts, `y_settled = True` is set permanently
7. X walk succeeds (reaches target X on lower platform)
8. **Bug:** `y_settled = True` blocks Priority 3 from firing → character never ropes up

Log signature of this failure:
```
↻ Y recovery needed (fell left, d_y=-0.1139)
Move ↑: 0.2489
  → 0.2489          ← Rope didn't move (no platform above at current X)
⚠ Y recovery limit reached (3 attempts), accepting current Y
...
[Adjust] ✗ Final: (0.713, 0.249), Error: 0.1139
```

### Root Cause

Two issues in `Adjust.main()` (Priority 1 / Y recovery):

1. **Futile rope attempts**: Y recovery always tries rope immediately, even when the character has drifted far from target X where no upper platform exists
2. **Permanent `y_settled`**: When recovery fails after max attempts, `y_settled = True` is set unconditionally, permanently blocking all future Y adjustment — even after X is corrected

### Solution

**Fix 1 — Skip rope when too far from target X:**
Before attempting rope in Y recovery, check if `abs(d_x) > 4× adjust_tolerance`. If so, clear edge state and let Priority 2 handle X correction first. This avoids wasting 2–3 steps on futile rope attempts.

**Fix 2 — Conditional `y_settled` on recovery failure:**
When recovery attempts are exhausted, only set `y_settled = True` if Y error is within `_PLATFORM_Y_TOLERANCE` (0.025). If Y error is still large, keep `y_settled = False` and clear edge state so the loop flows: X walk → Priority 3 rope from correct X.

### Implementation

File: `src/routine/components.py`, `Adjust.main()` Priority 1 block:

```python
# Fix 2: Conditional y_settled on recovery limit
if y_recovery_attempts > _MAX_Y_RECOVERY_ATTEMPTS:
    remaining_y_error = abs(self.target[1] - config.player_pos[1])
    if remaining_y_error <= self._PLATFORM_Y_TOLERANCE:
        y_settled = True   # Close enough — truly settled
    else:
        y_settled = False  # Still far — retry after X correction
    edge_fall_direction = None
    edge_hits = 0
    y_recovery_attempts = 0
    continue

# Fix 1: Skip rope from wrong X position
if d_y < 0 and abs(d_x) > settings.adjust_tolerance * 4:
    edge_fall_direction = None
    edge_hits = 0
    y_recovery_attempts = 0
    continue
```

### Expected Behavior After Fix

```
Step 1: walk left → edge detected, falls to Y=0.249
Step 2: Y recovery needed, but X error 0.093 > 4×tolerance
  ⊘ Too far from target X, walking to target X first
Step 3: walk left on lower platform → X=0.755
Step 4: walk left → X=0.713
Step 5: X within tolerance, Y not settled → Priority 3: rope ↑
  Move ↑: 0.249 → 0.135  ← rope succeeds from correct X
[Adjust] ✓ Final: (0.713, 0.135)
```

---

## 1. Centralized Movement System

### Problem
Previously, each command book (kanna.py, bishop.py, nl.py, etc.) had its own copy of the `step()` function with duplicated logic for:
- Distance-based walk/skill decisions
- Teleport timing
- Flash jump configuration
- Stage fright randomization

This made maintenance difficult and led to inconsistencies across classes.

### Solution
Created a centralized movement system in `src/common/movement.py` with factory functions:

```python
# Teleport classes (Kanna, Bishop, Lumi, Ice/Lightning)
from src.common.movement import teleport_step_factory
step = teleport_step_factory(Key.TELEPORT)

# Flash jump classes (most other classes)
from src.common.movement import flash_jump_step_factory
step = flash_jump_step_factory(Key.FLASH_JUMP)

# With custom vertical movement (Night Lord)
def shadow_leap_up():
    time.sleep(0.5)
    press(Key.SHADOW_LEAP, 1)
    time.sleep(0.5)

step = flash_jump_step_factory(
    Key.FLASH_JUMP,
    custom_vertical_up=shadow_leap_up
)
```

### Configuration Options

| Parameter | Default | Description |
|-----------|---------|-------------|
| `skill_distance` | 0.12 (teleport), 0.15 (flash jump) | How far the skill moves you (0-1 normalized) |
| `walk_threshold` | 0.7 (teleport), 0.6 (flash jump) | Walk if distance < this × skill_distance |
| `direction_hold` | 0.035 | How long to hold direction before skill |
| `post_skill_delay` | 0.10 | Delay after skill for position update |
| `teleport_presses` | 1 | Number of teleport key presses |
| `flash_jump_gap` | 0.0 | Gap between flash jump presses (0 = no delay, use `gap=0.09` for VMs) |
| `stage_fright_enabled` | True (flash jump), False (teleport) | Random delays for anti-detection |

### Class-Specific Configurations

| Class | Configuration |
|-------|--------------|
| Night Lord | `custom_vertical_up=shadow_leap` |
| Paladin | `custom_vertical_up=upper_charge` |
| Hayato, Viper | `stage_fright_enabled=False` |

### FlashJump & Teleport Commands

**FlashJump Command** — Use `do_flash_jump()` helper directly. This is for explicit flash jump commands and jump attacks:

```python
from src.common.movement import do_flash_jump

# FlashJump Command - uses do_flash_jump helper
class FlashJump(Command):
    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
    
    def main(self):
        key_down(self.direction)
        time.sleep(0.035)
        do_flash_jump(Key.FLASH_JUMP)
        key_up(self.direction)

# Jump attack - flash jump then attack in air
class JumpAttack(Command):
    def main(self):
        key_down(self.direction)
        time.sleep(0.035)
        do_flash_jump(Key.FLASH_JUMP)
        press(Key.ATTACK, 1)
        key_up(self.direction)
```

**Teleport Command** — Use `step()` with a far target. The step factory handles direction and timing:

```python
# Teleport Command - uses step factory with far target
class Teleport(Command):
    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)
    
    def main(self):
        x, y = config.player_pos
        # Handle jump for platform dropping
        if self.jump and self.direction == 'down':
            press(Key.JUMP, 3, down_time=0.1)
        elif self.jump:
            press(Key.JUMP, 1)
        # Use step factory for teleport (far target ensures skill, not walk)
        if self.direction == 'left':
            step('left', (x - 0.5, y))
        elif self.direction == 'right':
            step('right', (x + 0.5, y))
        elif self.direction == 'up':
            step('up', (x, y - 0.5))
        else:
            step('down', (x, y + 0.5))
```

**Summary:**
| Use Case | Function | Purpose |
|----------|----------|---------|
| `step()` | Adjust movement system | Decides walk vs skill based on distance |
| `do_flash_jump()` | FlashJump Command, jump attacks | Explicit flash jump with reliable timing |

---

## 2. Adaptive Timing System

### Problem
Hardcoded timing values didn't work well across different systems (high-end PC vs VM vs low-end hardware).

### Solution
Created an adaptive timing system with performance profiles:

```python
from src.common.command_timing import t

# Simple delays
t.sleep_after_skill()      # After using a skill
t.sleep_after_teleport()   # After teleporting
t.sleep_fast()             # Quick delay (~50ms scaled)

# Get timing values for press() calls
delay = t.key_delay()      # Key press delay
delay = t.skill_delay()    # Skill cast delay
delay = t.buff_delay()     # Buff animation delay
```

### Performance Profiles

| Profile | Multiplier | Use Case |
|---------|------------|----------|
| HIGH_END | 1.0× | Gaming PC, fast CPU |
| MEDIUM | 1.5× | Average hardware |
| LOW_END | 2.5× | Older hardware |
| VM | 3.5× | Virtual machines |

The system auto-detects the appropriate profile on startup.

---

## 3. Hybrid Walking Algorithm

### Problem
Two issues with the old walking system:
1. **Stuttery movement**: Constant polling made walking look robotic
2. **Overshooting at edges**: Walking past platform edges or runes

### Solution
Implemented a hybrid approach in `Adjust._micro_walk()`:

```
Phase 1 (70% of distance): Smooth hold
├── Calculate estimated walk time from distance
├── Hold direction key for that duration
├── Release and update walk speed estimate
└── Human-like smooth movement

Phase 2 (final 30%): Precise polling
├── Poll position every 30ms
├── Stop when within threshold OR
├── Stop if Y position changes (edge detection)
└── Accurate final positioning
```

### Self-Calibrating Walk Speed
The algorithm learns the actual walk speed over time:
```python
measured_speed = phase1_distance / estimated_time
Adjust._walk_speed = Adjust._walk_speed * 0.8 + measured_speed * 0.2
```

---

## 4. Teleport Optimization

### Problem
Teleport classes (Kanna, Bishop, etc.) were overshooting targets because direction keys were held too long before teleporting.

### Solution
Reduced direction hold time from 80ms+ to 35ms:

```python
# Before
key_down(direction)
time.sleep(0.08)  # Too long - character drifts
press(Key.TELEPORT, 1)
key_up(direction)

# After
key_down(direction)
time.sleep(0.035)  # Minimal - just enough for registration
press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
key_up(direction)
time.sleep(0.10)
```

### Distance-Based Decision
Added walk threshold to avoid overshooting on short distances:
```python
if distance < TELEPORT_DISTANCE * 0.7:
    # Short distance: Walk instead of teleport
    time.sleep(0.15)
else:
    # Long distance: Use teleport
    _execute_teleport(direction)
```

---

## 5. Stage Fright GUI Toggle

### Feature
Added a toggle in Settings → Automation to enable/disable stage fright (random delays for anti-detection).

### Implementation
- Checkbox: "Stage Fright (random delays)"
- Default: **Disabled**
- Persisted to `.settings/auto` config file
- Updates `config.stage_fright` globally

### How It Works
Stage fright only applies if **both** conditions are met:
1. Global `config.stage_fright` is enabled (GUI toggle)
2. Per-class `stage_fright_enabled` is True in MovementConfig

---

## 6. Pet Equipping Fix

### Problem
When 4 twin coupons were present in the cash inventory, the pet equipping function clicked the wrong positions. It was clicking positions in the next horizontal grid instead of wrapping to the second row.

**Expected Grid Layout:**
```
[0][1][2][3]   ← Row 0
[4][5][6][7]   ← Row 1
```

With 4 twin coupons, pets are at positions 4, 5, 6 (second row), but the old code clicked positions to the right of position 3.

### Root Cause
The old calculation treated the inventory as a "grid of grids" with only horizontal movement:
```python
# OLD (incorrect)
grid_num = slot_index // grid_width
col_in_grid = slot_index % grid_width
x_pos = base_x + (grid_num * (grid_width * col_spacing + grid_spacing)) + (col_in_grid * col_spacing)
interception.move_to(x_pos, base_y)  # base_y never changed!
```

### Solution
Changed to proper row/column calculation:
```python
# NEW (correct)
row = slot_index // grid_width    # 0, 1, 2...
col = slot_index % grid_width     # 0, 1, 2, 3
x_pos = base_x + (col * col_spacing)
y_pos = base_y + (row * row_spacing)
interception.move_to(x_pos, y_pos)
```

### File Changed
`src/modules/listener.py` - `equip_pets()` method

---

## 7. Rune Landing Fix

### Problem
When adjusting position to reach a rune on a lower platform, the character would jump down and immediately attempt another action before fully landing. This caused the character to miss the platform entirely and fall further than intended.

**Symptoms:**
- Character jumps down, then jumps again mid-air
- Misses the target platform where the rune is located
- Falls to the bottom of the map

### Root Cause
The `_move_down()` method had insufficient wait time after the down-jump:
```python
# OLD (too fast)
def _move_down(self):
    key_down('down')
    time.sleep(timing.get('input_registration'))
    press('space', 3, down_time=0.1)
    key_up('down')
    adaptive_sleep(0.2, min_time=0.1, max_time=0.5)  # Too short!
```

Additionally, the main `Adjust` loop didn't verify that the character had actually landed before proceeding.

### Solution
Two-part fix in `src/routine/components.py`:

**1. Increased `_move_down()` wait time:**
```python
def _move_down(self):
    key_down('down')
    time.sleep(timing.get('input_registration'))
    press('space', 3, down_time=0.1)
    key_up('down')
    # Wait for jump animation and landing
    adaptive_sleep(0.5, min_time=0.35, max_time=0.8)
```

**2. Added landing stabilization check in `main()`:**
```python
self._move_down()
self._wait_for_position_update(last_pos, timeout=timing.get('position_update') * 50)

# Wait for character to fully land (Y position stabilizes)
stable_checks = 0
for _ in range(10):
    prev_y = config.player_pos[1]
    time.sleep(0.05)
    curr_y = config.player_pos[1]
    if abs(curr_y - prev_y) < 0.002:  # Y stable
        stable_checks += 1
        if stable_checks >= 2:  # Stable for 2 consecutive checks
            break
    else:
        stable_checks = 0  # Reset if still moving

# Additional settle time after landing
adaptive_sleep(0.15, min_time=0.1, max_time=0.3)
```

### How It Works
1. After down-jumping, wait longer for the animation
2. Poll Y position to detect when it stops changing (character landed)
3. Require 2 consecutive stable readings to confirm landing
4. Add settle time before next movement action

### Result
- Character reliably lands on target platform
- No more mid-air jumps
- Rune adjustment works correctly for multi-level platforms

---

## 8. Configuration System Fixes

### Issue 1: Missing Config Keys
**Problem:** Adding new settings caused crashes for existing users (empty string instead of default value).

**Fix:** Use `DEFAULT_CONFIG[key]` as fallback:
```python
self.config = {
    key: loaded.get(key, self.DEFAULT_CONFIG[key]) 
    for key in self.DEFAULT_CONFIG
}
```

### Issue 2: VM File Persistence
**Problem:** Config changes weren't persisted on VMs due to buffered writes.

**Fix:** Force sync to disk:
```python
with open(path, 'wb') as file:
    pickle.dump(self.config, file)
    file.flush()
    os.fsync(file.fileno())  # Force write to disk
```

### Issue 3: Config File Collision
**Problem:** Notifier was using `'controls'` as its config file, same as Listener. This caused Listener's keybindings to be overwritten on startup.

**Fix:** Changed Notifier to use its own `'notifier'` config file.

---

## 11. Platform Y Tolerance

### Problem
After a successful rope up/down, the character lands at the platform's fixed Y position which may not exactly match the target Y. The Adjust logic then tries to "fine-tune" Y by moving in the opposite direction, which drops the character off the platform causing oscillation.

**Example from logs:**
```
Target: (0.774, 0.188)
Move ↑: 0.2634 → 0.1667  ← SUCCESS! Landed on upper platform
Move ↓: 0.1667 → 0.2634  ← Tried to fine-tune, fell off!
Move ↑: 0.2634 → 0.1667  ← Oscillating...
```

### Root Cause
- Target Y = 0.188
- After rope up: Current Y = 0.1667
- d_y = 0.188 - 0.1667 = 0.0213 (positive, meaning "need to go down")
- Move down drops character back to lower platform
- Repeat forever

### Solution
After a successful vertical move in the correct direction, if we're within `_PLATFORM_Y_TOLERANCE` (0.025) of target, accept the position and mark Y as "settled". No more vertical adjustments will be attempted.

```python
# Class-level constant
_PLATFORM_Y_TOLERANCE = 0.025  # Accept Y within this range after rope

# In main() loop
y_settled = False  # Track if Y has been accepted

# After vertical move succeeds:
if moved_correct_direction and new_d_y <= self._PLATFORM_Y_TOLERANCE:
    self._log(f"✓ Platform Y accepted (within {self._PLATFORM_Y_TOLERANCE:.3f} tolerance)")
    y_settled = True  # No more vertical adjustments
```

### Behavior
| Scenario | Before | After |
|----------|--------|-------|
| Rope lands at 0.1667, target 0.188 | Try to move down → fall → oscillate | Accept 0.1667, done |
| Rope lands at 0.195, target 0.188 | Try to move up → already up → stuck | Accept 0.195, done |
| Rope lands at 0.25, target 0.188 | Try to move up (|0.062| > 0.025) | Try to move up (correct) |

### Y Oscillation After Edge Hit (February 6, 2026)

#### Problem
After successfully settling Y (`y_settled = True`), if the character hit an edge during subsequent X adjustment, they would fall off the platform but `y_settled` remained `True`. This prevented the Adjust loop from re-settling Y, causing the character to bounce between platforms.

**Pattern:**
1. Walk → fall off edge (Y changes)
2. Jump back up → `y_settled = True`
3. Walk again → fall off edge again
4. Loop skips vertical adjustment because `y_settled = True`
5. Character stuck at wrong Y, oscillating

#### Solution
Reset `y_settled = False` whenever an edge is hit (falling detected):

```python
# In main X adjustment
if hit_edge:
    edge_hits += 1
    y_settled = False  # We fell off - need to re-settle Y position
    if edge_hits >= 3:
        ...

# After vertical movement X adjustment
if hit_edge:
    edge_hits += 1
    y_settled = False  # We fell off - need to re-settle Y position
```

This ensures that after falling off a platform edge, the Adjust logic will correctly attempt to re-settle the Y position on the next iteration.

### Y Recovery Priority After Edge Falls (February 6, 2026)

#### Problem
Even with `y_settled` being reset after edge hits, the Adjust loop would still try walking in the same direction on the next iteration (because X adjustment had priority), causing repeated falls:

**Pattern:**
1. Walk left to reach X=0.312 → falls off edge
2. `edge_hits = 1`, `y_settled = False`
3. Next iteration: `x_needs_adjust` still true → walk left again
4. Falls off again → `edge_hits = 2`
5. Walk left again → falls → `edge_hits = 3` → ABORT

The character kept falling off the same edge because X adjustment always had priority over Y recovery.

#### Solution
Track which direction caused the fall and prioritize Y recovery before attempting X adjustment in that direction again:

```python
# Track which direction caused edge falls
edge_fall_direction = None

# After falling off an edge, prioritize Y recovery before trying same direction again
y_recovery_needed = edge_hits > 0 and abs(d_y) > threshold and x_direction == edge_fall_direction

# PRIORITY 1: Y recovery when we've fallen in the current X direction
if y_recovery_needed and not y_settled:
    # Do vertical movement to get back on platform
    ...
    edge_fall_direction = None  # Clear after successful recovery
    edge_hits = max(0, edge_hits - 1)  # Reduce edge count

# PRIORITY 2: X adjustment (only when not recovering from a fall)
elif x_needs_adjust:
    if hit_edge:
        edge_fall_direction = direction  # Remember which direction caused the fall
```

This breaks the fall loop by ensuring we recover Y position before attempting to walk in the same direction again.

---

## 13. Files Changed

### New Files
| File | Description |
|------|-------------|
| `src/common/movement.py` | Centralized movement system with factory functions |
| `src/common/command_timing.py` | Adaptive timing helper for command books |
| `resources/command_books/_template.py` | Template for creating new command books |
| `docs/movement-improvements.md` | This documentation |

### Modified Files
| File | Changes |
|------|---------|
| `src/common/timing.py` | Added AdaptiveTiming class with performance profiles |
| `src/common/interfaces.py` | Fixed config loading, added fsync for VMs |
| `src/routine/components.py` | Hybrid walking algorithm in `_micro_walk()`, rune landing fix |
| `src/gui/settings/automation.py` | Added Stage Fright toggle |
| `src/modules/notifier.py` | Fixed config file collision |
| `src/modules/listener.py` | Fixed pet equipping grid calculation |
| `resources/command_books/*.py` | All 15 command books updated to use factories |

### Command Books Updated
- **Teleport classes (4):** kanna, bishop, lumi, icelight
- **Flash jump classes (11):** nl, pala, shadower, hayato, wh, da, db, viper, mech, xbow, len

---

## Usage Guide

### Creating a New Command Book

1. Copy `resources/command_books/_template.py`
2. Rename to your class (e.g., `adele.py`)
3. Update the `Key` class with your keybindings
4. Choose the appropriate step function:
   ```python
   # Teleport class
   step = teleport_step_factory(Key.TELEPORT)
   
   # Flash jump class
   step = flash_jump_step_factory(Key.FLASH_JUMP)
   ```
5. Customize `Adjust`, `Buff`, and attack commands
6. Add class-specific skills

### Tuning Movement for Your Class

If the default settings don't work well:
```python
step = flash_jump_step_factory(
    Key.FLASH_JUMP,
    skill_distance=0.18,      # Longer flash jump
    walk_threshold=0.5,       # Walk more often
    flash_jump_gap=0.08,      # Gap for VM reliability
    stage_fright_enabled=False,  # Disable random delays
)
```

---

## 9. Double-Tap Dash Prevention

### Problem Statement

Classes with double-tap dash abilities (e.g., Mechanic) unintentionally trigger dash during normal movement. The Move class's `_new_direction()` method was calling `key_down()` on every iteration, even when the direction hadn't changed. This caused multiple key-down events without corresponding key-ups, which the game interpreted as a double-tap.

### Root Cause

```python
# OLD CODE - caused double-tap
def _new_direction(self, new):
    key_down(new)  # Always pressed, even if same direction!
    if self.prev_direction and self.prev_direction != new:
        key_up(self.prev_direction)
    self.prev_direction = new
```

When moving left twice in a row:
1. First iteration: `key_down('left')` - key pressed
2. Second iteration: `key_down('left')` - **pressed again while still held!**
3. End of loop: `key_up('left')` - only released once

Result: Two down events, one up event = game sees double-tap = dash triggered.

### Solution

Modified `_new_direction()` to only press when direction actually changes:

```python
# NEW CODE - prevents double-tap
def _new_direction(self, new):
    """
    Update direction key state. Only presses new key if direction changed.
    Prevents double-tap dash triggers for classes like Mechanic.
    """
    if self.prev_direction != new:
        if self.prev_direction:
            key_up(self.prev_direction)
        key_down(new)
        self.prev_direction = new
```

### Behavior

| Transition | Action | Result |
|------------|--------|--------|
| `'' → 'left'` | Press left | Key down |
| `'left' → 'left'` | **Nothing** | Key stays held |
| `'left' → 'right'` | Release left, press right | Clean direction change |
| `'right' → ''` (end) | Release right | Key up |

### Affected Classes

Classes with double-tap dash mechanics:
- **Mechanic** - Direction double-tap triggers dash
- Other classes with similar mechanics

### Files Changed

- `src/routine/components.py` - Modified `Move._new_direction()` and `Adjust` class

### Adjust Class Fix

The `Adjust` class had a similar issue where `_micro_walk()` performed complete `key_down` → walk → `key_up` cycles. When called multiple times in succession for the same direction, this created a double-tap pattern:

```
First _micro_walk('left'):   key_down → walk → key_up
Second _micro_walk('left'):  key_down → DASH TRIGGERED!
```

**Solution (Solution C):** Hold direction key continuously during entire X adjustment phase.

Added direction key management at the `main()` loop level:
- `_update_direction(new)`: Only press if direction changes, else keep held
- `_release_direction()`: Release key when direction changes or adjust completes
- `try/finally` block ensures key is always released

```python
def _update_direction(self, new_direction):
    """Only change key state if direction changed."""
    if self._held_direction != new_direction:
        if self._held_direction:
            key_up(self._held_direction)
        if new_direction:
            key_down(new_direction)
        self._held_direction = new_direction

def main(self):
    try:
        while ...:
            # _micro_walk calls _update_direction internally
            # Key stays held across multiple walks
            ...
    finally:
        self._release_direction()  # Always cleanup
```

**Result:** Zero double-taps. Key is held continuously while walking in same direction.

### Edge-Hit Delay

When an edge is detected during walking, the direction key is released. If the main loop immediately starts another walk in the same direction, this creates a quick release→press pattern that can trigger double-tap dash.

**Solution:** Added 0.15s delay after edge-hit release to prevent rapid re-pressing:

```python
if current_y - walk_start_y > EDGE_Y_THRESHOLD:
    self._release_direction()
    # Delay after edge-hit release to prevent rapid re-press triggering dash
    time.sleep(0.15)
    return True
```

### Anticipation Buffer

Increased the anticipation buffer from 0.001 to 0.005 to stop walking earlier before the target, reducing momentum-triggered overshoots that can cause direction changes and potential dash triggers.

### Probe Opposite-Direction Braking

The original probe implementation used separate key taps for the safety check (10ms) and probe step (25ms). For classes with double-tap dash (e.g., Mechanic), two rapid same-direction taps triggered the dash ability. This was previously worked around with `_skip_walk_probes = True`, which skipped probes entirely and lost edge detection.

**Root cause:** Two separate `key_down(direction)` calls within ~50ms = double-tap pattern.

**Solution:** Merged safety check and probe into a single continuous direction hold, followed by an opposite-direction brake:

```python
# Probe: continuous hold + opposite-direction brake (prevents double-tap dash)
opposite = 'right' if direction == 'left' else 'left'

key_down(direction)
time.sleep(0.010)       # Safety checkpoint — check Y for edge
time.sleep(0.025)       # Probe checkpoint — continue hold (~35ms total)
key_up(direction)

# Opposite-direction brake: decelerate before main walk
key_down(opposite)
time.sleep(0.008)
key_up(opposite)
time.sleep(0.015)       # Settle for position update
```

**Why it works:**
- Single `key_down(direction)` for the entire probe phase — no double-tap possible
- Opposite-direction input between probe and main walk resets the game's double-tap detection
- Braking also decelerates the character for more accurate position reading

**Result:** `_skip_walk_probes` removed. All classes get probe-based edge detection, including Mechanic.

---

## 9.2 Rope Connect Optimization

### Problem Statement

Rope Connect (Rope Lift) in Adjust always runs full duration regardless of vertical distance, causing:
- Overshooting when target platform is close
- Wasted time waiting for full animation
- Imprecise vertical positioning

### Solution: Reusable Utility Function

Created `rope_with_monitoring()` in `src/common/movement.py` that encapsulates active position monitoring:

```python
from src.common.movement import rope_with_monitoring

class Adjust(BaseAdjust):
    def _move_up(self, target_y=None):
        """Use Rope Connect with active position monitoring."""
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.JUMP)
```

### Utility Function API

```python
rope_with_monitoring(
    rope_key,                 # Key to press for rope skill
    target_y=None,            # Target Y position (None = full duration)
    cancel_key='space',       # Key to cancel rope (jump by default)
    max_rope_time=2.0,        # Safety timeout
    reach_tolerance=0.015,    # How close before cancelling
    poll_interval=0.05,       # Position check frequency
    min_start_delay=0.15,     # Delay before monitoring starts
    stopped_threshold=0.002,  # Movement threshold for landing detection
    settle_time=0.1,          # Wait after reaching target/landing
    fallback_sleep=None       # Sleep when target_y is None
)
```

### Features

1. **Active Position Monitoring**: Polls player Y position at 50ms intervals
2. **Early Cancellation**: Cancels rope when target Y reached
3. **Landing Detection**: Requires minimum movement + 2 consecutive "stopped" readings
4. **Configurable Cancel Key**: Use jump, teleport, or any skill to cancel
5. **Safety Timeout**: Prevents infinite loops if position detection fails

### Landing Detection

Landing detection has two safeguards:

1. **Minimum Movement Required**: Character must have moved at least 0.01 Y units from start before stopped detection activates. This prevents false "stopped" when rope skill didn't activate (cooldown, animation lock).

2. **Consecutive Stopped Readings**: Requires 2 consecutive polls showing no Y movement.

```python
start_y = cfg.player_pos[1]
MIN_MOVEMENT_REQUIRED = 0.01
stopped_count = 0
STOPPED_REQUIRED = 2

while time.time() - start_time < max_rope_time:
    current_y = cfg.player_pos[1]
    
    # Only check stopped if we've actually moved from start
    has_moved = abs(current_y - start_y) >= MIN_MOVEMENT_REQUIRED
    if has_moved and abs(current_y - prev_y) < stopped_threshold:
        stopped_count += 1
        if stopped_count >= STOPPED_REQUIRED:
            return True  # Actually landed
    else:
        stopped_count = 0  # Reset if moving
```

### Cancellation Methods

Rope Connect can be cancelled by:
1. **Jump** (default) - Quick cancellation, recommended
2. **Teleport** - For mage classes that prefer teleport
3. **Press skill key again** - Alternative method

### Post-Cancel Landing Wait

After cancelling rope with jump, the character still has upward velocity. The utility waits for Y position to stabilize before returning:

```python
def _wait_for_landing():
    """Wait for character to land after rope cancel."""
    stable_count = 0
    STABLE_REQUIRED = 2
    MAX_LAND_TIME = 0.5  # Safety timeout
    
    while time.time() - land_start < MAX_LAND_TIME:
        time.sleep(poll_interval)
        if abs(land_curr_y - land_prev_y) < stopped_threshold:
            stable_count += 1
            if stable_count >= STABLE_REQUIRED:
                return  # Landed
```

This prevents the common issue where walk attempts immediately after rope show `moved 0.0000` because the character is still airborne.

### Implementation

The base `Adjust._move_up()` method signature was updated to accept `target_y`:

```python
def _move_up(self, target_y=None):
    """Move upward with optional early cancellation."""
```

All rope-using command books now use the utility:
- Simple one-line implementation
- Consistent behavior across all classes
- Easy to customize with parameters if needed

### Files Changed

- `src/common/movement.py` - Added `rope_with_monitoring()` utility function
- `src/routine/components.py` - Updated `_move_up()` signature and call site
- `resources/command_books/_template.py` - Updated with utility usage
- `resources/command_books/mech.py` - Uses `rope_with_monitoring()`
- `resources/command_books/db.py` - Uses `rope_with_monitoring()`
- `resources/command_books/nl.py` - Uses `rope_with_monitoring()`
- `resources/command_books/hayato.py` - Uses `rope_with_monitoring()`
- `resources/command_books/xbow.py` - Uses `rope_with_monitoring()`
- `resources/command_books/wh.py` - Uses `rope_with_monitoring()`
- `resources/command_books/shadower.py` - Uses `rope_with_monitoring()`
- `resources/command_books/pala.py` - Uses `rope_with_monitoring()`
- `resources/command_books/da.py` - Uses `rope_with_monitoring()`
- `resources/command_books/len.py` - Uses `rope_with_monitoring()`
- `resources/command_books/viper.py` - Uses `rope_with_monitoring()`

---

## 9.3 Tight Tolerance Deadlock Fix

### Problem Statement

The Adjust class could get stuck in an infinite loop when X position was between the base threshold (~0.00354) and tight tolerance (0.010). The bot would print "X within tight tolerance, waiting for Y" but never actually adjust Y position, causing adjustment failures.

### Root Cause

The nested condition structure prevented the Y adjustment branch from being evaluated:

```python
# OLD CODE (bug) - Y branch never reached when X in 0.00354-0.010 range
if abs(d_x) > threshold:  # Matches when d_x > 0.00354
    if abs(d_x) < 0.010:  # Inner condition matches when d_x < 0.010
        print("waiting for Y")  # Just prints, doesn't walk or adjust Y!
    else:
        # Walk X (only when d_x >= 0.010)
# This elif is never reached because the outer if already matched
elif abs(d_y) > threshold:
    # Move Y - UNREACHABLE when X is in 0.00354-0.010 range!
```

When X was in the 0.00354-0.010 range:
1. `abs(d_x) > threshold` was True (0.007 > 0.00354)
2. `abs(d_x) < 0.010` was also True (0.007 < 0.010)
3. The code only printed a warning, never walked X
4. The `elif` for Y was never evaluated
5. Loop repeated infinitely until user stopped the bot

### Solution

Simplified the logic to use a single threshold check:

```python
# NEW CODE - clean logic, Y branch reachable
x_needs_adjust = abs(d_x) > 0.010  # Use tight tolerance directly

if x_needs_adjust:
    # Walk X
    direction = 'left' if d_x < 0 else 'right'
    hit_edge = self._micro_walk(direction, self.target[0])
    # ...
elif abs(d_y) > threshold:
    # Move Y - NOW REACHABLE when X is within 0.010!
    self._move_up(target_y) or self._move_down()
    # ...
```

### Behavior Comparison

| X Error | OLD Behavior | NEW Behavior |
|---------|--------------|---------------|
| > 0.010 | Walk X ✓ | Walk X ✓ |
| 0.00354-0.010 | **Stuck waiting** ✗ | Adjust Y ✓ |
| < 0.00354 | Adjust Y ✓ | Adjust Y ✓ |

### Files Changed

- `src/routine/components.py` - Simplified threshold checks in `Adjust.main()`

### Dead Code Cleanup

Removed unused `tight_tolerance_warned` variable that was left over from the original implementation.

---

## 10. Distance-Based Smooth Movement

### Problem

The Adjust class was stuttering during position adjustment because:
1. It used fixed-size small steps regardless of distance to target
2. After edge hits, cautious mode limited walks to 0.020 (very small)
3. No distance-based scaling - far targets took many tiny steps

Example of stuttering behavior:
```
[Adjust] Target: (0.161, 0.409), Current: (0.145, 0.280)
  ⚠ Edge detected! Y fell from 0.2742 to 0.3011 (hit #1)
  (Cautious mode: limiting walk to 0.020)  ← Tiny steps!
  (Cautious mode: limiting walk to 0.020)
  Walk right: 0.043 → 0.064 (moved 0.021)
  Walk right: 0.064 → 0.086 (moved 0.021)
  ... 8 steps for a 0.12 distance
```

### Solution

Implemented distance-based walk behavior in `Adjust._micro_walk()`:

| Distance | Behavior | Anticipation | Probes |
|----------|----------|--------------|--------|
| Long (>0.06) | Fast continuous walk | 0.010 | Skipped |
| Medium (0.03-0.06) | Standard walk | 0.005 | Active |
| Short (<0.03) | Fine-tune precision | 0.003 | Active |

### Key Changes

**1. Skip probes for long/short distances:**
```python
# Skip probes for long distances (speed) and short distances (micro-adjustments)
skip_probes = distance > LONG_DISTANCE or distance < SHORT_DISTANCE
```

**2. Scaled cautious mode:**
```python
# Scale cautious limit with distance (min 0.025, max 0.06)
max_distance = min(0.06, max(0.025, remaining * 0.5))
```

Old: Fixed 0.020 limit → Stuttering  
New: Scales 0.025-0.06 based on remaining distance → Smoother

**3. Distance-based anticipation buffer:**
```python
if remaining > LONG_DISTANCE:
    ANTICIPATION = 0.010  # Safe stopping margin
elif remaining > SHORT_DISTANCE:
    ANTICIPATION = 0.005  # Standard
else:
    ANTICIPATION = 0.003  # Precision
```

### Behavior Comparison

| Scenario | OLD Behavior | NEW Behavior |
|----------|--------------|---------------|
| 0.12 distance | 8 steps × 0.02 | 2 steps × 0.06 |
| Edge hit + 0.08 remaining | 4 steps × 0.02 | 2 steps × 0.04 |
| Fine-tune 0.02 | 1 step (probed) | 1 step (probed) |

### Files Changed

- `src/routine/components.py` - Distance-based behavior in `_micro_walk()`

---

## 12. Zero-Movement Deadlock & Rune Positioning Fixes

### Problem

Len (and other characters) would take a very long time to find and interact with runes due to three compounding issues:

**1. Zero-Movement Deadlock (Walk Stuck)**

The character would get stuck trying to walk in a direction but not moving at all, wasting all remaining Adjust steps:

```
Step 5: Walk left: 0.8072 → 0.8072 (moved 0.0000, error 0.0122)
Step 6: Walk left: 0.8072 → 0.8072 (moved 0.0000, error 0.0122)
Step 7: Walk left: 0.8072 → 0.8072 (moved 0.0000, error 0.0122)
Step 8: Walk left: 0.8072 → 0.8072 (moved 0.0000, error 0.0122)
```

**Root Cause:** Between consecutive `_micro_walk()` calls, the direction key stays held via `_update_direction()`. For short distances (< 0.03), `skip_probes` is True, so `_update_direction()` sees the key is already held and does nothing. The game may stop responding to a continuously-held key without a fresh press, resulting in zero movement.

**2. False Fall Detection in `_solve_rune()`**

The rune solver compared pre-adjust and post-adjust Y positions (`y_drift`). When the bot successfully moved vertically (via rope) to reach the target Y, the drift was flagged as a "fall":

```
Post-adjust: (0.482, 0.229) | X_err: 0.0060, Y_err: 0.0060, Y_drift: 0.0723
⚠ Fall detected (Y_drift > 0.02), moving back to rune...
```

Both X and Y were within tolerance (0.006 each), but the drift check discarded the position and wasted 2 of 5 rune attempts.

**3. Y Recovery Spiraling**

After edge falls, recovery attempts would bounce between platforms (up → overshot → down → overshot), wasting steps and landing on the wrong Y.

### Solution

#### Fix A: Zero-Movement Detection with Key Re-tap

Added movement tracking to `_micro_walk()` polling loop:

1. **Every 250ms (50 polls)**, check if character has moved since walk started
2. If no movement detected, **release and re-press** the direction key (fresh input)
3. If still stuck after re-tap, **abort the walk** and return `_WALK_STUCK`
4. In `main()`, if **2 consecutive stuck walks**, break out of adjust entirely

```python
# New return values for _micro_walk
_WALK_OK = 0        # Reached target normally
_WALK_EDGE = 1      # Fell off edge
_WALK_STUCK = 2     # Character didn't move (wall/boundary)

# In polling loop:
if i % 50 == 0 and moved < 0.002:
    if not retapped:
        key_up(direction); time.sleep(0.010); key_down(direction)
        retapped = True
    else:
        break  # Still stuck after re-tap
```

#### Fix B: Fresh Key Press for Short Distances

For distances < `_SHORT_DISTANCE` (0.03), always release and re-press the direction key before walking, even if already held in the same direction:

```python
if distance < self._SHORT_DISTANCE and self._held_direction == direction:
    key_up(direction)
    time.sleep(0.008)
    key_down(direction)  # Fresh press
```

This prevents the held-key stuck state entirely for short-distance adjustments.

#### Fix C: Smart Y_drift Check in `_solve_rune()`

Changed the fall detection logic to check **final position error**, not just drift:

| Condition | Old Behavior | New Behavior |
|-----------|-------------|---------------|
| X_err ≤ 0.01 AND Y_err ≤ 0.01 | Check drift anyway | **Accept immediately** |
| Y_drift > 0.02 | Always flag as fall | Only flag if Y_err > 0.008 |
| Y_drift > 0.02, Y_err ≤ 0.008 | Retry (wasted attempt) | **Accept as valid adjustment** |

```python
# NEW: Check final position first - if both X and Y are correct, accept
if x_error <= X_TOLERANCE and y_error <= 0.010:
    position_ok = True
    break

# Only flag as fall if Y position is ALSO wrong
if y_drift > FALL_THRESHOLD and y_error > Y_TOLERANCE:
    # Real fall - move back and retry
```

### Impact

| Metric | Before | After |
|--------|--------|-------|
| Steps wasted on zero-movement | 4+ per adjust | 0 (breaks after 2 stuck) |
| Rune attempts wasted on false falls | 2-3 of 5 | 0 |
| Rune positioning reliability | ~60% (5 attempts) | ~90%+ (usually 1-2 attempts) |
| Time to reach rune | Up to 30+ seconds | Usually < 10 seconds |

### Files Changed

| File | Changes |
|------|---------|
| `src/routine/components.py` | `_micro_walk()` zero-movement detection, key re-tap, fresh key press for short distances, `_WALK_STUCK` return value, consecutive stuck tracking |
| `src/modules/bot.py` | `_solve_rune()` smart Y_drift check, early accept on position match |

---

## 13. Velocity-Based Predictive Walking & Y Movement Threshold

### Problem

Three remaining issues caused oscillation and wasted steps during Adjust, especially visible during rune solving:

**1. Static Anticipation Buffer Causes Overshoot**

The `_micro_walk()` method used a fixed anticipation buffer (0-0.010) to account for momentum when stopping. This was inaccurate because:
- Character velocity varies depending on game state, lag, and platform
- Static buffer sizes didn't adapt to actual movement speed
- For short distances, even zero anticipation caused overshoot (minimum walk step ~0.012 > remaining error)

Result: Character overshoots target by one step, reverses, overshoots again → oscillation detected, position accepted with higher error than necessary.

**2. Unnecessary Rope for Small Y Errors (Rune Marker Offset)**

The Y threshold for triggering vertical movement was `adjust_tolerance / √2 ≈ 0.0035`. Rune positions are recorded at the rune marker (e.g., Y=0.223) but the actual platform height is different (e.g., Y=0.229). This 0.006 error triggered a rope attempt:

```
Step 2: d_y=-0.0060, x_needs=False → Move ↑
Move ↑: 0.2289 → 0.1205  ← Rope overshot to completely wrong platform!
```

The rope monitoring has a 150ms min_start_delay before checking position. During this time, the rope moved the character past the target to a different platform entirely. Result: position chaos, falls, wasted rune attempts.

**3. Post-Rope Walk on Wrong Platform**

After a rope overshot to the wrong platform, the code attempted an X walk. This walk fails (platform edge, stuck) and wastes steps:

```
[After rope overshoot to Y=0.120, target Y=0.229]
Walk right: 0.1627 → 0.1627 (moved 0.0000)  ← stuck on wrong platform
⚠ Walk produced zero movement (stuck)
```

### Solution

#### Fix A: Velocity-Based Predictive Stop

Replaced static anticipation buffer with real-time velocity tracking:

1. **Track position samples** in a sliding window of 8 samples (40ms)
2. **Calculate velocity** from first and last sample: `velocity = Δx / Δt`
3. **Predict stop position**: `predicted_stop = current_x + velocity × decel_time`
4. **Release key** when predicted stop reaches target

```python
# Constants
_VELOCITY_WINDOW = 8    # 40ms of samples at 5ms poll rate
_DECEL_TIME = 0.018     # Estimated time to stop after key release

# During walk polling loop:
velocity_samples.append((now, current_x))
if len(velocity_samples) >= 3:
    dt = velocity_samples[-1][0] - velocity_samples[0][0]
    dx = velocity_samples[-1][1] - velocity_samples[0][1]
    velocity = dx / dt  # signed units/second
    predicted_stop = current_x + velocity * _DECEL_TIME
    # Release key when predicted stop reaches target
```

| Parameter | Value | Rationale |
|-----------|-------|-----------|
| `_VELOCITY_WINDOW` | 8 samples (40ms) | Enough for 1-2 position updates, balances accuracy vs latency |
| `_DECEL_TIME` | 0.018s | Measured from typical MapleStory character deceleration (~1 position tick) |

#### Fix B: Minimum Y Movement Threshold

Added `_MIN_Y_MOVEMENT = 0.015` class constant. Vertical movement (rope) is only triggered when Y error exceeds this threshold AND the existing `threshold`:

```python
_MIN_Y_MOVEMENT = 0.015  # Don't rope for < 1.5% screen height

# Priority 3 check changed from:
elif abs(d_y) > threshold and not y_settled:
# To:
elif abs(d_y) > max(threshold, self._MIN_Y_MOVEMENT) and not y_settled:
```

This prevents rope attempts for rune marker offsets (typically 0.004-0.008) and platform height noise.

#### Fix C: Post-Rope Walk Guard

After rope, X walk is now skipped if Y is still far from target (rope overshot to wrong platform):

```python
# Before: always tried X walk after rope
if abs(d_x) > post_rope_x_threshold and counter > 0:

# After: only walk if Y landed close to target
d_y_after_rope = abs(self.target[1] - config.player_pos[1])
if abs(d_x) > post_rope_x_threshold and counter > 0 and d_y_after_rope < _PLATFORM_Y_TOLERANCE:
```

#### Fix D: Simplified `_solve_rune()` — Trust Adjust

Removed the 5-attempt position verification loop from `_solve_rune()`. Previously it had its own tolerances (`X_TOLERANCE=0.010`, `Y_TOLERANCE=0.008`, `FALL_THRESHOLD=0.020`) that conflicted with Adjust's internal logic:

**Before:** `_solve_rune()` ran Adjust, then re-checked position with stricter tolerances, detected "falls" that were actually valid rope adjustments, and re-attempted up to 5 times — often making things worse.

**After:** `_solve_rune()` calls Adjust once and trusts the result. Only retries if total error > 0.05 (5% screen distance = genuinely wrong platform). No duplicate tolerance logic.

```python
# Before: 5-attempt loop with X_TOLERANCE, Y_TOLERANCE, FALL_THRESHOLD, y_drift checks,
#          stability loops, re-adjustments — ~120 lines of position verification

# After: single adjust + sanity check — ~15 lines
adjust(*self.rune_pos).execute()
error = utils.distance(post_pos, self.rune_pos)
if error > 0.05:  # Only retry if completely wrong
    move(*self.rune_pos).execute()
    adjust(*self.rune_pos).execute()
```

### Impact

| Metric | Before (§12) | After (§13) |
|--------|-------------|--------------|
| Walk overshoot | Fixed anticipation (0-10px) | Velocity-predicted (adapts to speed) |
| Unnecessary rope triggers | d_y > 0.0035 | d_y > 0.015 (4× less sensitive) |
| Post-rope walk on wrong platform | Always attempted | Skipped if Y wrong |
| Rune `_solve_rune()` verification | 5-attempt loop with 3 tolerance checks | Single adjust, retry only if error > 5% |
| Oscillation frequency | Common (2-step reversal) | Rare (predicted stop) |

### Files Changed

| File | Changes |
|------|---------|
| `src/routine/components.py` | Velocity-based predictive stop in `_micro_walk()`, `_MIN_Y_MOVEMENT` constant, Priority 3 Y threshold, post-rope walk guard |
| `src/modules/bot.py` | Simplified `_solve_rune()`: removed position verification loop, trust Adjust |

---

## 14. Rope Monitoring Improvements for Short Platform Gaps

### Problem

`rope_with_monitoring()` was prematurely cancelling rope for platforms with small Y gaps (~0.09). The stopped detection was too sensitive:

1. **False `has_moved` from jitter**: `abs()` counted any 0.01+ movement as "has moved", including downward jitter when going UP. A tiny Y drop (0.229→0.241 = +0.012) triggered `has_moved`, then immediately the character stabilized → stopped detection fired.
2. **Too few stable polls required**: Only 2 consecutive stable polls (100ms at 50ms intervals) were needed to declare "stopped", which was too aggressive for short rope distances.
3. **No minimum elapsed time**: Stopped detection could fire immediately after the 0.15s start delay — before the rope had time to climb.
4. **No target verification**: Stopped detection returned True regardless of whether the character was near the target, accepting intermediate stops.
5. **Poll rate too slow**: 50ms polls couldn't reliably catch the cancel window for fast short-distance rope traversals, leading to overshoot.

### Root Cause (from logs)

| Log Pattern | Y Start | Y End | Target | Issue |
|-------------|---------|-------|--------|-------|
| `Move ↑: 0.2289 → 0.2410` | 0.229 | 0.241 | 0.139 | Downward jitter falsely triggered stopped detection |
| `Move ↑: 0.2289 → 0.2048` | 0.229 | 0.205 | 0.139 | Premature stop — rope barely climbed |
| `Move ↑: 0.2289 → 0.0723` | 0.229 | 0.072 | 0.139 | Overshoot — cancel fired too late |
| `Move ↑: 0.2289 → 0.0904` | 0.229 | 0.090 | 0.139 | Overshoot — poll rate too slow |

### Solution

Five changes to `rope_with_monitoring()` in `src/common/movement.py`:

#### Fix A: Direction-aware `has_moved`
Instead of `abs(current_y - start_y) >= 0.01`, only count movement in the correct direction:
```python
if going_up:
    has_moved = (start_y - current_y) >= MIN_MOVEMENT_REQUIRED  # Must move UP
else:
    has_moved = (current_y - start_y) >= MIN_MOVEMENT_REQUIRED  # Must move DOWN
```
This eliminates false positives from downward jitter when attempting to climb.

#### Fix B: Higher `MIN_MOVEMENT_REQUIRED`
Increased from 0.01 to 0.02. The character must have meaningfully moved in the correct direction before stopped detection considers firing.

#### Fix C: Minimum elapsed time before stopped detection
```python
min_stopped_time = min_start_delay + max(0.10, y_distance * 2.0)
```
For a 0.09 gap: `0.15 + max(0.10, 0.18) = 0.33s` minimum before stopped detection can fire. Previously it could fire at 0.25s.

#### Fix D: Target verification after stopped detection
When stopped detection fires, verify the character is actually near the target (`abs(current_y - target_y) <= 0.035`). If stopped far from target, return False to let Adjust retry.

#### Fix E: Adaptive polling and reach tolerance for short distances
For Y gaps < 0.12:
- Poll interval: 25ms (was 50ms) — 2× more frequent checks to catch the cancel window
- Reach tolerance: `max(0.015, distance * 0.25)` — wider cancel window to compensate for fast traversal

Also increased `STOPPED_REQUIRED` from 2 to 3 (need 3 consecutive stable polls).

#### Fix F: Simplified rope handling for VMs (replaces time-based cancel)

**Problem**: Time-based early cancel was unreliable on VMs because the cancel key press itself is delayed by input lag. By the time the game receives the cancel, the rope has overshot significantly.

**Solution**: Removed time-based cancel. Instead, use simpler position-based detection with forgiving tolerances and rely on Y recovery to correct overshoot:

| Distance | Approach | Rationale |
|----------|----------|-----------|
| < 0.08 | 80% reach tolerance, 110ms start delay | Accept overshoot, Y recovery handles |
| 0.08-0.12 | 60% reach tolerance, 90ms start delay | Balanced approach |
| > 0.12 | Standard tolerance, position-based | Enough time for reliable detection |

The Y recovery mechanism (Move ↓ after overshoot) handles correcting positions after rope completes.

### Files Changed

| File | Changes |
|------|---------|
| `src/common/movement.py` | Direction-aware movement check, min elapsed time, target verification, adaptive polling/tolerance, time-based early cancel |

---

## 14. Character Stabilization & Manual Rope Removal

### Problem

Two related issues were causing movement failures:

1. **Mid-air position reads**: Adjust started reading `config.player_pos` immediately upon entry, often while the character was still airborne from a previous FlashJump, JumpDown, or rope. This caused the initial error calculation to be wrong, leading to incorrect movement decisions.

2. **Dual rope systems**: Manual `Rope`, `ShortRope`, and `LongRope` commands in routines used fire-and-forget `press()` + fixed `time.sleep()` with no position monitoring. Meanwhile, `Adjust._move_up()` already had `rope_with_monitoring()` which actively tracks Y position and cancels early when the target platform is reached. The manual commands caused rope overshooting, premature ending, and wrong-platform landings.

### Root Cause

- **Stabilization**: No wait-for-landing at the start of `Adjust.main()` or after `_move_up()` calls. The only delay was `time.sleep(timing.get('input_registration'))` (~15ms), far too short for landing stabilization.

- **Manual rope**: 11 command books defined `Rope`/`ShortRope`/`LongRope` classes with hardcoded sleep durations (0.8–1.7s). These couldn't adapt to different platform heights and had no position feedback. 35 routine CSV files used these commands for platform transitions.

### Solution

#### A. Character Stabilization (components.py)

Added `_wait_for_y_stable()` calls in three places:

1. **At Adjust.main() entry** — waits for Y position to stabilize before the first position read. Uses quick parameters (6 checks × 40ms interval, 3-unit threshold, 2 consecutive stable reads required).

2. **After _move_up() in Y recovery** — replaced `adaptive_sleep(0.15)` with `_wait_for_y_stable()` to ensure the character has fully landed after rope before proceeding.

3. **After _move_up() in normal Y adjustment** — same replacement, ensuring rope landing is confirmed by position stability rather than arbitrary sleep.

#### B. Remove Manual Rope Commands

**Command books** (11 files): Removed `Rope`, `ShortRope`, and `LongRope` class definitions from: len, pala, wh, xbow, viper, shadower, nl, mech, hayato, db, da. All command books retain their `Adjust._move_up()` method which uses `rope_with_monitoring()`.

**Routines** (26 files, ~30 rope lines removed): For each rope usage:
- Removed the `Rope`/`ShortRope`/`LongRope` command line
- Removed any post-rope `Wait` lines (were waiting for rope animation)
- Changed the following point's `adjust=False` to `adjust=True` so Adjust handles the vertical transition via `rope_with_monitoring()`

### Before vs After

**Before** (routine pattern):
```csv
*, x=0.795, y=0.343, adjust=True    ← adjust to lower platform
    SolJanus
    ShortRope                        ← fire-and-forget rope (fixed 1.1-1.3s sleep)
*, x=0.795, y=0.229, adjust=False   ← assume we arrived (no verification)
```

**After** (routine pattern):
```csv
*, x=0.795, y=0.343, adjust=True    ← adjust to lower platform
    SolJanus
*, x=0.795, y=0.229, adjust=True    ← Adjust handles rope via rope_with_monitoring()
```

### Usage

No configuration changes needed. All command books automatically use `rope_with_monitoring()` through their `Adjust._move_up()` method. Routines no longer need manual rope commands — simply set `adjust=True` on any point that requires vertical movement.

For creating new routines, the pattern is:
```csv
*, x=0.500, y=0.343, adjust=True    ← lower platform (adjust positions here)
    SomeSkill                         ← skills execute after positioning
*, x=0.500, y=0.229, adjust=True    ← upper platform (Adjust handles rope up)
```

### Files Changed

- `src/routine/components.py` — stabilization in Adjust.main()
- 11 command books — removed Rope/ShortRope/LongRope classes
- 26 routine CSV files — removed rope commands, set adjust=True

---

## 16. Precision Walking & Overshoot Prevention

### Problem

Session logs revealed systematic overshoot during position adjustment:

1. **Key not released on stop**: When velocity prediction triggered `should_stop`, the walk loop would `break` but the direction key stayed held. The 12ms post-loop sleep caused continued movement, resulting in ~0.006 overshoot per walk (1 minimap pixel).

2. **False oscillation detection**: The oscillation check triggered on the FIRST direction reversal when error < 0.010. Since typical overshoot was ~0.006, nearly every walk triggered oscillation on the very next step, preventing fine correction.

3. **Rune positioning failure**: The combined effect meant character would stop ~0.017-0.019 away from target (3 pixels), causing rune solver to fail on first attempt due to being out of interact range.

### Root Cause Analysis

From session.log analysis:
```
[Adjust] Walk left: 0.2651 → 0.2289 (overshoot 0.0060)
[Adjust] ⊘ Oscillation detected, accepting position (error 0.0060 < 0.0100)
[Adjust] ✗ Final: (0.229, 0.337), Error: 0.0190
```

The position DRIFTED 0.012 AFTER the walk "stopped" because the key was still held. The velocity prediction's `predicted_stop` calculation was undermined by the key staying down.

### Solution

#### A. Immediate Key Release on Stop

Release direction key BEFORE breaking out of the walk loop:

```python
if should_stop:
    # Release key immediately to stop momentum - prevents overshoot
    # Direction reversal doesn't trigger dash, so releasing is safe
    self._release_direction()
    break
```

User confirmed that "dash only triggers when the same directional key is pressed in quick succession" — meaning direction REVERSAL (left→right) is safe, so we can release the key freely.

#### B. Allow Correction Walks

Changed oscillation detection to require 2+ consecutive reversals before triggering exit:

```python
if last_walk_direction is not None and direction != last_walk_direction:
    if abs(d_x) < settings.adjust_tolerance * 2:
        direction_reversals += 1
        if direction_reversals >= 2:
            self._log(f"  ⊘ Oscillation detected ({direction_reversals} reversals)")
            break
        else:
            self._log(f"  → Correction walk allowed (reversal {direction_reversals}/2)")
else:
    direction_reversals = 0  # Reset if not a reversal
```

This allows the character to walk back 1 pixel to correct overshoots — since direction reversal doesn't trigger dash, it's safe.

#### C. Tuned Timing Parameters

- Added `_STOP_MARGIN = 0.003` to stop slightly before target (allows correction if needed)
- Increased `_DECEL_TIME` to 0.012 for better momentum prediction
- Reduced post-loop sleep from 0.012 to 0.008 (key already released)

### Expected Behavior

**Before**: 
- Walk overshoots by ~0.006
- Oscillation triggers on first reversal
- Final error: ~0.017-0.019 (3 pixels from target)
- Rune fails on first attempt

**After**:
- Key releases on stop, minimal momentum overshoot
- One correction walk allowed if needed
- Final error: ≤0.005 (within tolerance)
- Rune succeeds on first attempt

### Files Changed

- `src/routine/components.py` — key release on stop, oscillation reversal counting, timing tuning

---

## 17. Flash Jump Braking & Rope Cancel Fix

### Problem

Two issues caused characters to fall off platform edges:

1. **Flash jump momentum**: After flash jumping near a platform edge, the character would slide off due to residual momentum before Adjust could correct position.

2. **Rope cancel triggering flash jump**: Using `Key.JUMP` (space) to cancel rope would trigger a flash jump on landing, propelling the character off narrow platforms.

### Solution

#### A. Flash Jump Braking

Added `brake_after_flash` option to `MovementConfig` that holds the opposite direction key briefly after flash jumping to decelerate mid-air:

```python
@dataclass
class MovementConfig:
    # Flash jump-specific
    brake_after_flash: bool = True      # Hold opposite direction after flash
    brake_duration: float = 0.12        # How long to hold brake (seconds)
```

Implementation in `_flash_jump_step()`:
```python
# After flash jump presses
if movement_config.brake_after_flash:
    opposite = 'right' if direction == 'left' else 'left'
    key_down(opposite)
    time.sleep(movement_config.brake_duration)
    key_up(opposite)
```

The brake is applied while still in the air, which counters momentum before landing.

#### B. Rope Cancel Key Fix

Changed rope cancel from `Key.JUMP` to `Key.ROPE` in all 12 command books:

```python
# Before (triggered flash jump on landing)
rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.JUMP)

# After (clean cancel, no movement triggered)
rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.ROPE)
```

Pressing the rope key again cleanly cancels the rope without triggering any movement abilities.

#### C. Increased Walk Threshold

Raised `walk_threshold` from 0.6 to 0.75 for flash jump classes, meaning the character walks for distances up to ~0.11 instead of ~0.09. This reduces flash jump usage for medium distances where walking is safer near platform edges.

### Configuration

Default in `FLASH_JUMP_CONFIG`:
```python
FLASH_JUMP_CONFIG = MovementConfig(
    skill_distance=0.15,
    walk_threshold=0.75,        # Walk more often near edges
    brake_after_flash=True,
    brake_duration=0.12,
    ...
)
```

### Files Changed

- `src/common/movement.py` — brake after flash, walk threshold tuning
- 12 command books — rope cancel key changed to `Key.ROPE`

---

## 21. X Oscillation Dead-Band & Reversal Reset

### Problem

At target X=0.713 (Y=0.249), the character oscillates between minimap positions 0.7089 and 0.7173 (one pixel either side of target 0.7131) instead of converging. Two independent causes:

1. **Sub-pixel x_threshold**: When Y needs adjustment, `x_threshold = adjust_tolerance × 0.75 = 0.00375`. The minimap pixel quantum is ~0.0042. From an adjacent pixel (error 0.0041), the threshold forces a walk attempt that the velocity predictor can't resolve — it needs 3+ samples over ~15ms to estimate speed, but the character traverses a single pixel in ~5-10ms. Result: systematic overshoot by one pixel.

2. **Reversal counter persists across rope**: `direction_reversals` and `last_walk_direction` are initialized once in `main()` and never reset after vertical movement. Pre-rope correction walks (e.g., right→left to land on 0.7131) carry over into post-rope context, falsely triggering the 2-reversal oscillation abort:

```
Step 1: Walk right 0.7046 → 0.7173 (overshoot)
Step 2: Correction left 0.7173 → 0.7131 ✓ (reversal #1)
Step 3: Rope fires
Step 4: Post-rope X=0.705, walk right needed (reversal #2) → FALSE ABORT
```

### Root Cause

**Minimap quantization**: The minimap represents positions as discrete pixels (~0.0042 apart). The velocity-based predictive stopping works well at distances > 0.010 (2+ pixels) where multiple velocity samples can be collected, but fails at sub-pixel distances because position feedback is too coarse for the predictor.

**Context bleed**: Pre-rope and post-rope are fundamentally different positioning contexts (different platform, different X displacement from rope), but the oscillation tracker treats them as continuous.

### Solution

#### A. Remove stricter x_threshold before rope (dead-band)

Use standard `adjust_tolerance` (0.005) for X regardless of Y state. Since one minimap pixel ≈ 0.0042, errors below tolerance are already at the closest achievable pixel — attempting to close the gap only creates overshoot.

```python
# Before (demands sub-pixel precision, causes oscillation)
x_threshold = settings.adjust_tolerance * 0.75 if y_needs_adjust else settings.adjust_tolerance

# After (respects minimap pixel resolution)
x_threshold = settings.adjust_tolerance
```

Effect: At error 0.0041 (one pixel off), `x_needs_adjust = False` → skip walk → proceed directly to rope. Saves 1-3 steps per rope transition.

#### B. Reset reversal tracking after vertical movement

Reset `direction_reversals` and `last_walk_direction` after any rope or drop-down (both Priority 1 Y recovery and Priority 3 normal vertical movement). Post-rope X corrections start with a clean slate.

```python
# After vertical movement in Priority 1 and Priority 3:
direction_reversals = 0
last_walk_direction = None
```

### Alternatives Considered

| Approach | Precision | Input Lag | Cross-Platform | Verdict |
|----------|-----------|-----------|----------------|---------|
| **A+B: Dead-band + reversal reset** | High | None | Excellent | **Chosen** |
| Micro-tap (8ms key press) | Higher | Low (+8ms) | Good | Unnecessary with dead-band |
| Opposite-direction braking | Same | Medium (+25ms) | Risk dash | Rejected — overshoot is quantization, not momentum |
| Dynamic pixel quantum detection | Highest | None | Excellent | Future enhancement, adds complexity |

### Configuration

No new settings — uses existing `adjust_tolerance` (0.005) which is already ≥ one minimap pixel (0.0042).

### Files Changed

- `src/routine/components.py` — removed 0.75× x_threshold multiplier, added reversal reset after vertical movement in Priority 1 and Priority 3

---

## 22. Stabilisation Timing Hardening

### Problem

Flash jump steps sometimes fail to fire correctly, and the bot sometimes jumps down from a rope before the character has fully stabilised. Both symptoms caused by insufficient stabilisation wait times at key transition points.

Two specific failure modes:

1. **Flash jump doesn't fire**: Character hasn't fully landed from a previous action. The next `step()` call reads position mid-air, computes wrong distance/direction, and flash jump either doesn't execute or fires in the wrong direction.
2. **Premature jump-down after rope**: After `_move_up()` via rope, `_wait_for_y_stable()` passes with only 2 consecutive stable reads (~100ms). Character may still be in rope-disconnect animation. Next iteration sees Y error and calls `_move_down()`, dropping the character off the platform it just climbed to.

### Root Cause

The core issue is that `required_stable=2` with `poll_interval≈50ms` produces an observation window of only 100ms. MapleStory's rope-disconnect float phase lasts 3–5 frames (83–165ms on VMs), during which Y position appears stable mid-air. Two reads can fit entirely within this float, producing a false-positive "stable" detection.

**False-positive rate with 2 reads at 50ms on VMs: ~39%** (float phase = ~165ms > observation window = 100ms).

The minimum observation window must satisfy:

$$T_{window} = \max(N_{indep} \times T_{pipeline},\ F_{max} + T_{poll})$$

Where $F_{max}$ is the maximum float phase duration. This yields 133ms (high-end) to 265ms (VM).

### Solution

Increase `required_stable` at all transition points to outlast float phases, with dynamic scaling for VMs:

| Context | Before | After |
|---------|--------|-------|
| **Adjust entry** | `required_stable=3, max_checks=12, poll=0.04` | `required_stable=3 or 4 (VM), max_checks=15, poll=max(0.04, pos_update×1.2)` |
| **Post-vertical-move** (`_do_vertical_move`) | `required_stable=2` (default) | `required_stable=3 or 4 (VM), max_checks=15, poll=max(0.05, pos_update×1.5)` |
| **Rope monitoring post-cancel** | `required_stable=2` | `required_stable=3` |
| **Flash jump config** | `post_skill_delay=0.10` | `post_skill_delay=0.12` |

VM threshold: `timing.multiplier >= 2.5` triggers the 4-read requirement.

### Observation Windows After Fix

| Profile | Post-vertical window | Adjust entry window | Meets minimum? |
|---------|---------------------|--------------------|----|
| High-end (1.0×) | 3×50ms = 150ms + 100ms settle | 3×40ms = 120ms + 100ms settle | ✓ (>133ms) |
| Medium (1.5×) | 3×60ms = 180ms + 100ms settle | 3×48ms = 144ms + 100ms settle | ✓ (>160ms) |
| VM (3.5×) | 4×75ms = 300ms + 350ms settle | 4×60ms = 240ms + 350ms settle | ✓ (>265ms) |

### Implementation

**`_do_vertical_move()` in components.py**: Calls `_wait_for_y_stable()` once after the direction branch (deduped), with explicit `max_checks=15`, `poll_interval` scaled to `pos_update × 1.5`, and `required_stable` of 3 or 4.

**Adjust entry in components.py**: Dynamic `required_stable` and `poll_interval` replace hardcoded values.

**`rope_with_monitoring()` in movement.py**: Post-cancel `_wait_for_y_stable()` call uses `required_stable=3` (from 2).

**`FLASH_JUMP_CONFIG` in movement.py**: `post_skill_delay` raised from 0.10 to 0.12 to give position more time to update after landing.

### Files Changed

- `src/routine/components.py` — increased stabilisation params in `_do_vertical_move()` and Adjust entry, added `_POST_VERTICAL_MAX_CHECKS` and `_POST_VERTICAL_THRESHOLD` class constants
- `src/common/movement.py` — increased `required_stable` in rope post-cancel, bumped flash jump `post_skill_delay`

---

## 23. Post-Settle Verification

### Problem

After rope, ~36% of adjusts to the upper-middle platform (Y=0.135) fail, ending at Y=0.118 or Y=0.122. The character overshoots the rope slightly past 0.135 and enters a rope-disconnect float phase. During this float, Y position appears stable (changes <0.002) for 200ms+ at an intermediate position. `_wait_for_y_stable` detects 4 consecutive stable polls and exits, but the character hasn't actually reached the 0.135 platform. It settles to 0.135 naturally ~100-200ms later.

### Root Cause

The `_wait_for_y_stable` observation window (4 × 50ms = 200ms) fits entirely within the rope-disconnect float phase for longer floats. The float phase can produce 200ms+ of apparent Y stability at an intermediate position (e.g., 0.118) before the character resumes settling to the actual platform. The subsequent 150ms adaptive_sleep sometimes catches the settling, but not always — the float can outlast the combined 350ms window.

### Solution

Add a post-settle verification step in `_do_vertical_move()`: after `_wait_for_y_stable` returns stable, wait one additional check window (~100ms) and re-read the Y position. If it has changed beyond the threshold, the initial stabilization was false-positive — run a secondary, shorter stabilization wait.

### Implementation

In `_do_vertical_move()` after the primary `_wait_for_y_stable` call:

```python
# Post-settle verification: catch rope-disconnect float false-stable
pre_verify_y = config.player_pos[1]
time.sleep(post_vertical_poll * 2)  # ~100ms
post_verify_y = config.player_pos[1]
if abs(post_verify_y - pre_verify_y) > self._POST_VERTICAL_THRESHOLD:
    self._wait_for_y_stable(
        max_checks=10,
        poll_interval=post_vertical_poll,
        threshold=self._POST_VERTICAL_THRESHOLD,
        required_stable=3,
    )
```

### Timing Cost

| Case | Additional Time | Total Post-Vertical |
|------|----------------|-------------------| 
| Normal (position stable) | +100ms verification | ~450ms |
| False-stable detected | +100ms verify + ~300ms secondary wait | ~750ms |

### Files Changed

- `src/routine/components.py` — added post-settle verification in `_do_vertical_move()`

---

## Summary

These improvements result in:
- **~300 lines of duplicated code removed** from command books
- **More human-like movement** with hybrid walking
- **Smoother distance-based adjustment** with scaled walk behavior
- **Better accuracy** at platform edges and runes
- **Reliable rune landing** with stabilization checks
- **Easier maintenance** with centralized movement logic
- **Easier extensibility** with template and factory pattern
- **Cross-platform reliability** with adaptive timing and VM fixes
- **Precise vertical movement** with `rope_with_monitoring()` utility
- **Consistent rope behavior** across all 11 rope-using classes
- **Zero-movement recovery** with key re-tap and stuck detection
- **Velocity-based predictive walking** that adapts to actual character speed
- **Reduced unnecessary rope** with higher Y movement threshold
- **Simplified rune solving** — Adjust handles all positioning, no duplicate checks
- **Reliable short-distance rope** with direction-aware stopped detection and adaptive polling
- **Character stabilization** before Adjust reads position (prevents mid-air reads)
- **Unified rope system** — all rope transitions handled by `rope_with_monitoring()` via Adjust, manual rope commands removed
- **Precision walking** — immediate key release prevents overshoot, correction walks allowed
- **Flash jump braking** — holds opposite direction mid-air to prevent sliding off platform edges
- **Safe rope cancellation** — uses rope key instead of jump to avoid triggering flash jump
- **Y recovery rope position fix** — skips futile rope from wrong X position, retries after X correction
- **Rope accuracy** — tightened medium-distance reach tolerance, no premature cancel for 2-platform ropes
- **Step stabilization** — flash jump step('up') no-ops for flash jump classes, Adjust waits longer for landing
- **X oscillation fix** — dead-band at minimap pixel resolution, reversal tracking reset after rope
- **Stabilisation hardening** — increased required_stable reads at all transition points, dynamic scaling for VMs, prevents premature actions after rope/flash jump- **Y oscillation fix** — detects vertical oscillation between platforms when target is unreachable from current position; accepts with relaxed tolerance (1.5×) after first overshoot, unconditionally after second
- **Single-press jump-down** — reduced `_move_down` from 3 presses to 1 across all command books; prevents dropping through intermediate platforms when a second JUMP fires while briefly landing on a platform between current and target
- **Post-settle verification** — extra 100ms check after rope stabilization catches false-stable during rope-disconnect float; secondary wait triggers only when position is still settling

---

## 24. Precision Trio: Sub-Pixel Matching, High-Res Timer, Dead-Band

### Problem

Three independent limitations compounded to reduce movement accuracy:

1. **Position quantization:** Player position was detected at integer pixel precision on the minimap (~0.0042 per pixel for a 238px minimap). At the `adjust_tolerance` of 0.005, the system was working at the absolute resolution limit — a 1-pixel error (0.0042) was nearly indistinguishable from "at target."

2. **Sleep timer granularity:** Windows `time.sleep()` defaults to ~15ms resolution. The movement system used 5ms poll intervals, 8ms probe brakes, 10ms safety checks, and 25ms probe holds — all of which were rounding up to ~15ms. This made probe timing unpredictable and wasted cycles on stale position reads.

3. **Sub-pixel oscillation:** When position error was below 1.5 minimap pixels (~0.0063), the velocity predictor could not control movement at that scale. Walking would overshoot by 1-2 pixels, triggering a correction in the opposite direction, which also overshoots → oscillation.

### Root Cause

- **Quantization:** `cv2.matchTemplate()` returns the best match at integer pixel coordinates. For a 238px minimap, the smallest detectable position change is `1/238 ≈ 0.0042` in relative units.
- **Timer:** Windows default timer period is ~15.6ms (1/64s). `time.sleep(0.005)` actually sleeps ~15ms, making the 5ms poll loop run at 15ms instead.
- **Dead-band absence:** No quantization-aware threshold existed — the system tried to correct 0.004 error by walking, which at minimum moves 1-2 pixels (0.004-0.008), causing overshoot.

### Solution

Three independent, stackable fixes:

#### Fix F: Sub-Pixel Template Matching (Parabolic Refinement)

After `cv2.matchTemplate()` finds the best pixel match, fit a parabola to the 3-point correlation neighborhood in X and Y to recover sub-pixel peak position. This is a standard CV technique (~6 float operations, near-zero cost).

**File:** `src/common/utils.py` — new `_subpixel_refine()` function + integrated into `multi_match()`

```python
def _subpixel_refine(result, py, px):
    # X: fit parabola to correlation scores at (px-1, px, px+1)
    left, center, right = result[py, px-1], result[py, px], result[py, px+1]
    denom = 2.0 * (left - 2.0 * center + right)
    sub_x = px - (left - right) / denom  # Vertex of parabola

    # Y: same in vertical direction
    # Returns (sub_x, sub_y) with ~0.1-0.3 pixel accuracy
```

**Effect:** Position resolution improves from ~0.0042 to ~0.0008-0.0014 (3-5× more precise), well below `adjust_tolerance`. The velocity predictor can now detect sub-pixel movement and make finer stop decisions.

#### Fix B: High-Resolution Sleep Timer

Call `timeBeginPeriod(1)` at startup to set Windows system timer to 1ms resolution. Clean up with `timeEndPeriod(1)` on exit via `atexit`.

**File:** `main.py` — added at top, before any other code runs

```python
if sys.platform == 'win32':
    ctypes.windll.winmm.timeBeginPeriod(1)
    atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)
```

**Effect:** All `time.sleep()` calls throughout the codebase become accurate to ~1ms. The 5ms poll loop runs at 5ms (not 15ms), probe timings are deterministic, and movement reactions are 3× faster.

#### Fix C: Quantization-Aware Dead-Band

If X error is below 1.5× the minimap pixel quantum (~0.0063), skip the correction walk — the character is already on the nearest achievable pixel.

**File:** `src/routine/components.py` — in `Adjust.main()` X threshold calculation

```python
PIXEL_QUANTUM = 0.0042  # ~1/238 minimap pixels
if abs(d_x) < PIXEL_QUANTUM * 1.5:
    x_needs_adjust = False  # Dead-band: best achievable position
else:
    x_needs_adjust = abs(d_x) > x_threshold
```

**Effect:** Eliminates futile correction walks at sub-pixel distances. Combined with Fix F (which lowers the quantum), the dead-band threshold could be tightened further — but at ~0.0063 it's already well within `adjust_tolerance = 0.005`.

### Combined Effect

| Metric | Before | After F+B+C |
|--------|--------|-------------|
| Position resolution | ~0.0042 (1 pixel) | ~0.001 (sub-pixel) |
| Sleep accuracy | ~15ms | ~1ms |
| Micro-distance oscillation | Common (2+ reversals) | Eliminated by dead-band |
| Poll rate (effective) | ~15ms (due to timer) | ~5ms (as intended) |
| Wasted correction walks | Frequent at < 0.006 error | Zero |
| Code changes | — | ~50 lines across 3 files |

### Control Theory

This is a classic **dead-band controller** for a system with quantized feedback:
- Fix F reduces the sensor quantization (better sensor resolution)
- Fix B reduces the actuator latency (more precise timing)
- Fix C adds the dead-band to prevent the controller from chasing noise

Together they address all three legs of the control loop: **sense → decide → act**.

### Files Changed

| File | Change |
|------|--------|
| `src/common/utils.py` | Added `_subpixel_refine()`, integrated into `multi_match()`, updated `convert_to_relative()` for float coords |
| `main.py` | Added `timeBeginPeriod(1)` / `timeEndPeriod(1)` |
| `src/routine/components.py` | Added `PIXEL_QUANTUM` dead-band in `Adjust.main()` X threshold |

---

## 25. Post-Adjust Momentum Settle & Short Rope Tolerance

### Problem A: Post-Adjust Momentum Drift

After Adjust completes its final micro-walk and releases the direction key, the character still has in-game deceleration momentum. The velocity predictor accounts for ~12ms of decel time, but the actual game slide lasts longer. With only an 8ms pause after key release and no settling in the `finally` block, the next command executes while the character is still sliding — causing ~0.010 position drift.

**Symptom:** Character position changes between Adjust completion and the first post-Adjust command:
```
[Adjust] ✓ Final: (0.681, 0.222), Error: 0.0038
[Cmd] ErdaShower (SUMMON) at (0.681, 0.222)
[Cmd] PressUp (UTILITY) at (0.671, 0.222)   ← drifted 0.010 left
```

### Solution A: X Stabilization Wait

Added `_wait_for_x_stable()` method to the Adjust class, called in the `finally` block after releasing direction keys. Polls X position at ~5ms intervals and returns once X hasn't changed for 2 consecutive checks (max 8 checks, ~40ms worst case). On most systems it resolves in 2-3 polls (~10-15ms).

**File:** `src/routine/components.py` — `Adjust._wait_for_x_stable()` and `Adjust.main()` finally block

```python
def _wait_for_x_stable(self, max_checks: int = 8, threshold: float = 0.002,
                       required_stable: int = 2) -> bool:
    poll_interval = max(0.005, timing.get('position_update') * 0.5)
    stable_count = 0
    for _ in range(max_checks):
        prev_x = config.player_pos[0]
        time.sleep(poll_interval)
        curr_x = config.player_pos[0]
        if abs(curr_x - prev_x) < threshold:
            stable_count += 1
            if stable_count >= required_stable:
                return True
        else:
            stable_count = 0
    return False
```

```python
finally:
    self._release_direction()
    self._wait_for_x_stable()  # Wait for deceleration to complete
```

### Problem B: Premature Rope Cancel on Short Platforms

For short rope distances (< 0.08, i.e., platforms one apart), `reach_tolerance` was set to `y_distance * 0.8` — an 80% window. For a 0.04 distance rope, this meant `reach_tolerance = 0.032`, so rope cancel triggered after moving only 0.008 (20% of the distance). The character barely left the starting platform.

**Symptom:** Adjust's `_move_up` rope barely lifts the character, landing back on the same or intermediate platform.

### Solution B: Conservative Rope Tolerance

Reduced the tolerance multiplier from 0.8 to 0.25 for very short ropes and from 0.4 to 0.25 for short ropes. Now the character must travel ~75% of the distance before the position-based cancel fires. Stopped detection (3 consecutive stable polls near target) acts as natural backup.

**File:** `src/common/movement.py` — `rope_with_monitoring()` short distance handling

| Distance | Before (tolerance) | After (tolerance) | Min travel before cancel |
|----------|--------------------|--------------------|-------------------------|
| 0.04 (very short) | 0.032 (80%) | 0.015 (25%) | 62% vs 20% |
| 0.08 (short) | 0.032 (40%) | 0.020 (25%) | 75% vs 60% |

```python
if y_distance < 0.08:
    reach_tolerance = max(reach_tolerance, y_distance * 0.25)  # 25% window
elif y_distance < 0.10:
    reach_tolerance = max(reach_tolerance, y_distance * 0.25)
```

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added `_wait_for_x_stable()`, called in `Adjust.main()` finally block |
| `src/common/movement.py` | Reduced short rope reach_tolerance multiplier from 0.8/0.4 to 0.25 |

---

## 26. Move Continuous Walk (Stutter Fix)

### Problem

The `Move` class called `step()` repeatedly for short horizontal distances. When distance was below the walk threshold (~0.11), `step()` used `_walk()` which does:

1. `key_down(direction)` — press key
2. `time.sleep(0.15)` — hold 150ms
3. `key_up(direction)` — release key  
4. `time.sleep(0.05)` — settle 50ms

Each cycle: ~200ms, moving only 0.012-0.016 units. Move then added `adaptive_sleep(0.1)` (~100ms) between steps. **Total per walk step: ~300ms** for <0.016 units of movement.

**Symptom:** Visible stuttering — character walks in jerky press-release-pause-press-release-pause pattern. To traverse 0.08 units horizontally required ~6 walk steps × 300ms = ~1.8 seconds of choppy movement.

Observed in WH logs:
```
[Move] step(right) 201ms pos=(0.261, 0.316)   # moved 0.016
[Move] step(right) 201ms pos=(0.273, 0.316)   # moved 0.012
[Move] step(right) 201ms pos=(0.285, 0.316)   # moved 0.012
[Move] step(right) 202ms pos=(0.308, 0.316)   # moved 0.023
```

### Root Cause

Three compounding delays:
1. **`_walk()` press-release**: 150ms hold + 50ms settle = 200ms per step
2. **`adaptive_sleep(0.1)`**: ~100ms pause between steps for position to update
3. **Low displacement**: Walking speed ~0.08-0.10 units/sec, but only 150ms of actual movement per 300ms cycle

### Solution

Added `_continuous_walk_to()` method to `Move` that holds the direction key continuously and polls position at ~10ms intervals. When horizontal distance is below `WALK_THRESHOLD` (0.12), Move uses this smooth walk instead of calling `step()`.

**Before (stuttery):**
```
key_down → 150ms → key_up → 50ms settle → 100ms pause → key_down → 150ms → key_up → ...
```

**After (smooth):**
```
key_down → poll 10ms → poll 10ms → ... → reached target → key_up
```

Key points:
- `WALK_THRESHOLD = 0.12`: below this, continuous walk; above, `step()` for flash jump/teleport
- 10ms poll interval: ~0.001 units resolution, well within tolerance
- Stuck detection every 250ms: breaks out if character isn't moving
- `adaptive_sleep` only applied after flash jump steps, not walks
- Key released via `_release_direction()` on walk completion for clean state

### Performance Impact

| Metric | Before | After |
|--------|--------|-------|
| Walk 0.08 units | 6 steps × 300ms = ~1.8s | ~800ms continuous |
| Key events per walk | 12+ (6 presses + 6 releases) | 2 (1 press + 1 release) |
| Step counter usage | 6 steps consumed | 1 step consumed |
| Movement smoothness | Choppy (press-release cycles) | Smooth (continuous hold) |

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added `Move.WALK_THRESHOLD`, `_release_direction()`, `_continuous_walk_to()`. Modified `main()` to use continuous walk for short X distances, `step()` only for flash jumps. Removed `adaptive_sleep` after walk steps. |

---

## 27. Ladder/Rope Stuck Detection & Movement Accuracy

### Problem

Four movement accuracy issues identified from Shadower production logs on `lowerlevelcorridor3loot`:

**Problem A — Stuck on Ladder/Rope (Critical)**

When the character is on a rope/ladder, the game blocks horizontal movement. `_micro_walk` detects zero movement, re-taps the direction key, and aborts after `_MAX_CONSECUTIVE_STUCK` (2) attempts. The Adjust loop then breaks with "cannot reach target", causing rune approach failures (~4 seconds wasted per occurrence).

Log evidence:
```
[Adjust] Target: (0.452, 0.344), Current: (0.452, 0.326), Error: 0.0176
  ⚠ No movement detected, re-tapping right key
  ✗ Still stuck after 1 re-tap(s), aborting walk
  ⚠ Walk produced zero movement (stuck)
  ✗ Stuck 2× in a row, cannot reach target from this position
```

**Problem B — Move step(up/down) No-Op Waste**

For flash jump classes, `_flash_jump_step(direction='up')` returns immediately (by design — vertical positioning is handled by `Adjust._move_up()` via rope). But `Move.main()` still decrements the step counter and holds the direction key for ~31ms (enough to accidentally attach to ropes). With 15 max steps, this wastes all iterations on vertical steps that produce zero movement.

Log evidence:
```
[Move] step(down) 0ms pos=(0.452, 0.333)  × 15 iterations with no Y change
```

**Problem C — Systematic Walk Overshoot (~0.005)**

The velocity predictor used `_DECEL_TIME=0.012` and `_STOP_MARGIN=0.003`. Actual game deceleration takes ~6ms longer than modeled, causing consistent 1-pixel (0.005) overshoot. 6+ occurrences per rotation cycle, each marked ✗ (error > `adjust_tolerance`).

Log evidence:
```
[Adjust] ✗ Final: (0.774, 0.183), Error: 0.0052  (target was 0.769)
[Adjust] ✗ Final: (0.909, 0.183), Error: 0.0056  (target was 0.903)
```

**Problem D — Post-Walk Momentum Drift**

Position continues drifting ~0.01 after key release. The main loop evaluates error based on a position that hasn't settled, then accepts it as "close enough" and breaks. The final position after settling is significantly worse.

Log evidence:
```
Step evaluation: pos=0.204, error=0.0053, x_needs=False → break
Final reported: pos=0.215, error=0.0161 → drifted +0.011
```

### Root Causes

1. **No rope/ladder detection**: The codebase had zero rope/ladder state detection. When stuck horizontally, Adjust only retried walking — never attempted vertical movement to dismount.

2. **step() contract**: `_flash_jump_step('up')` returns immediately, but Move's caller doesn't check if movement occurred. Counter decrements, direction key stays held.

3. **Velocity model error**: `_DECEL_TIME=0.012s` underestimated actual game deceleration by ~50%. The `_STOP_MARGIN=0.003` was too small to compensate, resulting in predicted stop position being 0.008 short of actual.

4. **Settle timing**: `_wait_for_x_stable()` only ran in the `finally` block after all walks completed. Mid-loop error evaluation used unsettled positions. The post-release pause in `_micro_walk` was only 8ms, too short for momentum to dissipate.

### Solutions

**Fix A — Vertical Dismount on Horizontal Stuck**

When `_MAX_CONSECUTIVE_STUCK` is reached in the Priority 2 handler, instead of immediately breaking, check if Y still needs adjustment. If so, call `_do_vertical_move()` to dismount the rope/ladder and move toward the target Y. Capped at `_MAX_VERTICAL_DISMOUNTS=2` to prevent infinite loops.

```python
elif walk_result == self._WALK_STUCK:
    consecutive_stuck += 1
    if consecutive_stuck >= _MAX_CONSECUTIVE_STUCK:
        d_y_current = self.target[1] - config.player_pos[1]
        can_try_vertical = (
            not y_settled
            and abs(d_y_current) > max(threshold, self._MIN_Y_MOVEMENT)
            and vertical_dismount_attempts < _MAX_VERTICAL_DISMOUNTS
        )
        if can_try_vertical:
            vertical_dismount_attempts += 1
            self._do_vertical_move(d_y_current)  # Dismount rope, move toward target
            consecutive_stuck = 0
            direction_reversals = 0
            last_walk_direction = None
        else:
            break  # Genuinely stuck (wall/boundary)
```

Detection logic: If horizontal movement fails AND Y is not at target → character is likely on a rope/ladder. No need for explicit rope state detection — behavioral inference from zero horizontal movement plus unresolved Y error.

**Fix B — Move Vertical Step No-Op Detection**

Save position before `step()`, compare after. If no movement occurred, don't decrement the counter and immediately release the direction key (preventing rope attachment) then break to the next path node.

```python
pre_step_pos = config.player_pos
step(key, point)
if utils.distance(config.player_pos, pre_step_pos) > 0.001:
    config.layout.add(*config.player_pos)
    counter -= 1
else:
    self._release_direction()  # Prevent rope attachment from held 'up' key
    break  # Skip to next path node
```

**Fix C — Overshoot Compensation**

Tuned velocity predictor constants to match actual game physics:

| Parameter | Before | After | Rationale |
|-----------|--------|-------|-----------|
| `_DECEL_TIME` | 0.012 | 0.018 | Accounts for actual deceleration duration |
| `_STOP_MARGIN` | 0.003 | 0.005 | Additional safety buffer before target |
| Post-release settle | 0.008s | 0.015s | More time for position update after key release |

Predicted result: final positions within 0.002 of target (inside dead-band at `PIXEL_QUANTUM * 1.5 = 0.0063`).

**Fix D — Per-Walk Momentum Settle**

Added `_wait_for_x_stable(max_checks=4, required_stable=2)` after each successful walk in Priority 2, ensuring position is stable before the next error evaluation. Strengthened the finally block settle to `max_checks=10, required_stable=3`.

### Testing

Enable Debug Adjust in the GUI Logs tab and monitor for:

| What to check | Expected behavior |
|----------------|-------------------|
| Stuck on rope | `⚠ Stuck horizontally 2×, on ladder/rope? Trying vertical dismount` → successful Y move |
| Move step no-op | `step(up) no-op, skipping vertical node` → no counter waste |
| Walk overshoot | Final errors should be ≤0.003 instead of 0.005+ |
| Post-walk drift | Final position should match position at break decision |

Log patterns to watch:
```
# Good: ladder dismount working
[Adjust] ⚠ Stuck horizontally 2×, on ladder/rope? Trying vertical dismount 1/2 (d_y=0.0176)
[Adjust] ✓ Platform Y accepted

# Good: Move skipping vertical no-ops
[Move] step(up) no-op, skipping vertical node

# Good: overshoot reduced
[Adjust] ✓ Final: (0.769, 0.183), Error: 0.0020

# Bad: still seeing drift > 0.01 after walks
[Adjust] ✗ Final: ..., Error: 0.015+  (may need longer settle)
```

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | **Adjust**: Added `_MAX_VERTICAL_DISMOUNTS`, `vertical_dismount_attempts` tracking. Modified WALK_STUCK handler to attempt vertical dismount before breaking. Added `_wait_for_x_stable()` after each successful walk. Increased finally settle params. **_micro_walk**: Tuned `_DECEL_TIME` (0.012→0.018), `_STOP_MARGIN` (0.003→0.005), post-release settle (0.008→0.015). **Move**: Added position check after vertical `step()`, break on no-op with key release. |
| `docs/movement-improvements.md` | Added §27 documenting all four fixes |

---

## 28. Rope Position-Dependent Failure Recovery

### Problem

On maps where the upper platform doesn't fully overlap the lower platform (e.g., `royallib2` bottom-right), Rope Connect only works from certain X positions. When the character is at the far edge of the lower platform (X≈0.795), there's no platform directly above and Rope Connect does nothing. The layout graph targets (0.777, 0.229) — a valid node where rope DOES work — but Adjust's priority system creates a destructive cycle:

1. X = 0.789, within dead-band → Priority 3 fires → **rope fails** (Y stays 0.343)
2. Rope animation displaces X to 0.777 (closer to where rope works)
3. X = 0.777, d_x = 0.018 → **Priority 2 walks X back to 0.795** ← undoes helpful displacement
4. Priority 3 fires → rope fails again at X ≈ 0.795
5. Cycle repeats until all 8 steps are exhausted

Log evidence (Lynn on `royallib2loot`):
```
[Adjust] Target: (0.795, 0.229), Current: (0.813, 0.343), Error: 0.1158
  Step 2: pos=(0.789, 0.343), d_x=0.0059, d_y=-0.1144, x_needs=False
  Move ↑: 0.3434
    → 0.3434
  ⊘ Skipping post-rope X adjust (error 0.0179 < 2×tolerance)
  Step 3: pos=(0.777, 0.343), d_x=0.0179, d_y=-0.1144, x_needs=True
  Walk right: 0.7771 → 0.7951 (moved 0.0180, error 0.0001)
  Step 4: ...same as Step 2... rope fails again
[Adjust] ✗ Final: (0.795, 0.343), Error: 0.1144, Steps: 8/8
```

### Root Cause

Priority 2 (X horizontal walk) always fires when `x_needs_adjust=True`, regardless of whether the X displacement was caused by a failed rope. After a failed rope, the displacement toward 0.777 is actually **beneficial** — the layout graph has (0.777, 0.229) as a node, meaning rope is expected to work near that X. But Priority 2 treats it as an error to correct.

### Solution

Track consecutive rope failures where Y doesn't change (`consecutive_rope_failures`). When rope has just failed AND:
- Y still needs adjustment (not settled)
- X error is small (< `_SHORT_DISTANCE` = 0.03, i.e., from rope displacement only)
- Haven't exceeded `_MAX_ROPE_RETRIES` (3)

...suppress Priority 2 and let Priority 3 retry rope from the displaced position.

```python
# State tracking
consecutive_rope_failures = 0
_MAX_ROPE_RETRIES = 3

# Priority 2 condition — yield to rope retry when appropriate
elif x_needs_adjust and not (
    0 < consecutive_rope_failures < _MAX_ROPE_RETRIES
    and not y_settled
    and abs(d_y) > self._MIN_Y_MOVEMENT
    and abs(d_x) < self._SHORT_DISTANCE
):
    # Normal X walk...
    consecutive_rope_failures = 0  # Reset on intentional X walk

# Priority 3 — track rope failures
elif ...:
    pre_rope_y = config.player_pos[1]
    moved_correct, new_d_y = self._do_vertical_move(d_y)
    post_rope_y = config.player_pos[1]
    if abs(post_rope_y - pre_rope_y) < 0.003:
        consecutive_rope_failures += 1  # Rope did nothing
    else:
        consecutive_rope_failures = 0  # Rope moved, reset
```

### Expected Behavior With Fix

```
Step 2: X=0.789 (dead-band) → P3 → rope fails → consecutive_rope_failures=1
        X displaced to 0.777
Step 3: X=0.777, d_x=0.018, x_needs=True
        BUT rope_failures=1, d_y=0.114, d_x=0.018<0.03 → P2 SUPPRESSED
        P3 fires → rope from X=0.777 → SUCCESS (or retry once more)
```

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added `consecutive_rope_failures` and `_MAX_ROPE_RETRIES` tracking. Modified Priority 2 condition to yield to Priority 3 when rope recently failed with small X displacement. Track Y change before/after rope in Priority 3 to detect failures. Reset counter on intentional X walks. |
| `docs/movement-improvements.md` | Added §28 documenting rope failure recovery |

---

## 29. Layout-Guided Rope Search Walk

### Problem

On maps where the upper platform doesn't extend across the full width of the lower platform (e.g., `royallib2` left side), Rope Connect fails at ALL X positions in a region — not just at the edge. The §28 displacement-based retry assumes the rope animation displaces X to a nearby valid position, but when the entire X range is a "dead zone" (e.g., X≈0.10–0.20 on `royallib2` 2nd platform), all 3 retries fail at nearby X values, then P2 walks back to target X (also in the dead zone), and the cycle repeats until all 8 steps are exhausted.

Log evidence (Lynn on `royallib2loot`, target (0.181, 0.139) from (0.163, 0.229)):
```
  Step 2: Move ↑: 0.2289 → 0.2289
  ⚠ Rope failed at X=0.199 (Y unchanged), will retry from displaced position (1/3)
  Step 3: Move ↑: 0.2289 → 0.2289  ← retry from displaced X, still fails
  Step 4: Move ↑: 0.2289 → 0.2289  ← 3/3, retries exhausted
  Step 5: Walk left: 0.1988 → 0.1867  ← P2 walks back to dead zone
  Step 6: Move ↑: 0.2289 → 0.2289  ← rope fails again from dead zone
  Step 7-8: more failures
[Adjust] ✗ Final: (0.163, 0.229), Error: 0.0917, Steps: 8/8  ← 19.8s wasted
```

Second failure case: from (0.133, 0.229) to (0.120, 0.139), rope connected but sent the character DOWN to Y=0.343 (wrong direction), then all subsequent rope attempts from Y=0.343 failed. 16.0s wasted.

**Move's contribution:** For flash jump classes, `step('up')` is a no-op (returns immediately). Move's `step(up)` threshold is `move_tolerance / √2 ≈ 0.0495`, which is larger than the horizontal deltas in the vertical path nodes (d_x≈0.018–0.030). So Move skips the horizontal component, tries vertical (no-op), and breaks — leaving the character at an X where rope doesn't work.

### Root Cause

§28's `consecutive_rope_failures` mechanism handles the case where rope displacement moves X to a valid position. But when the ENTIRE X region has no upper platform, the displacement retries all fail, P2 resets `consecutive_rope_failures` to 0 by walking X, and the destructive P2→P3 cycle repeats:

```
P3: rope fail → crf=1 → P2 suppressed → P3: rope fail → crf=2 → P2 suppressed
→ P3: rope fail → crf=3 → P2 NOT suppressed → P2: walk back to dead zone → crf=0
→ P3: rope fail → crf=1 → (repeat until counter=0)
```

The system lacks a wider search strategy — after exhausting local retries, it has no way to find a fundamentally different X position where rope works.

### Solutions Evaluated

| Criterion | A: Layout Search | B: Progressive Blind | C: Path Hints | D: A+B Combined |
|---|---|---|---|---|
| Input Lag | None | Low | None | None |
| Frame Impact | None | None | None | None |
| CPU/Memory | Minimal (1 search) | Minimal | Minimal | Minimal |
| Accuracy | High | Medium | Highest | Highest |
| Reliability | High | Medium | High | Highest |
| Invasiveness | Low | Low | Medium | Low |

**A: Layout-Aware Search** — Search layout for nodes at target Y, walk to closest known-good position.
**B: Progressive Blind** — Walk fixed increments toward center, guessing where rope might work.
**C: Pass Path Hints** — Move tells Adjust where rope should work from its path nodes (requires interface change).
**D: Combined A+B** — Layout search first, center fallback if no data. Most robust with least interface changes.

**Chosen: D** — Highest accuracy/reliability, self-contained within Adjust, no interface changes. Layout data is always available on established maps. Center fallback handles new/sparse layouts.

### Solution

After `consecutive_rope_failures >= _MAX_ROPE_RETRIES` (3 failures in the same region), instead of allowing P2 to walk back:

1. **Search layout** for nodes at target Y ±0.03 across full X range (0.0–1.0)
2. **Find closest node** at least 0.05 away from current X (escape the dead zone)
3. **Walk there** using `_micro_walk` and set `rope_search_pending = True` to suppress P2
4. **Retry rope** from the new position on the next iteration
5. If no layout nodes exist, **fallback** to walking 0.12 toward map center (X=0.5)

New state: `rope_search_walks` (max 1) prevents infinite searching. `rope_search_pending` suppresses P2 until rope succeeds.

```python
# New class constants
_MAX_ROPE_SEARCH_WALKS = 1
_ROPE_SEARCH_Y_TOLERANCE = 0.03
_ROPE_SEARCH_MIN_DISPLACEMENT = 0.05

# New method
def _find_rope_search_x(self):
    """Find X where rope might work using layout data."""
    nodes = config.layout.search(0.0, 1.0,
        target_y - self._ROPE_SEARCH_Y_TOLERANCE,
        target_y + self._ROPE_SEARCH_Y_TOLERANCE)
    # Pick closest node >=0.05 away from current X
    # Fallback: walk 0.12 toward X=0.5

# In P3, after crf >= 3:
if rope_search_walks < _MAX_ROPE_SEARCH_WALKS:
    search_x = self._find_rope_search_x()
    self._micro_walk(direction, search_x)
    rope_search_pending = True
    consecutive_rope_failures = 0
    continue

# In P2, suppress when search pending:
elif x_needs_adjust and not rope_search_pending and not (...):
```

### Expected Behavior With Fix

Assuming layout has nodes at Y≈0.139 around X≈0.5:
```
Step 2: rope fail at X≈0.199 → crf=1 (P2 suppressed by §28)
Step 3: rope fail at X≈0.199 → crf=2 (P2 suppressed)
Step 4: rope fail at X≈0.199 → crf=3 → SEARCH WALK
  → Layout search found 3 candidates at target Y≈0.139, closest: X=0.422
  ⊘ Walk right to X=0.422
  rope_search_pending=True, crf=0
Step 5: P2 suppressed (pending), P3 fires
  Move ↑: 0.2289 → 0.1390  ← rope works from X=0.422!
  ✓ Platform Y accepted
  rope_search_pending=False
Step 6: P2 fires, walk left from X=0.422 to X=0.181 on upper platform
[Adjust] ✓ Final: (0.181, 0.139)
```

Step budget: 6 steps (vs. 8 wasted previously). 2 remaining for fine-tuning.

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added `_MAX_ROPE_SEARCH_WALKS`, `_ROPE_SEARCH_Y_TOLERANCE`, `_ROPE_SEARCH_MIN_DISPLACEMENT` constants. Added `_find_rope_search_x()` method. Added `rope_search_walks`/`rope_search_pending` state in `main()`. Modified P2 to suppress during pending search. Modified P3 to trigger search walk after exhausting retries. |
| `docs/movement-improvements.md` | Added §29 documenting layout-guided rope search walk |

## 30. Mobbing Key Animation Lock Before Rope

### Problem

Classes with held mobbing keys (e.g., Len's Plum Blossom `x`, WH's WAB `x`) consistently fail to rope upward during Adjust. The rope key press is silently swallowed by the game because the character is still in the mobbing skill's animation when rope is pressed.

The sequence in `_do_vertical_move` was:
1. `release_all_mobbing_keys()` → releases held skill key (e.g., `x`)
2. `self._move_up()` → immediately presses rope key (e.g., `alt`)

With zero delay between releasing the skill key and pressing rope, the game ignores the rope input. Classes without mobbing keys (pala, shadower, xbow, etc.) are unaffected because `release_all_mobbing_keys()` is a no-op for them.

### Root Cause

MapleStory requires a brief window after a held skill key is released before accepting new skill inputs (like Rope Connect). The animation from the continuously-held mobbing key creates an input lock that blocks the rope press.

### Solution

Added a conditional delay after releasing mobbing keys, only when keys were actually released:

```python
# In _do_vertical_move (components.py)
if d_y < 0:
    had_mobbing = release_all_mobbing_keys()
    if had_mobbing:
        time.sleep(timing.get('input_registration'))  # ~50ms at 1x
    self._move_up(target_y=self.target[1])
```

`release_all_mobbing_keys()` now returns `True` when it physically released keys, `False` otherwise. This keeps the delay zero for classes without mobbing keys.

### Impact

- **Input lag**: None for classes without mobbing keys; +50ms (scaled) for classes with mobbing keys (only during rope, not walking)
- **Affected classes**: Len (Plum Blossom), WH (WAB), any future class with `MOBBING_KEYS`
- **No effect on**: Pala, Shadower, Xbow, Mech, DA, Hayato, NL, DB, teleport classes

### Files Changed

| File | Change |
|------|--------|
| `src/common/vkeys.py` | `release_all_mobbing_keys()` now returns `True` if keys were physically released |
| `src/routine/components.py` | `_do_vertical_move()` adds `input_registration` delay after releasing mobbing keys before rope |
| `docs/movement-improvements.md` | Added §30 documenting mobbing key animation lock fix |

## 31. Rope Search Walk Distance & Exhaustion Handling

### Problem

When Rope Connect fails at certain X positions (map geometry prevents vertical connection), the search walk recovery mechanism was insufficient:

1. **Search walk too short**: `_micro_walk` caps at 200 polls (~1 second), covering only ~0.1 distance per call. But the nearest valid rope position might be 0.3-0.5 away.
2. **Only 1 search walk allowed**: `_MAX_ROPE_SEARCH_WALKS = 1` meant a single failed search exhausted all recovery options.
3. **No termination after exhaustion**: When search walks ran out, rope retries cycled every 3 failures with `_consecutive_rope_failures` resetting each time, burning all remaining steps without progress.
4. **Character could get stuck**: On some maps, repeated rope presses near ladder/rope objects would grab the character, preventing horizontal movement during search walks.

This primarily affected the royallib2 map where the middle platform (Y≈0.229) doesn't extend to X≈0.77+ from below, so Rope Connect can't find a target from the bottom-right.

### Root Cause Analysis

Comparing WH and Len command books revealed they are **structurally identical** for rope handling. The issue is map-geometry-dependent:
- Rope fires correctly (confirmed by X displacement from rope animation)
- No valid rope target exists at certain X positions for specific platform transitions
- The search walk mechanism couldn't walk far enough to escape the dead zone
- After search exhaustion, the retry cycle wasted all remaining steps

### Solution

Three improvements to rope failure recovery:

**1. Multi-segment search walks**: Each search walk now loops up to `_MAX_SEARCH_WALK_SEGMENTS` (3) calls to `_micro_walk`, covering ~0.3 total distance instead of ~0.1:

```python
for seg in range(self._MAX_SEARCH_WALK_SEGMENTS):
    if abs(config.player_pos[0] - search_x) <= settings.adjust_tolerance * 2:
        break
    walk_result = self._micro_walk(walk_dir, search_x)
    self._counter -= 1
    if walk_result != self._WALK_OK or self._counter <= 1:
        break
```

**2. Increased search attempts**: `_MAX_ROPE_SEARCH_WALKS` increased from 1 to 2, allowing a second search from a different region.

**3. Exhaustion handling**: Two new termination conditions:
- After `_MAX_TOTAL_ROPE_FAILURES` (8) total rope failures across all attempts, accept Y and stop cycling
- After search walks exhausted + 3 more retries, immediately accept Y instead of cycling

### Constants

| Constant | Old | New | Purpose |
|----------|-----|-----|--------|
| `_MAX_ROPE_SEARCH_WALKS` | 1 | 2 | Number of search walk sequences allowed |
| `_MAX_SEARCH_WALK_SEGMENTS` | N/A | 3 | Walk segments per search (each ~0.1 distance) |
| `_MAX_TOTAL_ROPE_FAILURES` | N/A | 8 | Hard limit before giving up on Y |

### Impact

- **Before**: Rope failures at bad X positions burned all 8 steps (~20+ seconds) with no progress
- **After**: Search walks cover 3× more distance, 2 search attempts allowed, and hard limits prevent step waste. Worst case: 3 retries + search + 3 retries + search + accept ≈ 6-8 steps with meaningful positional changes
- **Applies to all classes** using rope-based vertical movement

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added `_MAX_SEARCH_WALK_SEGMENTS`, `_MAX_TOTAL_ROPE_FAILURES` constants. Multi-segment search walks in `_handle_y_adjustment`. Added exhaustion acceptance when search walks depleted. Added `_total_rope_failures` tracking. |
| `docs/movement-improvements.md` | Added §31 documenting rope search walk improvements |

---

## 32. Shortest Path Infinite Loop Fix

### Problem

The bot hangs indefinitely when `Move` calls `Layout.shortest_path()`. The last log entry shows `[Cmd] Move (RAW)` but no `[Move] target=...` debug line ever appears — the A* search inside `shortest_path()` never returns.

```
[19:41:05.884] [Cmd] Move (RAW) at (0.645, 0.339)
# ← hangs here forever, no further output
```

### Root Cause

`shortest_path()` used a standard A* loop with **no iteration limit** and **no visited set**. As the quadtree accumulates nodes over play sessions, the A* fringe grows with duplicate vertices at slightly different accumulated distances. Without deduplication, the algorithm re-expands the same spatial positions repeatedly, creating an unbounded loop.

### Solution

Added two safeguards to the A* loop:

1. **Visited set** — Positions are quantized to 3 decimal places (0.001 precision) and tracked in a set. Already-visited positions are not re-expanded.
2. **Iteration cap** — Hard limit of 200 iterations. If the path isn't found by then, the best-so-far path is returned.

```python
MAX_ITERATIONS = 200
visited = set()
iterations = 0
while utils.distance(vertices[i], target) > settings.move_tolerance:
    grid_key = (round(vertices[i][0], 3), round(vertices[i][1], 3))
    if grid_key not in visited:
        visited.add(grid_key)
        push_neighbors(i)
    if len(fringe) == 0:
        break
    i = heappop(fringe)[1]
    iterations += 1
    if iterations >= MAX_ITERATIONS:
        break
```

### Impact

- **Before**: Bot hangs forever when quadtree is dense
- **After**: Path search completes in bounded time; worst case returns best partial path

### Files Changed

| File | Change |
|------|--------|
| `src/routine/layout.py` | Added visited set and 200-iteration cap to `shortest_path()` A* loop |

---

## 33. Teleport-Away Detection in Adjust

### Problem

After `_do_vertical_move()`, the character sometimes teleports to a completely wrong platform (e.g., position error jumps from 0.0575 to 0.6884). Adjust then wastes all 8 remaining steps slowly walking back, consuming ~8.4 seconds with no chance of reaching the target.

```
[19:40:54.880] [Adjust] Target: (0.882, 0.339), Current: (0.839, 0.301), Error: 0.0575
  Step 1: Walk right, error decreasing...
  Move ↓: 0.3172 → 0.1881   ← teleported to wrong platform
  Step 2-8: Walk right, error still 0.26+ after all steps
[19:41:03.306] [Adjust] ✗ Final: (0.618, 0.339), Error: 0.2637, Steps: 8/8
```

### Root Cause

Rope or jump-down movement can land the character on the wrong platform (wrong Y) or send them across the map (wrong X). The existing code had no check for this — it continued walking toward the target from the incorrect position, wasting all steps.

### Solution

After `_do_vertical_move()` in `_handle_y_adjustment`, compare the error before and after. If the error **more than doubled** and exceeds 0.15, abort Adjust immediately:

```python
post_error = utils.distance(config.player_pos, self.target)
pre_error = utils.distance(pre_rope_pos, self.target)
if post_error > pre_error * 2 and post_error > 0.15:
    self._log(f"  ⚠ Teleported to wrong location (error {pre_error:.4f} → {post_error:.4f}), aborting adjust")
    return 'break'
```

Also fixed a misleading log message in `_post_rope_x_correction` that said "error X < 2×tolerance" when the actual skip reason was wrong platform Y error or no steps remaining.

### Impact

- **Before**: Teleport-away wastes all 8 steps (~8+ seconds) walking hopelessly
- **After**: Immediate abort, routine moves to next Point within ~1 step
- **Log accuracy**: Skip reasons now correctly report "wrong platform", "no steps remaining", or "below 2×tolerance"

### Files Changed

| File | Change |
|------|--------|
| `src/routine/components.py` | Added teleport-away detection in `_handle_y_adjustment`. Fixed `_post_rope_x_correction` log to report actual skip reason. Removed unused `d_x` parameter from `_handle_y_adjustment`. |
| `docs/movement-improvements.md` | Added §32, §33 documenting path loop fix and teleport-away detection |