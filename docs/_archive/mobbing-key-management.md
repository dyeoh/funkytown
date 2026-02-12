# Mobbing Key Management

## Problem Statement

Some classes (Len, Wild Hunter) require holding a key continuously for mobbing attacks (e.g., Plum Blossom `x`, WAB `x`). This conflicts with Buff usage, Adjust/Move positioning, and Rune interaction — all of which need the held key released first. Previously, manual `key_up()` calls were scattered throughout Buff.main() and Adjust.main() overrides in each command book, and some skills were missing releases entirely.

## Context

- Affected files: `src/common/vkeys.py`, `src/command_book/command_book.py`, `src/modules/bot.py`, `src/routine/components.py`, `resources/command_books/len.py`, `resources/command_books/wh.py`
- Severity: Medium — manual key management was error-prone and inconsistent

## Root Cause

Each command book independently managed held key release with scattered `key_up()` calls:
- WH's `Buff.main()` had **5 separate** `key_up(Key.WAB)` calls (one per buff section)
- Len's `Buff.main()` only had **1** `key_up(Key.PLUM_BLOSSOM)` (inconsistent)
- Both `Adjust.main()` overrides existed solely to call `key_up()` before `super().main()`
- Some skills (ArtfulBlade, ErdaShower, SolJanus in Len) never released the held key

## Solution

### Approach: Centralized Mobbing Key Registry

A module-level tracking system in `vkeys.py` that automatically releases held mobbing keys before Buff, Move/Adjust, and Rune interactions, then restores them after.

### Architecture

```
┌──────────────────────────────────────────────────────────┐
│  vkeys.py — Mobbing Key Tracking                         │
│                                                          │
│  _active_mobbing_keys: set    (keys user intends held)   │
│  _suppress_count: int         (nesting counter)          │
│                                                          │
│  User intent:                                            │
│    hold_mobbing_key(key)      → key_down + add to set    │
│    release_mobbing_key(key)   → key_up + remove from set │
│                                                          │
│  System actions (nesting-safe):                          │
│    release_all_mobbing_keys() → key_up all, keep set     │
│    restore_all_mobbing_keys() → key_down all in set      │
│    clear_mobbing_keys()       → reset everything         │
└──────────────────────────────────────────────────────────┘

Auto-release points:
  1. bot._main()       → wraps buff.main() with release/restore
  2. bot._main()       → wraps _solve_rune() with release/restore
  3. Point.main()      → wraps move+adjust with release/restore
```

### Nesting Safety

The `_suppress_count` ensures nested release/restore pairs work correctly:

```
Outer release (count 0→1): physically releases keys
  Inner release (count 1→2): no-op (already released)
  Inner restore (count 2→1): no-op (outer still needs released)
Outer restore (count 1→0): physically restores keys
```

This handles cases like `_solve_rune()` (which releases at the bot level) calling `move().execute()` and `adjust().execute()` (which release at the Point level).

### Implementation

#### 1. Command Book Declaration

Each command book with hold-down mobbing declares `MOBBING_KEYS` at module level:

```python
# resources/command_books/len.py
MOBBING_KEYS = [Key.PLUM_BLOSSOM]

# resources/command_books/wh.py
MOBBING_KEYS = [Key.WAB]
```

#### 2. KeyDown/KeyUp Commands Use Tracking

```python
class KeyDownPB(Command):
    """Starts holding the Plum Blossom mobbing key."""
    def main(self):
        hold_mobbing_key(Key.PLUM_BLOSSOM)

class KeyUpPB(Command):
    """Stops holding the Plum Blossom mobbing key."""
    def main(self):
        release_mobbing_key(Key.PLUM_BLOSSOM)
```

#### 3. Skills Needing Temporary Release

Skills that need clean key state use release/restore directly:

```python
class JaguarRush(Command):
    def main(self):
        release_all_mobbing_keys()
        press(self.direction, 1, down_time=t.buff_delay())
        press(Key.JAGUAR_RUSH, 1, down_time=t.buff_delay())
        t.sleep_normal()
        restore_all_mobbing_keys()
```

### Usage

#### Adding Hold Keys to a New Command Book

1. Define `MOBBING_KEYS` at module level (after Key class):
   ```python
   MOBBING_KEYS = [Key.YOUR_HOLD_SKILL]
   ```

2. Use `hold_mobbing_key()` / `release_mobbing_key()` in KeyDown/KeyUp commands:
   ```python
   from src.common.vkeys import hold_mobbing_key, release_mobbing_key
   ```

3. No need to override Adjust.main() or add key_up() to Buff — handled automatically.

4. For individual skills that need clean key state, use `release_all_mobbing_keys()` / `restore_all_mobbing_keys()`.

#### Command Books Without Mobbing Keys

No changes needed — the system is a no-op when `_active_mobbing_keys` is empty.

## Testing

1. Load Len or WH command book — should show "Mobbing keys registered: ['x']"
2. Enable routine with KeyDownPB/KeyDownWAB — held key should auto-release before:
   - Buff activation (every buff cycle)
   - Move/Adjust (every Point with adjust=True)
   - Rune solving
3. Held key should auto-restore after each of the above completes
4. JaguarRush (WH) should release/restore around the rush skill

## Related

- [movement-improvements.md](movement-improvements.md) — Adjust/Move system
- [performance-optimizations.md](performance-optimizations.md) — Rune solving
