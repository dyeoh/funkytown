# GUI System

## Overview

The GUI (`src/gui/`) is a tkinter-based application with a Gruvbox dark theme, high-DPI scaling, system tray integration, and a custom title bar. It provides views for bot control, routine editing, settings, and real-time log monitoring.

## Architecture

### Theme System

`src/gui/theme.py` provides the `Theme` class — a centralized Gruvbox dark theme applied to all widgets:

**Color Palette** (Gruvbox):
| Token | Hex | Usage |
|-------|-----|-------|
| `bg` | `#282828` | Main window background (dark0) |
| `bg_secondary` | `#3c3836` | Secondary panels (dark1) |
| `bg_tertiary` | `#504945` | Hover states, accent backgrounds (dark2) |
| `bg_input` | `#32302f` | Input field backgrounds (dark0_soft) |
| `accent` | `#fe8019` | Primary accent (bright_orange) |
| `accent_hover` | `#fabd2f` | Hover state (bright_yellow) |
| `accent_secondary` | `#d3869b` | Secondary accent (bright_purple) |
| `text` | `#ebdbb2` | Primary text (light1) |
| `text_secondary` | `#a89984` | Muted text (gray) |
| `text_disabled` | `#665c54` | Disabled text (dark4) |
| `border` | `#504945` | Default border (dark2) |
| `border_focus` | `#fe8019` | Focused border (bright_orange) |

**DPI Scaling**:
```python
class Theme:
    SCALE = 1.0  # Detected at init time

    @classmethod
    def init(cls, root):
        # Detect DPI via ctypes.windll.shcore
        # SCALE = actual_dpi / 96
        # All FONTS and PADDING values multiply by SCALE
```

The theme provides helper methods: `apply_to_frame()`, `apply_to_button()`, `apply_to_label()`, etc.

### Application Structure

```
src/gui/
├── __init__.py         # GUI module initialization
├── interfaces.py       # GUI interface contracts
├── theme.py            # Gruvbox theme (Theme class)
├── view/               # Main views
│   ├── status.py       # Bot state display
│   ├── logs.py         # Log viewer + EarlyLogCapture
│   └── ...
├── menu/               # Menu bar items  
├── settings/           # Settings panels
│   └── ...
└── edit/               # Routine editor panels
```

### System Tray

System tray integration via `pystray`:
- Minimize-to-tray support
- Tray icon with right-click context menu
- Start/stop bot, show/hide window, exit

### Custom Title Bar

The GUI uses a custom title bar replacing the Windows default, providing:
- Gruvbox-styled minimize/maximize/close buttons
- Draggable title region
- Bot state indicator

### ScrollableFrame

A reusable `ScrollableFrame` widget provides smooth scrolling for settings panels and routine editors, handling mousewheel events and dynamic content resizing.

## How It Works

### Log System

All `print()` output is captured and displayed in the Logs tab:

1. **EarlyLogCapture** — Captures startup prints before GUI loads, buffers them
2. **TextRedirector** — After GUI loads, redirects stdout/stderr to both the log widget and `logs/session.log`
3. **Line-buffered file** — `logs/session.log` is overwritten per session, flushed every line for real-time tailing
4. **Timestamps** — All log entries prefixed with `[HH:MM:SS.mmm]`

```python
# Tail logs externally
Get-Content logs/session.log -Wait -Tail 20

# Search for module events
Select-String -Path logs/session.log -Pattern "\[Adjust\]"
```

### Debug Options

The Logs tab provides checkboxes for verbose logging:
- **Debug Adjust** — Per-step position, error, velocity data during Adjust
- Additional module-specific debug toggles

### Device Settings

The settings panel provides Interception device configuration:
- Keyboard device selection (from detected devices)
- Mouse device selection
- Device index display for troubleshooting

### Settings Persistence

Settings are saved/loaded via JSON configuration files. GUI settings map to `config` module attributes used by all bot modules.

## Configuration

| Setting | Location | Description |
|---------|----------|-------------|
| Theme | `src/gui/theme.py` | Gruvbox colors, DPI scaling |
| Rune Solver Mode | Settings > Automation | `'api'` or `'local'` |
| Debug Adjust | Logs tab checkbox | Enable verbose Adjust logging |
| Device selection | Settings > Devices | Keyboard/mouse Interception device IDs |

## Key Files

| File | Purpose |
|------|---------|
| [src/gui/theme.py](../src/gui/theme.py) | `Theme` class — Gruvbox palette, DPI scaling, widget styling |
| [src/gui/view/logs.py](../src/gui/view/logs.py) | Log viewer, `EarlyLogCapture`, `TextRedirector`, file logging |
| [src/gui/settings/](../src/gui/settings/) | Settings panels (automation, devices, etc.) |
| [src/gui/edit/](../src/gui/edit/) | Routine editor panels |
| [src/gui/interfaces.py](../src/gui/interfaces.py) | GUI interface contracts |
| [src/modules/gui.py](../src/modules/gui.py) | GUI module initialization and main loop |
