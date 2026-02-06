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

Device settings are stored in `.settings/device_config.json`:

```json
{
  "keyboard_id": 1,
  "mouse_id": 11
}
```

### Priority Order

1. Saved config (`.settings/device_config.json`)
2. Auto-detected devices (hardware ID scan)
3. Default values (keyboard=1, mouse=11)

---

## 4. Device Freeze Fix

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
| [src/gui/settings/devices.py](../src/gui/settings/devices.py) | Simplified `DeviceSettings` panel with recalibrate option |
| [src/common/vkeys.py](../src/common/vkeys.py) | Added `reconfigure_devices()`, removed startup blocking |

---

## Testing

### Verify Auto-Detection

```python
import interception
print(f"Keyboard: {interception.inputs.keyboard}")
print(f"Mouse: {interception.inputs.mouse}")
```

### Verify Recalibration

1. Open application
2. Go to Settings tab
3. Click "Recalibrate" next to Keyboard
4. Press a key
5. Click "Save & Apply"
6. Verify new value is applied

---

## Related

- [GUI Theme Updates](gui-theme-updates.md) - Device Settings panel documentation
- [Performance Optimizations](performance-optimizations.md) - Other performance improvements
