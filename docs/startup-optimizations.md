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

## 2. Device Configuration Popup

### Problem Statement

When device IDs aren't configured (no KDEVICE/MDEVICE in .env):
- App silently uses defaults (keyboard=1, mouse=11)
- No guidance for users whose devices have different IDs
- Users discover issues only when inputs don't work

**Expected:** Clear guidance on first run to detect and configure devices.

### Solution

**Modal popup dialog on startup if devices not configured.**

The popup:
1. Explains what device detection is and why it's needed
2. Provides clear instructions for detecting keyboard and mouse
3. Offers three options:
   - **Auto-detect** (recommended): Click buttons to detect each device
   - **Use Defaults**: Skip detection, use keyboard=1, mouse=11
   - **Enter Manually**: Input known device IDs directly

### Dialog Flow

```
┌─────────────────────────────────────────────────┐
│ ⚙️ Device Setup                                  │
├─────────────────────────────────────────────────┤
│ Auto Maple needs to detect your keyboard and    │
│ mouse devices to send inputs through the        │
│ Interception driver.                            │
│                                                 │
│ ┌─────────────────────────────────────────────┐ │
│ │ ⌨️ Keyboard: Not detected                   │ │
│ │ Click button, then press any key.           │ │
│ │ [🔍 Detect Keyboard]                        │ │
│ └─────────────────────────────────────────────┘ │
│                                                 │
│ ┌─────────────────────────────────────────────┐ │
│ │ 🖱️ Mouse: Not detected                      │ │
│ │ Click button, then click any mouse button.  │ │
│ │ [🔍 Detect Mouse]                           │ │
│ └─────────────────────────────────────────────┘ │
│                                                 │
│ [Use Defaults] [Enter Manually] [Save & Continue]│
└─────────────────────────────────────────────────┘
```

### Implementation Details

#### When Popup Appears

Popup shows when:
- `KDEVICE` and `MDEVICE` environment variables are not set
- Device config file doesn't exist or has `configured: false`

```python
# main.py
def check_device_configuration():
    from src.common.vkeys import devices_configured
    if not devices_configured:
        gui.root.after(100, lambda: show_device_setup_popup(gui.root))
```

#### Configuration Storage

Device settings are stored in two places:
1. **`.env` file**: `KDEVICE=1` and `MDEVICE=11`
2. **`.settings/device_config.json`**: Extended config with mode

```json
{
  "mode": "auto_detect",
  "keyboard_id": 1,
  "mouse_id": 11,
  "configured": true
}
```

#### Recalibration

Users can recalibrate devices anytime via:
- **Settings Tab → Device Settings → 🔄 Recalibrate** button

This opens the same setup dialog for re-detection.

### Usage

#### First Run

1. Application starts
2. GUI appears immediately (health checks in background)
3. Device Setup popup appears
4. User clicks "Detect Keyboard" and presses a key
5. User clicks "Detect Mouse" and clicks
6. Click "Save & Continue"
7. Done - settings saved for future sessions

#### Subsequent Runs

- Popup does not appear (devices already configured)
- Settings loaded from `.env` file

#### Recalibration

1. Go to Settings tab
2. Scroll to Device Settings panel
3. Click "🔄 Recalibrate" button
4. Follow detection steps
5. Click "Save & Continue"

---

## Files Changed

| File | Change |
|------|--------|
| [main.py](../main.py) | Deferred health checks, device popup trigger |
| [src/gui/settings/devices.py](../src/gui/settings/devices.py) | Added `DeviceSetupDialog`, `ManualDeviceEntryDialog`, recalibrate button |
| [src/common/vkeys.py](../src/common/vkeys.py) | Device configuration flag |

---

## Related

- [GUI Theme Updates](gui-theme-updates.md) - Device Settings panel documentation
- [Performance Optimizations](performance-optimizations.md) - Other performance improvements
