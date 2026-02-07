# GUI Theme and Scaling Updates

**Date:** February 5, 2026  
**Last Updated:** February 6, 2026  
**Branch:** `feature/gui-updates`

## Overview

This document describes the GUI improvements made to Auto Maple, including the Gruvbox dark theme implementation, high DPI / 4K display support, system tray integration, integrated logging, and various UI enhancements for better usability across different screen resolutions.

---

## Table of Contents

1. [Gruvbox Dark Theme](#1-gruvbox-dark-theme)
2. [Resolution-Based Scaling](#2-resolution-based-scaling)
3. [Scrollable Panels](#3-scrollable-panels)
4. [Themed UI Components](#4-themed-ui-components)
5. [System Tray Integration](#5-system-tray-integration)
6. [Integrated Logs Tab](#6-integrated-logs-tab)
7. [Non-Blocking Startup](#7-non-blocking-startup)
8. [Device Settings Panel](#8-device-settings-panel)
9. [Documentation and Code Quality](#9-documentation-and-code-quality)
10. [Files Changed](#10-files-changed)

---

## 1. Gruvbox Dark Theme

### Description
Replaced the previous dark theme with **Gruvbox**, a retro groove color scheme designed to be warm and easy on the eyes while maintaining good contrast and readability.

### Color Palette

| Category | Color | Hex Code | Gruvbox Name |
|----------|-------|----------|--------------|
| Background | Main | `#282828` | dark0 |
| Background | Secondary | `#3c3836` | dark1 |
| Background | Tertiary | `#504945` | dark2 |
| Background | Input | `#32302f` | dark0_soft |
| Accent | Primary | `#fe8019` | bright_orange |
| Accent | Hover | `#fabd2f` | bright_yellow |
| Accent | Secondary | `#d3869b` | bright_purple |
| Text | Primary | `#ebdbb2` | light1 |
| Text | Secondary | `#a89984` | gray |
| Text | Disabled | `#665c54` | dark4 |
| Status | Success | `#b8bb26` | bright_green |
| Status | Warning | `#fabd2f` | bright_yellow |
| Status | Error | `#fb4934` | bright_red |
| Status | Info | `#83a598` | bright_blue |
| Canvas | Path Lines | `#8ec07c` | bright_aqua |

### Benefits
- Warm, comfortable colors reduce eye strain during extended use
- High contrast maintains readability
- Consistent with popular code editor themes (VS Code, Vim, etc.)

---

## 2. Resolution-Based Scaling

### Problem
The GUI was designed for 1080p displays. On sub-1080p screens (720p, 768p, 900p), widgets overflowed and the window couldn't fit. On 4K displays, window sizes scaled but internal widget dimensions did not because `Theme.SCALE` was hardcoded to `1.0`, making all font/padding/dimension scaling a no-op.

### Root Cause
`Theme._calculate_scale()` always returned `1.0` instead of computing a scale factor from the screen height. The window-level `_calculate_resolutions()` method in `gui.py` duplicated its own scaling logic, but internal widgets (fonts, padding, titles, popups, containers) all relied on the broken `Theme.SCALE`.

### Solution
Fixed `Theme._calculate_scale()` to compute the scale from screen resolution:

```python
BASE_RESOLUTION_HEIGHT = 1080  # Reference resolution

@classmethod
def _calculate_scale(cls, root):
    screen_height = root.winfo_screenheight()
    cls.SCALE = screen_height / cls.BASE_RESOLUTION_HEIGHT
```

This single fix propagates through the entire theme system since `_scale_fonts()` and `_scale_padding()` already multiply by `SCALE`. Additionally, all hardcoded pixel values in the GUI were updated to use `Theme.SCALE`:

- **`gui.py`**: `minsize`, title bar height, resize handles, grip sizes, taskbar offset, all resize minimums unified via `_calculate_resolutions()` using `Theme.SCALE`
- **`view/main.py`**, **`edit/main.py`**: Added `rowconfigure(0, weight=1)` for vertical expansion
- **`interfaces.py`**: Scrollable container height capped to `min(650 * SCALE, screen_height * 0.6)` preventing overflow on sub-1080p screens
- **`settings/devices.py`**: Popup title bar, content padding, and `wraplength` values all scale with `Theme.SCALE`; `POPUP_WIDTH` changed to `POPUP_BASE_WIDTH` with runtime scaling to avoid class-variable-evaluated-before-init bug
- **`menu/update.py`**: Dialog made horizontally resizable

### Class Variable Timing Caveat
Class-level constants like `POPUP_WIDTH = int(420 * Theme.SCALE)` are evaluated at import time, before `Theme.init()` runs, so `SCALE` is still `1.0`. Solution: store the **base** value as a class constant and scale at runtime:

```python
POPUP_BASE_WIDTH = 420  # unscaled

def _fit_and_show(self):
    min_w = int(self.POPUP_BASE_WIDTH * Theme.SCALE)  # scaled at runtime
```

### Behavior
| Screen Resolution | Scale | Default Window | Edit Window | Fonts |
|-------------------|-------|---------------|-------------|-------|
| 720p (1280×720) | 0.67 | 533×533 | 933×533 | Scaled down |
| 768p (1366×768) | 0.71 | 569×569 | 996×569 | Scaled down |
| 900p (1600×900) | 0.83 | 667×667 | 1167×667 | Scaled down |
| 1080p (1920×1080) | 1.00 | 800×800 | 1400×800 | Baseline |
| 1440p (2560×1440) | 1.33 | 1067×1067 | 1867×1067 | Scaled up |
| 4K (3840×2160) | 2.00 | 1600×1600 | 2800×1600 | Scaled up |

### Files Changed
| File | What Changed |
|------|-------------|
| `src/gui/theme.py` | `_calculate_scale()` computes from screen height; added `BASE_RESOLUTION_HEIGHT` |
| `src/modules/gui.py` | `minsize`, title bar, resize handles, taskbar offset, `_calculate_resolutions()` all use `Theme.SCALE` |
| `src/gui/view/main.py` | Added row weight for vertical expansion |
| `src/gui/edit/main.py` | Added row weight for vertical expansion |
| `src/gui/interfaces.py` | Scrollable container capped to 60% screen height |
| `src/gui/settings/devices.py` | Popup auto-sizing, scaled padding/wraplength, title bar height |
| `src/gui/menu/update.py` | Horizontal resize enabled |

---

## 3. Scrollable Panels

### New Component: ScrollableFrame
Added a reusable `ScrollableFrame` class in `src/gui/interfaces.py` that provides:

- Vertical scrollbar when content overflows
- Mouse wheel scrolling support
- Automatic content width adjustment
- Proper event binding/unbinding

### Usage
```python
from src.gui.interfaces import ScrollableFrame

# Create scrollable container
scrollable = ScrollableFrame(parent)
scrollable.pack(fill='both', expand=True)

# Add content to the interior frame
tk.Label(scrollable.interior, text="Content").pack()
```

### Applied To
- **Settings Tab**: Left column now scrolls if content exceeds window height
- Ensures all settings (keybindings, automation toggles, pet settings) are accessible regardless of window size

---

## 4. Themed UI Components

### Scrollbars
Custom Gruvbox-themed scrollbars:
- Thumb: `#7c6f64` (gray_245)
- Track: `#504945` (dark2)  
- Hover: `#fe8019` (bright_orange)

### Custom Title Bar
Windows default title bar doesn't support dark theming, so a custom title bar was implemented:

**Components:**
- Application icon (if available)
- Title text: "Auto Maple"
- Minimize button (─)
- Maximize/Restore button (☐/❐)
- Close button (✕)

**Features:**
- Full Gruvbox theming (`bg_secondary` background)
- Hover effects on window control buttons
- Close button turns red on hover
- Drag-to-move window support
- Double-click to maximize/restore
- Proper minimize to taskbar support

### Custom Menu Bar
The standard `tk.Menu` was replaced with a Frame-based menu bar positioned below the title bar:

**Layout:**
```
┌─────────────────────────────────────────────┐
│ [Icon] Auto Maple              [─] [☐] [✕] │  ← Custom Title Bar
├─────────────────────────────────────────────┤
│ File ▾  Update                              │  ← Custom Menu Bar
├─────────────────────────────────────────────┤
│                                             │
│              Tab Content                    │
│                                             │
└─────────────────────────────────────────────┘
```

**Styling:**
- Background: `#3c3836` (dark1 / bg_secondary)
- Text: `#ebdbb2` (light1)
- Hover: `#504945` (dark2 / bg_tertiary)
- Dropdown menus use same colors with orange hover state

### Menus (Dropdown)
File and Update dropdown menus styled with:
- Background: `#3c3836` (dark1)
- Text: `#ebdbb2` (light1)
- Hover/Active: `#fe8019` (bright_orange)

### All Widgets
Every widget type has a dedicated `apply_to_*` method:
- `apply_to_frame()`
- `apply_to_button()`
- `apply_to_entry()`
- `apply_to_listbox()`
- `apply_to_scrollbar()`
- `apply_to_menu()`
- `apply_to_checkbutton()`
- `apply_to_radiobutton()`
- `apply_to_canvas()`
- `apply_to_text()`
- `apply_to_label()`

---

## 5. System Tray Integration

### Description
Added system tray icon using `pystray` library, allowing the application to run in the background and be restored from the system tray.

### Features
- **Tray Icon**: Uses `assets/icon.png` (falls back to orange square if not found)
- **Tray Menu**:
  - "Show" - Restore the window (also default action on double-click)
  - "Quit" - Exit the application completely
- **Minimize to Taskbar**: Minimize button still works normally
- **Close Button**: Now quits the application (changed from hide-to-tray)

### Implementation
```python
import pystray
from PIL import Image

# Create tray menu
menu = pystray.Menu(
    pystray.MenuItem('Show', self._show_from_tray, default=True),
    pystray.MenuItem('Quit', self._quit_from_tray)
)

# Create and run tray icon in background thread
self._tray_icon = pystray.Icon('funkytown', image, 'funkytown', menu)
```

### Dependencies
Added `pystray` to `requirements.txt`

---

## 6. Integrated Logs Tab

### Description
Added a new "Logs" tab that displays all Python console output (stdout/stderr) directly in the GUI, eliminating the need for a separate terminal window.

### Features
- **Real-time Output**: All print statements and errors appear in the GUI
- **Color-coded Output**:
  - Normal text: White (`#ebdbb2`)
  - Errors (stderr): Red (`#fb4934`)
- **Auto-scroll**: Automatically scrolls to latest output
- **Clear Button**: "Clear Logs" button to reset the console
- **Line Limit**: Trims to 5000 lines to prevent memory issues
- **Early Capture**: Captures startup messages before GUI loads

### Console Window Hidden
The Windows console window is now hidden at startup:
```python
import ctypes
if sys.platform == 'win32':
    ctypes.windll.user32.ShowWindow(
        ctypes.windll.kernel32.GetConsoleWindow(), 0
    )
```

### Tab Order
View → **Logs** → Edit → Settings

### Implementation
- `TextRedirector` class redirects stdout/stderr to Text widget
- `EarlyLogCapture` buffers logs before GUI is ready
- `setup_early_capture()` called at app startup to capture all messages

---

## 7. Non-Blocking Startup

### Problem
The GUI would not appear until MapleStory window was detected, leaving users with no visual feedback during startup. Additionally, on systems without the Interception driver properly configured (e.g., Hyper-V VMs), the app would block waiting for device detection.

### Solution
Restructured startup sequence so the GUI opens immediately:

1. **Device Detection**: Uses default device IDs (keyboard=1, mouse=11) if not configured
2. **Bot, Notifier, Listener**: Initialize and wait (fast)
3. **Capture**: Starts in background thread, doesn't block
4. **GUI**: Opens immediately, shows startup logs
5. **Capture Ready**: Message appears in Logs tab when MapleStory is found

### User Experience
- GUI opens within seconds of launching
- All startup messages visible in Logs tab
- "[✓] Capture initialized - MapleStory window found" appears when game is detected
- Can view settings and logs while waiting for game
- Device IDs can be configured via Settings > Device Settings

---

## 8. Device Settings Panel

### Description
Added a Device Settings panel in the Settings tab to recalibrate Interception driver device IDs if the auto-detected devices are incorrect.

### Problem Solved
Previously, if device detection failed or selected the wrong device, users had no way to reconfigure without manually editing files. This caused input issues on systems with multiple keyboards/mice or when switching between main PC and VM.

### Solution
- **Auto-Detection**: Devices are automatically detected on startup by scanning hardware IDs
- **Recalibration**: Device Settings panel allows users to:
  - View current device IDs (auto-detected)
  - Manually enter device IDs
  - Click "Recalibrate" to detect devices by pressing a key or clicking
  - Save settings to `.settings/devices.json`
- **Freeze Settings**: Lock device IDs to skip auto-detection on restart:
  - Enable "Freeze Settings" checkbox after successful calibration
  - Frozen settings persist across restarts
  - Use "Reset to Auto-Detect" to clear frozen settings (useful for VMs)

### Location
Settings Tab → Scroll down → Device Settings panel

### Features
| Feature | Description |
|---------|-------------|
| Keyboard ID field | Shows numeric device ID for keyboard |
| Mouse ID field | Shows numeric device ID for mouse |
| Recalibrate buttons | Detect device by pressing key/clicking |
| Freeze Settings checkbox | Lock current IDs and skip auto-detect on restart |
| Reset to Auto-Detect | Clear saved settings and re-enable auto-detection |
| Status display | Shows detection progress and results |

### Use Cases
| Scenario | Recommended Setting |
|----------|---------------------|
| Main PC (stable devices) | Calibrate once, then Freeze |
| Virtual Machine | Keep unfrozen (auto-detect) |
| Multi-keyboard setup | Calibrate specific device, then Freeze |
| Switching between PC/VM | Use Reset to clear before switching |

### Implementation
```python
# inputs.py - Auto-detect devices on startup
def initialize_devices():
    """Initialize device IDs on module load."""
    config_file = '.settings/devices.json'
    
    # Check for frozen settings first
    if os.path.exists(config_file):
        config = json.load(open(config_file))
        if config.get('frozen') and config.get('keyboard_id'):
            keyboard = config['keyboard_id']
            mouse = config['mouse_id']
            print(f"[✓] Devices (frozen): keyboard={keyboard}, mouse={mouse}")
            return
    
    # Auto-detect devices by scanning hardware IDs
    keyboard, mouse = auto_detect_devices()
```

### Configuration Storage
Device settings are saved to `.settings/devices.json`:
```json
{
  "keyboard_id": 1,
  "mouse_id": 11,
  "frozen": true
}
```

---

## 9. Documentation and Code Quality

### Improvements Made
- Added comprehensive docstrings to all GUI modules
- Documented each class and method with Args, Returns, and Attributes
- Added inline comments explaining complex logic
- Consistent code formatting and organization

### Module Documentation
Each GUI module now includes:
- Module-level docstring explaining purpose
- Class-level docstrings with attributes
- Method-level docstrings with parameters

---

## 10. Files Changed

### New Files
| File | Description |
|------|-------------|
| `src/gui/theme.py` | Centralized Gruvbox theme configuration |
| `src/gui/view/logs.py` | Logs tab with stdout/stderr redirection |
| `src/gui/view/__init__.py` | Package init for view module |
| `src/gui/settings/devices.py` | Device Settings panel for Interception IDs |
| `docs/gui-theme-updates.md` | This documentation file |

### Modified Files
| File | Changes |
|------|---------|
| `src/modules/gui.py` | Resolution-based scaling, documentation |
| `src/gui/interfaces.py` | Added ScrollableFrame, themed base classes |
| `src/gui/view/main.py` | Themed styling, documentation |
| `src/gui/view/minimap.py` | Themed canvas, scaled dimensions |
| `src/gui/view/status.py` | Themed widgets, documentation |
| `src/gui/view/details.py` | Themed styling, documentation |
| `src/gui/view/routine.py` | Themed listbox, documentation |
| `src/gui/settings/main.py` | Scrollable left column, Device Settings, documentation |
| `src/gui/settings/automation.py` | Themed checkbuttons, documentation |
| `src/gui/settings/pets.py` | Themed widgets, documentation |
| `src/gui/edit/main.py` | Themed styling, documentation |
| `src/gui/edit/minimap.py` | Themed canvas, documentation |
| `src/gui/edit/routine.py` | Themed listbox, documentation |
| `src/gui/edit/status.py` | Themed widgets, documentation |
| `src/gui/edit/record.py` | Themed styling, documentation |
| `src/gui/edit/components.py` | Themed listbox, documentation |
| `src/gui/edit/commands.py` | Themed widgets, documentation |
| `src/gui/edit/controls.py` | Themed buttons, documentation |
| `src/gui/menu/main.py` | Themed menu bar, documentation |
| `src/gui/menu/file.py` | Documentation |
| `src/gui/menu/update.py` | Themed dialog, Gruvbox colors |
| `src/gui/__init__.py` | Added Logs export, setup_early_capture |
| `src/modules/gui.py` | System tray, quit handling, Logs tab integration |
| `src/common/vkeys.py` | Non-blocking device initialization with defaults |
| `main.py` | Console hiding, early log capture, non-blocking startup |
| `requirements.txt` | Added pystray dependency |

---

## Testing Notes

### Sub-1080p Displays (720p, 768p, 900p)
- Window and all widgets scale down proportionally
- Scrollable container height capped to 60% of screen to prevent overflow
- Fonts remain readable at reduced sizes
- Popup auto-sizes from content instead of using fixed geometry

### 1080p Display
- All elements fit within default window size (baseline)
- Settings tab scrolls if window is resized smaller
- Fonts and padding are readable

### 4K Display (3840x2160)
- Window scales to 1600x1600 by default
- Same relative proportions as 1080p
- Internal widgets (fonts, padding, dimensions) now also scale correctly
- All content visible without overflow

### Theme Consistency
- All widgets use Gruvbox colors
- Scrollbars match theme
- Menus have consistent styling
- Hover states use orange accent
