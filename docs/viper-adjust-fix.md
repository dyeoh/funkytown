# Viper Adjust Oscillation Fix

## Problem Statement

Viper's Adjust routine could get stuck in a loop when fine-tuning position near platform edges, repeatedly falling and recovering Y, causing excessive steps and failure to reach the target.

## Context

- Affected file: `src/routine/components.py`
- Related class: `Adjust`
- Severity: Medium (routine sometimes fails, but eventually finds rune)

## Root Cause

After rope movement, the bot attempts X re-adjustment even when very close to the target. On narrow platforms, this causes the character to fall, triggering Y recovery. Without a limit, this loop can repeat indefinitely.

## Solution

### Approach

- Limit Y recovery attempts to 2. If exceeded, accept current Y and continue.
- After rope/vertical movement, skip X re-adjustment if within 2× tolerance to avoid edge falls.
- Reset Y recovery counter after successful recovery or walk.

### Implementation

- Added `y_recovery_attempts` and `_MAX_Y_RECOVERY_ATTEMPTS` to `Adjust.main()`.
- Added logic to skip post-rope X adjustment if within 2× tolerance.
- Reset Y recovery counter after successful recovery or walk.

## Usage

No user configuration needed. Fix is internal to Adjust logic.

## Testing

- Run Viper routine with rune position near platform edge.
- Observe Adjust logs: should not oscillate or exceed 2 Y recoveries.
- Bot should accept position and proceed.

## Related Issues

- See `AGENTS.md` workflow for problem/solution documentation.
- Related: `movement-improvements.md`
