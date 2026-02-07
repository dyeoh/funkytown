# Funkytown

<p align="center">
  <img src="assets/icon.png" alt="Funkytown Logo" width="128" height="128">
</p>

**Funkytown** is a sophisticated MapleStory automation system built with Python. It features computer vision-based navigation, a modular command system, and an extensible architecture that supports multiple character classes.

> ⚠️ **Disclaimer**: This software is for educational purposes only. Use at your own risk.

---

## Table of Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Architecture Overview](#architecture-overview)
- [Bot State Machine](#bot-state-machine)
- [Core Modules](#core-modules)
- [Command Books](#command-books)
- [Routines & Layouts](#routines--layouts)
- [GUI](#gui)
- [Configuration](#configuration)
- [Design Patterns](#design-patterns)
- [Creating a New Command Book](#creating-a-new-command-book)
- [Troubleshooting](#troubleshooting)
- [License](#license)

---

## Features

- **Computer Vision Navigation**: Uses OpenCV template matching to detect minimap position and navigate autonomously
- **Multi-Class Support**: 15+ command books for different MapleStory classes (Kanna, Bishop, Night Lord, etc.)
- **Centralized Movement System**: Factory-based movement with teleport and flash jump variants
- **Adaptive Timing**: Auto-detects system performance and adjusts timing accordingly
- **Modern GUI**: Gruvbox-themed dark interface with 4K display support
- **Integrated Logging**: All console output displayed in GUI Logs tab
- **System Tray**: Runs in background with tray icon for quick access
- **Routine Editor**: Visual editor for creating and modifying farming routes
- **Pet Management**: Automatic pet feeding, equipping, and cash storage handling
- **Anti-Detection**: Stage fright mode with human-like random delays

---

## Requirements

- **OS**: Windows 10/11
- **Python**: 3.10+
- **Interception Driver**: Required for input simulation
- **MapleStory**: Running in windowed mode

### Dependencies

```
GitPython
keyboard
mss
numpy
opencv-python-headless
Pillow
pygame
pystray
pywin32
```

---

## Installation

### 1. Install Interception Driver

Download and install the [Interception Driver](https://github.com/oblitum/Interception):

```batch
# Run install.bat as Administrator from pyinterception folder
cd pyinterception
install.bat
```

**Reboot required after installation.**

### 2. Clone Repository

```bash
git clone https://github.com/dyeoh/funkytown.git
cd funkytown
```

### 3. Install Python Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Device IDs

Run the device detection to identify your keyboard and mouse:

```bash
cd pyinterception
python -c "import interception; print('Keyboard:', interception.listen_to_keyboard()); print('Mouse:', interception.listen_to_mouse())"
```

Press keys and click to get your device IDs, then update your configuration.

---

## Quick Start

1. **Start MapleStory** in windowed mode
2. **Run Funkytown**:
   ```bash
   python main.py
   ```
3. **Load a Command Book** via File → Load Command Book
4. **Load a Routine** via File → Load Routine
5. **Press F1** to start the bot

### Default Hotkeys

| Key | Action |
|-----|--------|
| F1 | Start/Stop bot |
| F2 | Pause/Resume |
| F3 | Toggle recording mode |
| F4 | Reload command book |
| Esc | Emergency stop |

---

## Architecture Overview

```
funkytown/
├── main.py                 # Entry point - initializes all modules
├── src/
│   ├── common/             # Shared utilities and configuration
│   │   ├── config.py       # Global state and module references
│   │   ├── bot_state.py    # BotState enum and state manager
│   │   ├── movement.py     # Centralized movement system
│   │   ├── timing.py       # Adaptive timing with performance profiles
│   │   ├── vkeys.py        # Virtual key press functions
│   │   └── utils.py        # Template matching, decorators
│   │
│   ├── modules/            # Core system modules (threads)
│   │   ├── bot.py          # Main bot loop - executes routines
│   │   ├── capture.py      # Screen capture and minimap detection
│   │   ├── listener.py     # Keyboard/mouse event handling
│   │   ├── gui.py          # GUI window management
│   │   └── notifier.py     # Alert system (Twilio, sounds)
│   │
│   ├── game/               # In-game window controllers
│   │   └── windows/        # Window interface implementations
│   │       ├── __init__.py  # WindowInterface base class, VALID_STATES
│   │       ├── ardent_window.py   # Ardent Mill visitor
│   │       ├── game_menu_window.py # ESC menu interactions
│   │       └── cash_shop_window.py # Cash shop pet storage
│   │
│   ├── routine/            # Routine system
│   │   ├── routine.py      # Routine parser and executor
│   │   ├── layout.py       # Map layout and pathfinding
│   │   └── components.py   # Point, Command, Label classes
│   │
│   └── gui/                # Application GUI (tkinter)
│       ├── theme.py        # Gruvbox color scheme
│       ├── view/           # View tab (minimap, status)
│       ├── edit/           # Edit tab (routine editor)
│       └── settings/       # Settings tab (automation, pets)
│
└── resources/
    ├── command_books/      # Class-specific skill definitions
    ├── keybindings/        # Key configuration files
    ├── layouts/            # Map layouts (platform positions)
    └── routines/           # Farming route definitions
```

---

## Bot State Machine

The bot uses a unified `BotState` enum to track what the application is doing at any moment. This single enum replaced a prior dual-enum system (`BotState` + `GameContext`) to simplify state management and enforce window access rules.

### States

```
┌─────────────────────────────────────────────────────────────┐
│                      Bot States                             │
├──────────────────┬──────────────────────────────────────────┤
│ LOGIN            │ Future: initial login sequence            │
│ IDLE             │ Bot loaded, in town, routine NOT running  │
│ ENABLED          │ Routine is actively running               │
│ ARDENT           │ Visiting Ardent Mill (crafting)           │
│ IN_CASH_SHOP     │ Inside the Cash Shop UI                  │
│ REVIVING         │ Character died, revive dialog visible    │
│ CHANGING_CHANNELS│ Changing channels (player detected, etc) │
└──────────────────┴──────────────────────────────────────────┘
```

### Transitions

```
             ┌─────────┐
             │  LOGIN  │  (future)
             └────┬────┘
                  │ startup complete
                  ▼
             ┌─────────┐  enter cash shop  ┌──────────────┐
        ┌───►│  IDLE   ├─────────────────►│ IN_CASH_SHOP │
        │    └────┬────┘◄─────────────────┘              │
        │         │        exit → always IDLE
        │         │
        │         │ user starts routine
        │         ▼
        │    ┌──────────┐
        │    │ ENABLED  │
        │    └──┬───┬───┘
        │       │   │
        │       │   │  ardent visit      channel change
        │       │   ├──────────────┐  ┌─────────────────────┐
        │       │   │              ▼  ▼                     │
        │       │   │         ┌─────────────────┐           │
        │       │   │         │ CHANGING_CHANNELS│           │
        │       │   │         └────────┬────────┘           │
        │       │   │                  │ channel loaded     │
        │       │   │                  ▼                    │
        │       │   │            (back to ENABLED)          │
        │       │   │                                       │
        │       │   ▼              die                      │
        │       │ ┌────────┐  ┌──────────┐                 │
        │       │ │ ARDENT │  │ REVIVING │                 │
        │       │ └───┬────┘  └────┬─────┘                 │
        │       │     │ done       │ revived               │
        │       │     ▼            ▼                       │
        │       │  (back to     (back to                   │
        │       │   ENABLED)     ENABLED)                  │
        │       │
   stop │       │
   bot  └───────┘
```

### Window Access Rules

Each in-game window controller declares a `VALID_STATES` frozenset specifying which bot states allow it to operate. The `WindowInterface` base class enforces this via `_check_state()` before any `open()` call.

| Window | Valid States | Rationale |
|--------|-------------|-----------|
| **GameMenuWindow** | `IDLE`, `ENABLED`, `ARDENT` | ESC menu is available during normal gameplay |
| **ArdentWindow** | `ENABLED`, `ARDENT` | Only visit Ardent while routine is running |
| **CashShopWindow** | `IDLE` | Must be in town, not running; always returns to IDLE |

Attempting to open a window in an invalid state logs a warning and returns `False` — no exception, no crash.

---

## Core Modules

### Bot (`src/modules/bot.py`)

The main execution loop that:
- Executes routine components in sequence
- Handles rune detection and solving
- Manages buff timers
- Coordinates with other modules

### Capture (`src/modules/capture.py`)

Screen capture and computer vision:
- Detects minimap corners using template matching
- Tracks player position on minimap
- Provides frame data to other modules

### Listener (`src/modules/listener.py`)

Input handling:
- Hotkey registration and callbacks
- Pet equip/unequip automation
- Cash storage management

### GUI (`src/modules/gui.py`)

Modern Tkinter interface:
- Tabbed layout (View, Logs, Edit, Settings)
- System tray integration
- 4K display scaling

---

## Command Books

Command books define class-specific skills and movement. Located in `resources/command_books/`.

### Structure

```python
from src.common.movement import flash_jump_step_factory
from src.routine.components import Command

class Key:
    JUMP = 'space'
    FLASH_JUMP = 'x'
    MAIN_ATTACK = 'a'

# Movement function (generated by factory)
step = flash_jump_step_factory(Key.FLASH_JUMP)

class MainAttack(Command):
    def main(self):
        press(Key.MAIN_ATTACK, 3)
```

### Available Command Books

| Class | File | Movement Type |
|-------|------|---------------|
| Kanna | `kanna.py` | Teleport (2x press) |
| Bishop | `bishop.py` | Teleport |
| Night Lord | `nl.py` | Flash Jump + Shadow Leap |
| Shadower | `shadower.py` | Flash Jump (VM-optimized) |
| Paladin | `pala.py` | Flash Jump + Upper Charge |
| Wild Hunter | `wh.py` | Flash Jump |
| Demon Avenger | `da.py` | Flash Jump |
| Dual Blade | `db.py` | Flash Jump |
| Hayato | `hayato.py` | Flash Jump (no stage fright) |
| ... | ... | ... |

---

## Routines & Layouts

### Routines

Text-based scripts defining farming paths. Located in `resources/routines/`.

```
# Example routine
config:
    Potion_Key='1'

main:
    * 0.5, 0.3, adjust=True
        MainAttack()
        Buff()
    * 0.8, 0.7
        MainAttack()

    goto main
```

### Layouts

Define platform positions and rune locations for maps. Located in `resources/layouts/`.

---

## GUI

### Tabs

1. **View** - Real-time minimap, bot status, routine progress
2. **Logs** - Integrated console output (stdout/stderr)
3. **Edit** - Visual routine editor with drag-and-drop
4. **Settings** - Automation toggles, pet settings, keybindings

### Theme

Uses **Gruvbox Dark** color scheme:
- Warm, eye-friendly colors
- High contrast for readability
- Consistent with popular code editors

### System Tray

- Double-click tray icon to show window
- Right-click for menu (Show/Quit)

---

## Configuration

### Settings Directory

Configuration files are stored in `.settings/`:

| File | Purpose |
|------|---------|
| `auto` | Automation toggles (auto-buff, auto-feed, etc.) |
| `controls` | Keybindings |
| `notifier` | Alert configuration |
| `pets` | Pet feeding settings |

### Performance Profiles

The timing system auto-detects hardware capability:

| Profile | Multiplier | Use Case |
|---------|------------|----------|
| HIGH_END | 1.0× | Gaming PC |
| MEDIUM | 1.5× | Average hardware |
| LOW_END | 2.5× | Older systems |
| VM | 3.5× | Virtual machines |

---

## Design Patterns

### Factory Pattern - Movement System

```python
# Instead of duplicating movement code in each command book:
step = teleport_step_factory(Key.TELEPORT, teleport_presses=2)
step = flash_jump_step_factory(Key.FLASH_JUMP, custom_vertical_up=shadow_leap)
```

### Singleton Pattern - Global Configuration

```python
from src.common import config

# All modules share state through config
config.bot      # Bot instance
config.capture  # Capture instance
config.enabled  # Global enable flag
```

### Command Pattern - Routine Components

```python
class Component:
    def execute(self):
        self.main()

class Point(Component):
    # Navigate to location, then execute commands

class Command(Component):
    # Execute a skill or action
```

### Observer Pattern - State Management

```python
class BotStateManager:
    def transition_to(self, new_state):
        self._notify_listeners(new_state)
```

### Template Method - BaseAdjust

```python
class Adjust(BaseAdjust):
    # Override _micro_walk() or _get_walk_speed() to customize
```

---

## Creating a New Command Book

1. **Copy the template**:
   ```bash
   cp resources/command_books/_template.py resources/command_books/myclass.py
   ```

2. **Update keybindings**:
   ```python
   class Key:
       JUMP = 'space'
       FLASH_JUMP = 'x'
       MAIN_ATTACK = 'a'
       # Add your skills...
   ```

3. **Choose movement type**:
   ```python
   # Teleport class
   step = teleport_step_factory(Key.TELEPORT)

   # Flash jump class
   step = flash_jump_step_factory(Key.FLASH_JUMP)

   # With custom vertical
   step = flash_jump_step_factory(
       Key.FLASH_JUMP,
       custom_vertical_up=my_vertical_skill
   )
   ```

4. **Define commands**:
   ```python
   class MainAttack(Command):
       def __init__(self, direction='left'):
           super().__init__(locals())
           self.direction = direction

       def main(self):
           press(Key.MAIN_ATTACK, 3)
   ```

5. **Create keybindings file** in `resources/keybindings/myclass`

---

## Troubleshooting

### "Interception device not found"

- Ensure Interception driver is installed
- Reboot after installation
- Run device detection to get correct IDs

### GUI doesn't appear

- MapleStory window not detected (capture waiting)
- GUI now opens immediately; check Logs tab for status

### Bot overshoots targets

- Reduce `skill_distance` in movement config
- Increase `walk_threshold` to walk more often

### Inputs not registering

- Run as Administrator
- Verify Interception driver installation
- Check device IDs match your hardware

### VM performance issues

- Use `VM` timing profile
- Add `flash_jump_gap=0.09` for flash jump classes
- Increase delays in movement config

---

## Documentation

Additional documentation in `docs/`:

- [Action Type Timing System](docs/action-type-timing-system.md) - Centralized action categorization, per-command timing
- [Ardent Revival State Fix](docs/ardent-revival-state-fix.md) - Ardent/revival race condition, state overwrite
- [Codebase Simplification](docs/codebase-simplification.md) - Code cleanup decisions, dead code removal
- [GUI Theme Updates](docs/gui-theme-updates.md) - Theme system, system tray, logs tab
- [Menu Window Interface](docs/menu-window-interface.md) - Window controllers, state validation
- [Mobbing Key Management](docs/mobbing-key-management.md) - Mobbing key hold/release, direction key safety
- [Movement Improvements](docs/movement-improvements.md) - Movement system, adjust, teleport, edge detection
- [Performance Optimizations](docs/performance-optimizations.md) - CV pipeline, frame capture, template matching
- [Smooth Cursor Movement](docs/smooth-cursor-movement.md) - Cursor interpolation and smoothing
- [Startup Optimizations](docs/startup-optimizations.md) - Init sequence, device setup, freeze prevention
- [Unified Base Commands](docs/unified-base-commands.md) - Unified base classes, class-variable config
- [X-Axis Oscillation Analysis](docs/x-axis-oscillation-analysis.md) - Oscillation root cause, dead-band analysis

---

## License

MIT License - see [LICENSE](LICENSE) for details.

---

## Credits

- **Interception Driver**: [oblitum/Interception](https://github.com/oblitum/Interception)
- **Gruvbox Theme**: [morhetz/gruvbox](https://github.com/morhetz/gruvbox)
- **Original Auto Maple**: Community contributors
[c_ception]: https://github.com/oblitum/Interception
