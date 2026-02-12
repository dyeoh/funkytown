# Unified Base Commands

## Problem Statement

Across 15 command books, ~1,089 lines of duplicated code implemented the same patterns repeatedly: flash jump, jump+attack, directional attack, cooldown skills, platform drop, etc. Adding a new class required copying 12-15 lines per command and making minor adjustments.

## Context

- Affected files: All 15 command books in `resources/command_books/`
- Base classes added to: `src/routine/components.py`
- Template updated: `resources/command_books/_template.py`
- Routines fixed: 6 CSV files in `resources/routines/` (parameter compatibility)
- Severity: Medium (developer ergonomics, maintainability)

## Root Cause

Each command book independently implemented the same logic:

| Pattern | Copies | Lines Each | Total Waste |
|---------|--------|------------|-------------|
| FlashJump | 11 | ~15 | ~165 |
| JumpAttack (e.g. JumpSplashF) | 9 | ~25 | ~225 |
| DirectionalAttack | 9 | ~15 | ~135 |
| ErdaShower | 15 | ~15 | ~225 |
| SolJanus | 15 | ~15 | ~225 |
| PressUp | 12 | ~5 | ~60 |
| JumpDown | 11 | ~5 | ~55 |

## Solution

### Approach

11 configurable base classes in `components.py` using **class-variable configuration** and **hook methods**. Each command book now subclasses these with 2-4 lines instead of 12-25.

### Base Classes

| Class | Config Variables | Parameters | Hook Methods |
|-------|-----------------|------------|--------------|
| `FlashJump` | `FJ_KEY`, `FJ_PRESSES`, `FJ_GAP` | `direction` | — |
| `JumpAttack` | `ATTACK_KEY`, `FJ_KEY`, `FJ_PRESSES`, `FJ_GAP`, `ATTACK_COUNT`, `ATTACK_DOWN_TIME`, `FOLLOW_UP_KEY`, `FOLLOW_UP_CHANCE`, `FOLLOW_UP_DOWN_TIME`, `POST_DELAY` | `direction` | `_pre_flash_jump()`, `_after_flash_jump()`, `_do_flash_jump()` |
| `DirectionalAttack` | `ATTACK_KEY`, `ATTACK_COUNT`, `ATTACK_DOWN_TIME`, `FOLLOW_UP_KEY`, `FOLLOW_UP_CHANCE` | `direction` | — |
| `Teleport` | `JUMP_KEY` | `direction, jump` | — |
| `CooldownSkill` | `SKILL_KEY`, `COOLDOWN`, `SKILL_PRESSES`, `SKILL_DOWN_TIME` | (none) | — |
| `JumpDown` | `JUMP_KEY` | (none) | — |
| `PressUp` | — | (none) | — |
| `UpJump` | `JUMP_KEY` | (none) | — |
| `KeyDownMob` | `MOB_KEY` | (none) | — |
| `KeyUpMob` | `MOB_KEY` | (none) | — |

### Usage

**Before** (~25 lines per jump-attack command):
```python
class JumpSplashF(Command):
    ACTION_TYPE = ActionType.JUMP_ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_after_key()
        press(Key.JUMP, 1)
        t.sleep_fast()
        do_flash_jump(Key.FLASH_JUMP, 2, 0.02)
        t.sleep_fast()
        press(Key.SPLASH_F, 1, down_time=t.skill_delay())
        if random.random() < 0.5:
            press(Key.HOMING_MISSILE, 1, down_time=t.skill_delay())
        key_up(self.direction)
```

**After** (4 lines):
```python
class JumpSplashF(JumpAttack):
    ATTACK_KEY = Key.SPLASH_F
    FJ_KEY = Key.FLASH_JUMP
    FOLLOW_UP_KEY = Key.HOMING_MISSILE
    FJ_GAP = 0.02
```

### Hook Methods (JumpAttack)

For classes needing custom behavior within the standard pattern:

```python
class JumpShowdown(JumpAttack):
    ATTACK_KEY = Key.SHOWDOWN
    FJ_KEY = Key.FLASH_JUMP

    def _pre_flash_jump(self):
        """Called after jump, before flash jump. NL adds delay here."""
        t.sleep_normal()

    def _do_flash_jump(self):
        """Override flash jump mechanic. NL uses manual double-press."""
        press(Key.FLASH_JUMP, 1, down_time=0.22)
        t.sleep_fast()
        press(Key.FLASH_JUMP, 1, down_time=0.22)

    def _after_flash_jump(self):
        """Called after flash jump, before attack. Add custom timing."""
        pass
```

### Serialization Note

Classes with extra constructor parameters (beyond base class defaults) must call `Command.__init__(self, locals())` directly to capture all params for CSV encoding:

```python
class JumpRaiSanrenzan(JumpAttack):
    ATTACK_KEY = Key.RAI_SANRENZAN
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())  # NOT super().__init__(direction)
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)
```

## Migration Summary

All 15 command books migrated. Classes that were too unique kept custom implementations (e.g. Shadower's `ErdaShower` fires grenades mid-air, Wild Hunter's `WAB` has multi-phase logic).

### Routine Compatibility

6 routine CSV files had parameters that the new `CooldownSkill` base no longer accepts:
- Icelight: `ColdEmbrace, direction=None` → `ColdEmbrace`
- Icelight: `IceAge, direction=None` → `IceAge`
- Shadower (5 files): `SolJanus, jump=False/True` → `SolJanus`

These unused parameters were stripped from the CSV files.

## Testing

1. Load each command book — all classes should register without errors
2. Run routines for each class — verify commands execute correctly
3. Check CSV save/load — verify routines serialize and deserialize properly
4. Test JumpAttack follow-up skills — verify random chance triggers correctly

## Related

- [action-type-timing-system.md](action-type-timing-system.md) — ActionType system used by base classes
- [movement-improvements.md](movement-improvements.md) — Movement factories used by step functions
- [codebase-simplification.md](codebase-simplification.md) — Prior code cleanup decisions
