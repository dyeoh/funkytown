## 1.14.2 (2026-02-10)

### Fix

- **adjust**: suppress X-correction after failed rope to allow retry from displaced position

## 1.14.1 (2026-02-10)

### Perf

- **capture**: zero-copy frame conversion and high-precision timing\n\nSwitch np.array() to np.asarray() for MSS frame conversion, eliminating\na ~4MB memory copy per frame (~2ms savings benchmarked at 1366x768).\nMSS 10+ exposes __array_interface__ enabling true zero-copy wrapping.\n\nReplace time.time() (15.6ms resolution) with time.perf_counter()\n(100ns resolution) for frame pacing, ensuring consistent 60 FPS\nwith sub-millisecond accuracy when combined with timeBeginPeriod(1).\n\nResearch compared maple-bot's custom GDI DLL approach vs our MSS\npipeline. Both use identical GDI BitBlt primitives; the DLL's only\nadvantage was zero-copy numpy wrapping, which np.asarray now matches.\nCapture speed has negligible impact on movement accuracy (0.01 pixel\nat walk speed) since position quantization and input latency dominate." (#18)

## 1.14.0 (2026-02-10)

### Feat

- login flow implemented (#17)

## 1.13.4 (2026-02-09)

## 1.13.3 (2026-02-08)

### Fix

- **cash_shop**: add server delays to all server-sided click interactions
- **notifier**: prevent unintended ENABLED→IDLE state transitions\n\nTwo bugs caused the bot to go idle without user input:\n\nA) Auto CC set IDLE and pressed channel-change keys but never\n   restored ENABLED. Now uses CHANGING_CHANNELS state, releases\n   keys, waits for black screen to clear, then restores ENABLED.\n\nB) Black screen recovery called toggle_enabled() while still in\n   ENABLED state, toggling to IDLE. Now uses explicit set_state()\n   for deterministic IDLE→travel→ENABLED transitions."
- **interception**: fix extended key scan codes for Delete, Insert, Home, End, PgUp, PgDn\n\nExtended keys used +1024 as an internal marker in KEYBOARD_MAPPING but\nkey_down()/key_up() never stripped it or set the KEY_E0 flag. The raw\nvalue (e.g. 1235 for Delete) was sent as the scan code, which is\nmeaningless to the Interception driver. Additionally, the base values\nwere break codes (make|0x80) rather than make codes.\n\nFix: detect code >= 1024, strip the marker, apply & 0x7F to convert\nbreak→make code, and OR in KEY_E0 in the key state.\n\nAlso fixed:\n- Y/Z scan codes were swapped (QWERTZ values in QWERTY mapping)\n- Added 'caps lock'/'num lock'/'scroll lock' aliases (with spaces)\n- Fixed PrintScreen to use correct extended scan code (0x37 + 1024)\n- Removed duplicate key entries\n\nAffects: bishop, icelight, wh, xbow, viper, shadower, kanna, db

## 1.13.2 (2026-02-08)

## 1.13.1 (2026-02-08)

### Fix

- **movement**: dynamic walk threshold so WH flash jumps between points\n\nMove.WALK_THRESHOLD was a fixed 0.12 that forced continuous walk for\nall distances below it, preventing flash jumps even when the step\nfunction would have used them. Now the step function carries its own\nwalk_threshold attribute (skill_distance * walk_threshold_ratio),\nand Move reads it at runtime via getattr().\n\nThis means Move uses continuous walk exactly when step() would walk\ninternally, and calls step() exactly when it would flash jump or\nteleport. No class ever hits step()'s stuttery _walk() mode.\n\nWH-specific changes:\n- Lowered skill_distance from 0.15 to 0.12 (actual jump distance)\n- Lowered walk_threshold ratio from 0.75 to 0.45 (walk < 0.054)\n- Routine bottom row: 7 points (0.095 spacing) → 5 points (0.150\n  spacing) so each segment gets a flash jump instead of 1.5s walk\n\nEstimated bottom row: 4 flash jumps × 400ms = 1.6s vs 6 walks × 1.5s = 9s."
- **move**: replace walk step cycles with continuous walk\n\nThe Move class was stuttering during horizontal movement because\n_walk() does key_down→150ms→key_up→50ms per call (200ms), plus\nadaptive_sleep(0.1) between steps. Each cycle moves only 0.012-0.016\nunits, requiring 6-8 cycles for 0.08 units = ~1.8s of choppy movement.\n\nAdded _continuous_walk_to() that holds the direction key continuously\nand polls position at 10ms intervals, releasing when target is reached.\nMove.main() now uses continuous walk for distances < WALK_THRESHOLD\n(0.12) and step() only for flash jumps.\n\nPerformance: Walk 0.08 units goes from ~1.8s to ~800ms. Key events\nreduced from 12+ to 2. Step counter consumption reduced from 6 to 1."

## 1.13.0 (2026-02-08)

### Feat

- **debug**: add timing breakdown logs to Point, execute(), and Move

## 1.12.10 (2026-02-08)

### Fix

- **components**: set Wait and Fall to RAW action type

## 1.12.9 (2026-02-08)

### Fix

- **walk**: set Walk ACTION_TYPE to RAW

## 1.12.8 (2026-02-08)

### Fix

- kanna and lumi routines

## 1.12.7 (2026-02-08)

### Fix

- **teleport**: add post-teleport stabilization wait

## 1.12.6 (2026-02-08)

### Fix

- **adjust**: only release mobbing keys for rope (move up), not move down

## 1.12.5 (2026-02-08)

### Fix

- **movement**: limit mobbing release to rope-up only, remove JumpDown from Len routines

## 1.12.4 (2026-02-08)

### Fix

- **movement**: centralize mobbing key release in Command.execute()

## 1.12.3 (2026-02-07)

### Fix

- **len**: release mobbing keys before skill casts\n\nAdded release_all_mobbing_keys/restore_all_mobbing_keys around\nArtfulBlade, ErdaShower, and SolJanus skill casts. Without this,\nPlum Blossom hold state was dropped when skills fired concurrently,\ncausing premature keydown cancellation.\n\nMatches WH's JaguarRush pattern for clean key sequencing."
- **adjust**: add post-walk momentum settle and fix short rope tolerance\n\nAdded _wait_for_x_stable() to Adjust's finally block to prevent\ncharacter drift (~0.010) between Adjust completion and the next\ncommand. Polls X at ~5ms intervals until stable (2 consecutive\nchecks, max ~40ms).\n\nReduced rope_with_monitoring reach_tolerance for short distances\nfrom 0.8/0.4 to 0.25 multiplier. Previously, very short ropes\n(<0.08) cancelled after 20% travel — now requires ~75%, preventing\npremature cancel on platforms one apart.\n\nRelated-to: docs/movement-improvements.md §25"

## 1.12.2 (2026-02-07)

### Refactor

- remove TRANSITIONING state from state machine

## 1.12.1 (2026-02-07)

### Fix

- **ci**: simplify changelog to full history regeneration

## 1.12.0 (2026-02-08)

### Feat

- menu and movement optimisations (#16)
- updated probe phase and drift to use minimal movement

### Fix

- **ci**: fix tag drift from commit --amend and regenerate clean changelog
- **ci**: use grep instead of tomllib for Python 3.10 compat
- **ci**: sync pyproject.toml version to latest tag and harden CI pipeline

## 1.11.0 (2026-02-04)

### Feat

- updated default keys for viper

## 1.10.0 (2026-02-04)

### Feat

- changed default keybindings

## 1.9.0 (2026-02-04)

### Feat

- added landing stabilisation check
- dont wait for hardware input

## 1.8.0 (2026-02-04)

### Feat

- upgraded ui + optimised adjust functions (#15)

## 1.7.0 (2026-02-04)

### Feat

- updated gui to gruvbox theme and improved dpi scaling (#14)

## 1.6.0 (2026-02-04)

### Feat

- adaptive movement updates (#13)

## 1.5.2 (2026-02-04)

### Fix

- twin offset when equipping pet (#11)

## 1.5.1 (2026-02-04)

## 1.5.0 (2026-02-04)

### Fix

- fixed eq pet offset

## 1.4.2 (2026-02-04)

### Feat

- new grid detection fix for pet retrieval

## 1.4.1 (2026-02-04)

### Fix

- equip pets handle 4-column grid wrapping
- equip pets offset for twin coupons

## 1.4.0 (2026-02-04)

### Feat

- **ci**: auto-generate changelog and prepend to existing

### Fix

- **ci**: fetch tags and improve bump detection
- bugfix for twin coupon default settings crash (#10)

## 1.3.1 (2026-02-04)

### Feat

- smooth out walk time
- created extensible adjust class for consolidating movement patterns

## 1.3.0 (2026-02-03)

### Feat

- shad delay updates to fix fj issues

## 1.2.0 (2026-02-03)

### Feat

- ci auto bump release

## 1.1.1 (2026-02-03)

### Fix

- **ci**: split bump, push, and release into separate steps for reliability

## 1.1.0 (2026-02-03)

### Feat

- added twin coupon functionality
- optimise templates
- added grace period after leaving revive state to avoid false triggers
- wait black screen added to revive
- handle black screen race condition
- fixed black screen check
- updated remaining bot states
- fixed status initialiasing values from state manager instead
- updated bot states
- removed ardent manager as a thread
- moved logic for travelling back into the black screen handler
- fixed ardent state machine
- dont run black screen check if in ardent loop
- close ardent windows if dead
- created ardent module
- added xbow romanticdrive5vac

### Fix

- **ci**: configure git identity for automated commits
