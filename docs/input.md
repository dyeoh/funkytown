# Input System

## Overview

The input system handles all keyboard, mouse, and cursor interactions using the Interception driver for low-level input simulation. It provides key state polling via Win32 API, human-like cursor movement via Bézier curves, click verification via pixel-change detection, and a mobbing key registry for safely managing held keys.

## Architecture

### Interception Driver

`pyinterception` (`pyinterception/src/interception/`) provides the Interception kernel driver interface for simulating keyboard and mouse input at the driver level — below the Windows input stack, invisible to most anti-cheat:

- **Key functions**: `key_down()`, `key_up()`, `press()`, `click()`, `operational_press()`, `operational_click()`
- **Device detection**: Enumerates keyboard/mouse devices at startup, configurable via GUI
- **Extended key support**: Scan codes use `+1024` convention with `KEY_E0` flag for extended keys (arrows, numpad, etc.)

### Key State Polling

`src/common/key_state.py` provides keyboard state detection using `GetAsyncKeyState` (replaced the `keyboard` library):

```python
import ctypes
_user32 = ctypes.windll.user32

_VK_MAP = {
    'f3': 0x72, 'f4': 0x73, 'f5': 0x74, 'f6': 0x75,
    'f7': 0x76, 'f8': 0x77, 'f9': 0x78, 'f10': 0x79,
    # ... more mappings
}

def is_pressed(key: str) -> bool:
    """Check if a key is currently pressed."""
    vk = _VK_MAP.get(key.lower())
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)
```

- No background threads or hooks — direct polling
- Used by `Listener` for hotkey detection
- Replaced `keyboard.is_pressed()` to eliminate the dependency and its global keyboard hook

### Smooth Cursor Movement

`src/common/smooth_cursor.py` provides human-like cursor movement using Bézier curve interpolation:

**`SmoothCursorConfig`** dataclass:
| Parameter | Default | Description |
|-----------|---------|-------------|
| `duration_range` | (0.15, 0.35) | Min/max move duration (seconds) |
| `steps_range` | (15, 40) | Min/max interpolation points |
| `control_point_variance` | 0.3 | Bézier control point randomness |
| `easing` | `EasingType.EASE_OUT_QUAD` | Easing function for speed profile |
| `jitter_amplitude` | 0.5 | Pixel-level noise during movement |
| `end_jitter` | 1.5 | Final position variation (pixels) |

**Easing types** (`EasingType` enum):
- `LINEAR` — Constant speed
- `EASE_IN_QUAD` — Slow start, fast end
- `EASE_OUT_QUAD` — Fast start, slow end (default)
- `EASE_IN_OUT_QUAD` — Slow start and end
- `EASE_OUT_CUBIC` — More pronounced fast-start deceleration

**Presets**:
- `DEFAULT` — Standard movement (0.15–0.35s, ease-out)
- `FAST` — Quick movements (0.08–0.20s, ease-out-cubic)
- `PRECISE` — Careful clicking (0.20–0.40s, ease-in-out)

### Click Verification

`src/common/click_verify.py` verifies that mouse clicks actually register by detecting pixel changes in the target ROI:

```python
def verified_interception_click(x, y, config=None):
    # 1. Capture ROI before click (80×80 pixels around target)
    # 2. Perform the click
    # 3. Wait, then capture ROI after click
    # 4. Compute MAD (Mean Absolute Difference) excluding cursor region
    # 5. If MAD > threshold (6.0): click registered
    # 6. If MAD < threshold: retry (up to MAX_RETRIES)
```

**Parameters**:
| Constant | Value | Purpose |
|----------|-------|---------|
| `ROI_SIZE` | 80 | Capture region size (pixels) |
| `CURSOR_RADIUS` | 12 | Excluded cursor area |
| `MAD_THRESHOLD` | 6.0 | Minimum pixel change to confirm click |
| `MAX_WAIT` | 2.0 | Max wait for change after click (seconds) |

Used for: PIN button clicks, pet storage/retrieval, tab selection, menu interactions.

### Mobbing Key Registry

`src/common/vkeys.py` manages held mobbing keys (skills that are held during combat):

```python
# Registry tracking
_active_mobbing_keys = set()      # Currently held keys
MOBBING_KEYS = set()              # Registered mobbing keys per class

def release_all_mobbing_keys() -> bool:
    """Release all held mobbing keys. Returns True if keys were released."""
    
def restore_all_mobbing_keys():
    """Re-press all previously held mobbing keys."""
```

**Nesting-safe**: Supports nested release/restore (e.g., buff interrupts rune which interrupts adjust). Keys are only physically released on first `release_all_mobbing_keys()` and re-pressed on last `restore_all_mobbing_keys()`.

**Auto-release triggers**: Mobbing keys are automatically released before:
- Buff activation
- Move/Adjust positioning
- Rune solving
- Rope climbing (with `input_registration` delay for animation lock)

### Keyboard Hook Cleanup

On application exit, the system ensures clean shutdown:
- `interception.destroy_context()` releases the Interception driver
- `UnhookWindowsHookEx` removes any lingering `WH_KEYBOARD_LL` hooks
- `atexit` handler ensures cleanup runs even on unexpected exit
- `timeEndPeriod(1)` restores default Windows timer resolution

## How It Works

### Input Flow

```
Command.main()
  └── press(key) / key_down(key) / key_up(key)
        └── interception.send_key(device, scan_code, flags)
              └── Interception driver → game receives input
```

### Extended Key Scan Codes

Extended keys (arrows, Insert, Delete, Home, End, Page Up/Down, numpad Enter) use the `KEY_E0` flag:

```python
# Scan codes > 1024 indicate extended keys
if scan_code > 1024:
    actual_scan = scan_code - 1024
    flags |= interception.KEY_E0
```

### Device Detection

At startup, Interception enumerates available keyboard and mouse devices. The user selects which device to use for input simulation via the GUI settings panel. This is critical for systems with multiple keyboards or remote desktop sessions.

## Configuration

| Setting | Location | Description |
|---------|----------|-------------|
| Keyboard device | GUI > Settings > Devices | Interception keyboard device index |
| Mouse device | GUI > Settings > Devices | Interception mouse device index |
| Smooth cursor preset | Per-call | DEFAULT, FAST, or PRECISE |
| Click verification | Per-call | ROI size, threshold, max retries |

## Key Files

| File | Purpose |
|------|---------|
| [src/common/vkeys.py](../src/common/vkeys.py) | Key press/release, mobbing key registry, scan code mapping |
| [src/common/key_state.py](../src/common/key_state.py) | `GetAsyncKeyState` polling (`is_pressed()`, `read_key()`) |
| [src/common/smooth_cursor.py](../src/common/smooth_cursor.py) | Bézier curve cursor movement, easing, presets |
| [src/common/click_verify.py](../src/common/click_verify.py) | ROI pixel-change click verification |
| [pyinterception/src/interception/](../pyinterception/src/interception/) | Interception driver Python bindings |
| [main.py](../main.py) | `timeBeginPeriod(1)` timer setup, cleanup handlers |
