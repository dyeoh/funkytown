# Action Type Timing System

## Problem Statement

Command books had **119 raw `time.sleep(utils.rand_float(...))` calls** scattered across 16 files with inconsistent timing values. This caused:

1. **JumpSplashF missed flash jumps** — the preceding command's animation wasn't complete when the flash jump fired, because `Command.execute()` only had a static 15ms pre-settle delay
2. **No profile scaling** on ~60% of sleep calls — VMs got the same timing as high-end PCs
3. **Inconsistent delays for identical actions** — buff waits ranged from 0.4-1.2s across books with no principled basis
4. **Ambiguous delay responsibility** — was "wait for animation" the current command's post-delay or the next command's pre-settle?

## Root Cause

The original `Command.execute()`:
```python
def execute(self):
    time.sleep(0.015)  # PRE_COMMAND_SETTLE — too short for post-animation recovery
    self.main()
    # no post-delay — each command managed its own trailing sleep
```

When `BotsNTots` (summon) fired followed by `JumpSplashF`, the sequence was:
1. BotsNTots.main() → press key + `t.sleep_normal()` (~100ms)
2. JumpSplashF.execute() → 15ms settle → `key_down(direction)` → flash jump
3. Flash jump swallowed because character still in summon animation

The 15ms settle + 100ms post-delay was insufficient — the game needed ~300ms for the summon animation to complete before accepting jump input.

## Solution

### Approach: Hybrid Action Category Enum + Grounded Verification

Each `Command` subclass declares an `ACTION_TYPE` enum. The framework automatically applies category-appropriate pre-conditions and profile-scaled post-delays.

For `JUMP_ATTACK` and `FLASH_JUMP` types specifically, the framework polls the player's Y-position until stable (grounded) before executing — this is a closed-loop verification instead of an open-loop guess.

### Implementation

#### 1. Action Types (`src/common/action_types.py`)

```python
class ActionType(Enum):
    SKILL       = auto()  # Generic skill cast → 0.15s post-delay
    ATTACK      = auto()  # Stationary attack → 0.12s post-delay
    BUFF        = auto()  # Buff activation → 0.40s post-delay
    JUMP_ATTACK = auto()  # Flash jump + attack → grounded check + 0.35s
    FLASH_JUMP  = auto()  # Flash jump only → grounded check + 0.12s
    SUMMON      = auto()  # Placement skill → 50ms pre-settle + 0.30s
    COMBO       = auto()  # Multi-input sequence → 0.20s post-delay
    DROP        = auto()  # Platform drop → 0.10s post-delay
    UTILITY     = auto()  # Non-combat → 0.10s post-delay
    RAW         = auto()  # No framework timing
```

Each type maps to an `ActionTiming` dataclass:
```python
ActionTiming(pre_settle, post_delay, needs_grounded, jitter=0.15)
```

#### 2. Modified `Command.execute()` (`src/routine/components.py`)

```python
def execute(self):
    timing_cfg = ACTION_TIMING[self.ACTION_TYPE]

    # Pre-condition: grounded check for movement, or scaled settle for others
    if timing_cfg.needs_grounded:
        self._wait_grounded()
    elif timing_cfg.pre_settle > 0:
        time.sleep(timing_cfg.pre_settle * timing.multiplier)

    self.main()

    # Post-delay: jittered (±15%) + profile-scaled
    base_delay = self.POST_DELAY or timing_cfg.post_delay
    if base_delay > 0:
        jittered = base_delay * uniform(0.85, 1.15)
        time.sleep(jittered * timing.multiplier)
```

#### 3. Grounded Check (`Command._wait_grounded()`)

Polls Y-position at ~40Hz. Returns when Y hasn't changed by >0.002 for 2 consecutive polls (~50ms stable). Times out after 0.5s × multiplier.

#### 4. Command Book Usage

```python
from src.common.action_types import ActionType

class JumpSplashF(Command):
    ACTION_TYPE = ActionType.JUMP_ATTACK  # ← one line
    # No trailing time.sleep() needed — framework handles it

    def main(self):
        key_down(self.direction)
        t.sleep_between_inputs()
        do_flash_jump(Key.FLASH_JUMP, gap=0.02)
        press(Key.SPLASH_F, 1, down_time=t.skill_delay())
        t.sleep_between_inputs()
        press(Key.HOMING_MISSILE, 1, down_time=t.skill_delay())
        key_up(self.direction)

class Infantry(Command):
    ACTION_TYPE = ActionType.ATTACK
    POST_DELAY = 0.50  # Override default 0.12s for long animation
```

### Category Timing Table

| Category | Pre-Condition | Post-Delay | Jitter | Use Case |
|----------|--------------|------------|--------|----------|
| SKILL | 15ms settle | 0.15s | ±15% | SolJanus, MicroMissiles, most skills |
| ATTACK | 15ms settle | 0.12s | ±15% | SplashF, Infantry (override 0.5s) |
| BUFF | 15ms settle | 0.40s | ±15% | Buff class (typically RAW instead) |
| JUMP_ATTACK | **Grounded check** | 0.35s | ±15% | JumpSplashF, JumpShowdown |
| FLASH_JUMP | **Grounded check** | 0.12s | ±15% | FlashJump |
| SUMMON | 50ms settle | 0.30s | ±15% | RM7, BotsNTots, ErdaShower |
| COMBO | 15ms settle | 0.20s | ±15% | Dash, multi-step sequences |
| DROP | 15ms settle | 0.10s | ±15% | JumpDown |
| UTILITY | 10ms settle | 0.10s | ±15% | PressUp, potion use |
| RAW | None | None | None | Complex Buff classes, RockAndShop |

All post-delays are automatically scaled by the performance profile multiplier (1.0× high-end to 3.5× VM).

## Usage

### Setting ACTION_TYPE

Add one line to each command class:
```python
class MySkill(Command):
    ACTION_TYPE = ActionType.SKILL  # or ATTACK, BUFF, JUMP_ATTACK, etc.
```

### Overriding Post-Delay

For commands whose animation differs from the category default:
```python
class SlowAttack(Command):
    ACTION_TYPE = ActionType.ATTACK
    POST_DELAY = 0.50  # Override default 0.12s
```

### Using RAW for Complex Commands

Commands with complex internal timing (multiple sub-actions, variable-length buffs):
```python
class Buff(Command):
    ACTION_TYPE = ActionType.RAW  # Framework won't add timing
    
    def main(self):
        # Manual timing inside
        press(Key.BUFF_1, 2, down_time=t.buff_delay())
        time.sleep(utils.rand_float(0.6, 1.0))
```

## Migration Status

### Phase 1: Framework ✅
- `src/common/action_types.py` created
- `Command.execute()` updated with category dispatch
- `_wait_grounded()` added
- Default `ActionType.SKILL` backward-compatible with all existing commands

### Phase 2: Mech Command Book ✅
All mech commands tagged:
- `JumpSplashF` → JUMP_ATTACK (grounded check fixes missed flash jumps)
- `FlashJump` → FLASH_JUMP (grounded check)
- `SplashF` → ATTACK
- `Infantry` → ATTACK (POST_DELAY=0.50)
- `RM7, BotsNTots, ErdaShower` → SUMMON
- `SolJanus, MicroMissiles` → SKILL
- `Dash` → COMBO
- `JumpDown` → DROP
- `PressUp` → UTILITY
- `Buff, RockAndShopTopAdjust, RockAndShopDoubleTopAdjust` → RAW

### Phase 3: All Command Books ✅
All 16 command books fully migrated (~160 commands tagged).

| Book | Commands | Key Types |
|------|----------|-----------|
| bishop | 11 | ATTACK (BigBang, PeaceMaker), SUMMON (Fountain, Erda, Sol), BUFF (Arachnid) |
| da | 11 | JUMP_ATTACK (JumpMoonlightSlash), ATTACK (MoonlightSlash, ExceedExecution) |
| db | 10 | JUMP_ATTACK (JumpBladeFury), ATTACK (BladeFury), SKILL (BladeTornado, KarmicFury) |
| hayato | 12 | JUMP_ATTACK (JumpRaiSanrenzan), ATTACK (RaiSanrenzan, HyoruGetsuken) |
| icelight | 14 | ATTACK (ChainLightning), SUMMON (IceAge, Blizzard, turrets), BUFF (ColdEmbrace) |
| kanna | 22 | ATTACK (Shikigami, Tengu), SUMMON (Yaksha, Kishin, Domain, LucidSoul) |
| len | 8 | FLASH_JUMP, SKILL (ArtfulBlade), SUMMON (Erda, Sol), RAW (mobbing keys) |
| lumi | 9 | ATTACK (Reflection), SUMMON (Fountain, Erda, Sol), BUFF (Arachnid) |
| mech | 15 | JUMP_ATTACK (JumpSplashF), ATTACK (SplashF, Infantry), SUMMON (RM7, BotsNTots) |
| nl | 13 | JUMP_ATTACK (JumpShowdown), ATTACK (Showdown), SKILL (ShadowLeap, Fuma) |
| pala | 12 | JUMP_ATTACK (JumpDivineCharge), ATTACK (DivineCharge), SKILL (UpperCharge) |
| shadower | 19 | JUMP_ATTACK (FlashJumpCruelStab), COMBO (ShadowAssault), ATTACK (CruelStab) |
| viper | 10 | JUMP_ATTACK (JumpHookBomber), ATTACK (HookBomber), BUFF (Arachnid) |
| wh | 15 | ATTACK (WAB, Grenade), SUMMON (AHU, Drill, Infantry, CALL_HUNTER) |
| xbow | 10 | JUMP_ATTACK (JumpPiercing), ATTACK (Piercing), SUMMON (ArrowIllusion) |

Notable POST_DELAY overrides:
- UpperCharge: 1.50 (long vertical animation)
- ShadowVeil: 1.00 (long skill animation)
- JumpPiercing: 0.60, ArrowIllusion: 0.80 (xbow recovery)
- JumpBladeFury: 0.50 (db air combo recovery)
- FlashJumpCruelStab: 0.40 (shadower air combo recovery)
- BladeFury/BladeTornado/KarmicFury: 0.35 (db ground attacks)
- BigBang/Genesis/Showdown/FumaShuriken/DarkLordScroll: 0.30 (animation-heavy skills)
- ExceedExecution/DivineCharge/CruelStab: 0.20 (fast directional attacks)
- Shikigami: 0.25 (variable combo length)

## Testing

Verify with debug mode enabled (Debug Adjust checkbox in GUI):
```
[Cmd] JumpSplashF (JUMP_ATTACK) at (0.500, 0.135)
```

What to check:
- JumpSplashF consistently produces movement (no swallowed flash jumps)
- Post-skill Y-position is correct (not on wrong platform)
- No excessive delays between commands (check timestamp gaps)
- Grounded check exits quickly when character is already grounded (~50ms)

## Related

- [movement-improvements.md](movement-improvements.md) §24 — Precision Trio (sub-pixel, high-res timer, dead-band)
- [x-axis-oscillation-analysis.md](x-axis-oscillation-analysis.md) — Root cause analysis of positioning issues
- `src/common/command_timing.py` — Within-command timing helpers (still used for sub-action gaps)
- `src/common/timing.py` — Performance profile multiplier system
