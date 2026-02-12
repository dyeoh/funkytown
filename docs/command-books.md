# Command Books

## Overview

Command books define per-class skill sets, keybindings, and movement overrides. Each class (Mechanic, Bishop, etc.) has a Python module in `resources/command_books/` that declares `Command` subclasses for its skills. A centralized **Action Type System** provides automatic timing, and **11 base command classes** in `src/routine/components.py` eliminate duplication across books.

## Architecture

### Action Type System

Every command declares an `ACTION_TYPE` enum value. The `Command.execute()` framework applies category-appropriate pre-conditions and post-delays automatically, eliminating scattered `time.sleep()` calls.

**10 action categories** (`src/common/action_types.py`):

| Category | Pre-Settle | Post-Delay | Grounded Check | Use Case |
|----------|-----------|------------|----------------|----------|
| `SKILL` | 15ms | 150ms | No | Generic skill cast (default) |
| `ATTACK` | 15ms | 120ms | No | Stationary attack, key-hold |
| `BUFF` | 15ms | 400ms | No | Buff activation, long animation |
| `JUMP_ATTACK` | 0ms | 350ms | **Yes** | Flash jump + attack mid-air |
| `FLASH_JUMP` | 0ms | 120ms | **Yes** | Flash jump movement only |
| `SUMMON` | 50ms | 300ms | No | Summon/placement skill |
| `COMBO` | 15ms | 200ms | No | Multi-input sequence |
| `DROP` | 15ms | 100ms | No | Platform drop-down |
| `UTILITY` | 10ms | 100ms | No | Non-combat (potions, toggles) |
| `RAW` | 0ms | 0ms | No | Full manual control |

All timing values are **base values** scaled by the performance profile multiplier (1.0× high-end → 3.5× VM). Commands can override `POST_DELAY` via class attribute.

**Grounded check**: For `JUMP_ATTACK` and `FLASH_JUMP`, `execute()` calls `_wait_grounded()` which polls Y position until stable before executing, replacing the pre-settle delay.

**Anti-detection jitter**: ±15% randomization on all timing values (configurable per category).

### Execution Flow

```
Command.execute()
  ├── Check cooldown (skip if not ready)
  ├── Release mobbing keys (if class has held keys)
  ├── Pre-settle delay OR grounded check
  ├── Call main()  ← subclass implements this
  ├── Post-delay (with jitter)
  └── Update cooldown timestamp
```

### 11 Base Command Classes

Defined in `src/routine/components.py`, these provide reusable patterns via **class-variable configuration** and **hook methods**:

| Base Class | ACTION_TYPE | Purpose | Config Variables |
|------------|-------------|---------|------------------|
| `FlashJump` | FLASH_JUMP | Double-jump movement | `FLASH_JUMP_KEY` |
| `JumpAttack` | JUMP_ATTACK | Flash jump + attack mid-air | `FLASH_JUMP_KEY`, `ATTACK_KEY`, `ATTACK_DELAY` |
| `DirectionalAttack` | ATTACK | Attack with direction hold | `ATTACK_KEY`, `CAST_TIME` |
| `Teleport` | FLASH_JUMP | Teleport movement skill | `TELEPORT_KEY`, `TELEPORT_COOLDOWN` |
| `CooldownSkill` | SKILL | Skill with cooldown tracking | `SKILL_KEY`, `COOLDOWN`, `CAST_TIME` |
| `JumpDown` | DROP | Drop through platform | — |
| `PressUp` | UTILITY | Press up (ladder/portal) | — |
| `UpJump` | FLASH_JUMP | Vertical jump skill | `UP_JUMP_KEY` |
| `KeyDownMob` | ATTACK | Hold key for mobbing | `MOB_KEY`, `HOLD_TIME` |
| `KeyUpMob` | UTILITY | Release mobbing key | `MOB_KEY` |
| `Adjust` | RAW | Position adjustment | Movement config overrides |

**Usage pattern** — command books only need to set class variables and optionally override hook methods:

```python
class SplitShot(JumpAttack):
    FLASH_JUMP_KEY = Key.FLASH_JUMP
    ATTACK_KEY = Key.SPLIT_SHOT
    ATTACK_DELAY = 0.03

class Buff(CooldownSkill):
    SKILL_KEY = Key.SHARP_EYES
    COOLDOWN = 180
    CAST_TIME = 0.6
```

### Hook Methods

Base classes provide `pre_hook()`, `mid_hook()`, and `post_hook()` that subclasses can override for class-specific behavior without reimplementing the full `main()`:

```python
class JumpAttack:
    def main(self):
        self.pre_hook()           # Override for pre-jump actions
        do_flash_jump(...)
        self.mid_hook()           # Override for mid-air actions
        press(self.ATTACK_KEY)
        self.post_hook()          # Override for post-attack actions
```

### Command Book Structure

Each class file in `resources/command_books/` contains:

1. **Key binding class** — Maps skill names to key constants
2. **Skill commands** — `Command` subclasses using base classes or custom `main()`
3. **`Adjust` override** — Sets `_move_up()`, `_move_down()`, movement config
4. **`Move` override** — Configures movement type (flash jump, teleport, walk)

```
resources/command_books/
├── _template.py     # Template for new classes
├── bishop.py        # Teleport-based movement
├── mech.py          # Flash jump + Mech skills
├── len.py           # Flash jump + mobbing keys
├── ...              # 16 class files total
```

### Loading

`CommandBook` (`src/command_book/command_book.py`) loads a command book module dynamically:

1. Reads the keybinding file from `resources/keybindings/<class>`
2. Imports the command book module from `resources/command_books/<class>.py`
3. Registers all `Command` subclasses found in the module
4. Overrides `Adjust` and `Move` in the routine's component registry

## Configuration

### Per-Command Overrides

Any command can override timing:

```python
class MySkill(Command):
    ACTION_TYPE = ActionType.SKILL
    POST_DELAY = 0.25          # Override default 0.15s
    COOLDOWN = 30              # Cooldown tracking (seconds)
```

### Movement Config

Each command book's `Adjust` class configures movement behavior:

```python
class Adjust(BaseAdjust):
    MOVEMENT_CONFIG = MovementConfig(
        skill_distance=0.15,
        walk_threshold=0.75,
        brake_after_flash=True,
        brake_duration=0.12,
    )
```

### Performance Profiles

Timing multipliers scale all action timing automatically:

| Profile | Multiplier | Target Hardware |
|---------|-----------|-----------------|
| high_end | 1.0× | Modern desktop |
| medium | 1.5× | Mid-range |
| low_end | 2.5× | Older hardware |
| vm | 3.5× | Virtual machine |

## Key Files

| File | Purpose |
|------|---------|
| [src/common/action_types.py](../src/common/action_types.py) | `ActionType` enum, `ActionTiming` dataclass, `ACTION_TIMING` table |
| [src/routine/components.py](../src/routine/components.py) | 11 base command classes, `Command.execute()`, `Adjust`, `Move` |
| [src/command_book/command_book.py](../src/command_book/command_book.py) | Dynamic command book loading |
| [resources/command_books/](../resources/command_books/) | Per-class skill definitions (16 files) |
| [resources/keybindings/](../resources/keybindings/) | Per-class key binding configs |
