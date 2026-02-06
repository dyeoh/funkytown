# Device Settings Freeze Fix

## Problem Statement

When freezing device settings, the current interception device IDs were not being saved. Instead, stale or default values (keyboard=1, mouse=11) were saved.

## Context

- Affected file: `src/gui/settings/devices.py`
- Function: `set_frozen()`
- Severity: Medium (device settings lost on freeze)

## Root Cause

`set_frozen()` loaded previously saved values via `load_saved_devices()` and used default fallbacks (1, 11) if no saved config existed. This ignored the current working device IDs stored in `interception.inputs.keyboard` and `interception.inputs.mouse`.

## Solution

### Approach

When freezing, get the current device IDs from `interception.inputs` instead of using saved/default values. This ensures the freeze captures the actual working configuration.

### Implementation

Updated `set_frozen()` to:
1. Import `interception` module
2. Read current device IDs from `interception.inputs.keyboard` and `interception.inputs.mouse`
3. Fall back to saved/defaults only if interception is unavailable

## Usage

No user changes needed. Freeze now correctly saves current device IDs.

## Testing

1. Start app with auto-detected devices (e.g., keyboard=3, mouse=15)
2. Click "Freeze Settings"
3. Restart app
4. Verify saved IDs match original auto-detected values

## Related Issues

- See `AGENTS.md` workflow for problem/solution documentation.
