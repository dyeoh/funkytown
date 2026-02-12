# Startup Optimizations

Improvements to application startup time and device configuration UX.

---

## 1. Deferred Health Checks

### Problem Statement

Health checks ran synchronously before GUI loaded, causing a noticeable delay (~2+ seconds) where the user saw nothing (console window is hidden).

**Impact:** Poor first impression, user might think app is broken.

### Root Cause

```python
# OLD: Blocking health checks before GUI
print("\n[~] Running health checks...")
health_ok, health_errors = run_health_checks()  # ~1-2 seconds
print_health_status(health_ok, health_errors)

# GUI starts AFTER this completes
gui = GUI()
```

### Solution

**Defer health checks to background thread after GUI starts.**

```python
# NEW: GUI starts immediately, health checks run in background
gui = GUI()

def background_health_check():
    time.sleep(0.5)  # Let GUI fully initialize
    health_ok, health_errors = run_health_checks()
    # Log results (GUI is already visible)

health_thread = threading.Thread(target=background_health_check, daemon=True)
health_thread.start()

gui.start()
```

### Benefits

| Metric | Before | After |
|--------|--------|-------|
| Time to GUI visible | ~2-3 seconds | <0.5 seconds |
| Health check time | Blocking | Background |
| User experience | Blank wait | Immediate feedback |

---

## 2. Automatic Device Detection

### Problem Statement

When device IDs aren't configured:
- App silently uses hardcoded defaults (keyboard=1, mouse=11)
- No automatic detection of actual connected devices
- Users discover issues only when inputs don't work

**Expected:** Auto-detect devices on startup, with option to recalibrate if wrong.

### Solution

**Automatic device detection by scanning for valid hardware IDs on startup.**

The detection:
1. Scans keyboard devices (0-9) for first one with valid hardware ID
2. Scans mouse devices (10-19) for first one with valid hardware ID
3. Falls back to defaults if no valid devices found
4. Priority: env vars > auto-detect > defaults

### Implementation

```python
# pyinterception/src/interception/inputs.py

def auto_detect_devices() -> tuple[int, int]:
    """Auto-detect keyboard and mouse device IDs."""
    if not INTERCEPTION_INSTALLED:
        return 1, 11
    
    detected_keyboard = None
    detected_mouse = None
    
    # Find first keyboard with valid HWID (devices 0-9)
    for device_id in range(10):
        hwid = interception.get_HWID(device_id)
        if hwid:
            detected_keyboard = device_id
            break
    
    # Find first mouse with valid HWID (devices 10-19)
    for device_id in range(10, 20):
        hwid = interception.get_HWID(device_id)
        if hwid:
            detected_mouse = device_id
            break
    
    return (
        detected_keyboard if detected_keyboard is not None else 1,
        detected_mouse if detected_mouse is not None else 11
    )

def initialize_devices():
    """Initialize device IDs on module load."""
    global keyboard, mouse
    import json
    
    config_file = '.settings/device_config.json'
    
    # Load from config file if exists
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r') as f:
                config = json.load(f)
            saved_keyboard = config.get('keyboard_id')
            saved_mouse = config.get('mouse_id')
            if saved_keyboard is not None and saved_mouse is not None:
                keyboard = int(saved_keyboard)
                mouse = int(saved_mouse)
                return
        except Exception:
            pass
    
    # Auto-detect devices
    keyboard, mouse = auto_detect_devices()

# Run on import
initialize_devices()
```

### Recalibration

If the wrong device was selected, users can recalibrate in Settings > Device Settings:

1. Click "Recalibrate" next to keyboard/mouse
2. Press any key (keyboard) or click (mouse) to detect
3. Click "Save & Apply" to persist

### Benefits

| Metric | Before | After |
|--------|--------|-------|
| First-run setup | Manual popup required | Automatic |
| User intervention | Always (first run) | Only if wrong device |
| Detection method | User clicks buttons | Hardware ID scan |

---

## 3. Configuration Storage

Device settings are stored in `.settings/devices.json`:

```json
{
  "keyboard_id": 1,
  "mouse_id": 11,
  "frozen": false
}
```

### Priority Order

1. Frozen config (`.settings/devices.json` with `frozen: true`) — use saved values, skip calibration
2. Startup calibration popup — interactive detection at each launch
3. HWID scan fallback — hardware ID scan at module import
4. Default values (keyboard=1, mouse=11)

---

## 4. Startup Calibration Popup

### Problem

The previous system silently auto-detected devices via HWID scan, with no user confirmation that the correct keyboard and mouse were found. Users had to manually navigate to Settings → Recalibrate if the wrong device was picked.

### Solution

A modal `DeviceCalibrationPopup` appears automatically after the GUI loads when settings are **not frozen**:

1. **Keyboard step**: "Press any key on your keyboard" — detects keyboard device ID
2. **Mouse step**: "Move your mouse" — detects mouse device ID
3. **Success screen**: Shows detected IDs, auto-closes after 1.5s

The popup uses cancellable polling (500ms timeout per poll) via a temporary Interception context, so it can be skipped at any time.

### Flow

```
┌─────────────────────────────────────────────┐
│ App Startup                                 │
│ 1. initialize_devices() — HWID scan baseline│
│ 2. GUI loads                                │
│ 3. 800ms delay                              │
│ 4. Check frozen? ──YES──► Skip (use saved)  │
│          │ NO                                │
│          ▼                                   │
│ 5. Show calibration popup                   │
│    ├── Keyboard detection (press any key)    │
│    ├── Mouse detection (move mouse)          │
│    └── Save to .settings/devices.json        │
└─────────────────────────────────────────────┘
```

### Freeze Behavior

- **Frozen** (`frozen: true`): No popup on startup, uses saved IDs
- **Unfrozen** (default): Popup appears every startup for interactive calibration
- Toggle via "Freeze Settings" checkbox in Settings → Device Settings panel

### Recalibrate

The Settings panel "Recalibrate" buttons retrigger the popup for keyboard or mouse individually. This replaces the old inline detection which used blocking `listen_to_keyboard()` / `listen_to_mouse()` calls with no cancel support.

---

## 5. Device Freeze Fix

### Problem

When freezing device settings via the GUI, stale or default values (keyboard=1, mouse=11) were being saved instead of the current working device IDs.

### Root Cause

`set_frozen()` loaded previously saved values via `load_saved_devices()` and used default fallbacks (1, 11) if no saved config existed. This ignored the current working device IDs stored in `interception.inputs.keyboard` and `interception.inputs.mouse`.

### Solution

When freezing, read current device IDs from `interception.inputs` instead of saved/defaults:

```python
def set_frozen():
    import interception
    keyboard_id = interception.inputs.keyboard
    mouse_id = interception.inputs.mouse
    # Fall back to saved/defaults only if interception is unavailable
```

This ensures the freeze captures the actual working configuration.

---

## Files Modified

| File | Changes |
|------|---------|
| [main.py](../main.py) | Deferred health checks to background thread |
| [pyinterception/src/interception/inputs.py](../pyinterception/src/interception/inputs.py) | Added `auto_detect_devices()`, `initialize_devices()` |
| [src/gui/settings/devices.py](../src/gui/settings/devices.py) | `DeviceCalibrationPopup` modal popup, startup calibration, simplified settings panel |
| [src/modules/gui.py](../src/modules/gui.py) | Triggers `show_startup_calibration()` 800ms after GUI loads |
| [src/common/vkeys.py](../src/common/vkeys.py) | Removed dead `reconfigure_devices()` function |

---

## Testing

### Verify Startup Calibration

1. Delete `.settings/devices.json` (or ensure `frozen: false`)
2. Start application
3. Calibration popup should appear after GUI loads
4. Press any key → keyboard detected → advances to mouse step
5. Move mouse → mouse detected → success screen → auto-close
6. Check Settings → Device Settings panel shows detected IDs

### Verify Freeze Skip

1. Check "Freeze Settings" in Settings → Device Settings
2. Restart application
3. No calibration popup should appear
4. Device IDs should be loaded from `.settings/devices.json`

### Verify Recalibrate

1. Open Settings tab
2. Click "Recalibrate" next to Keyboard or Mouse
3. Calibration popup appears for that device type
4. Detect device → popup closes → panel refreshes

---

## Related

- [GUI Theme Updates](gui-theme-updates.md) - Device Settings panel documentation
- [Performance Optimizations](performance-optimizations.md) - Other performance improvements
