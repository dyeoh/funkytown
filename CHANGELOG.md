## v1.37.0 (2026-07-11)

### Feat

- **updater**: pull content updates from git and hot-reload
- **bot**: consume routine reloads on the bot thread
- **login**: persist and expose auto-login enable flag
- **orchestrator**: use dedicated post-bump script for defensive deployment
- **version**: add legacy tag support for raw number tags
- **orchestrator**: add post-bump hooks for automatic VM deployment
- **server**: synchronize IDLE state with closed game window and enforce auto-launch
- **login**: implement unattended auto-relogin and maintenance waiting
- **server**: implement auto-launcher and daisy-mem event integration
- **command_books**: optimize Kanna, WH, and Hayato farming loops

### Fix

- **ci**: install nodejs so the checkout action can run
- **ci**: use ubuntu-latest runner label instead of docker
- **input**: fall back to win32 mouse on Hyper-V

### Refactor

- **api**: replace control API with read-only status server
- **api**: remove MCP proxy, memory client, and push-deploy hooks

### Perf

- **movement**: remove event bus and per-step synchronous emits

## v1.36.0 (2026-06-13)

### Feat

- **version**: add legacy tag support for raw number tags
- **orchestrator**: add post-bump hooks for automatic VM deployment
- **server**: synchronize IDLE state with closed game window and enforce auto-launch
- **login**: implement unattended auto-relogin and maintenance waiting
- **server**: implement auto-launcher and daisy-mem event integration
- **command_books**: optimize Kanna, WH, and Hayato farming loops
- **api**: replace git self-update with deploy API
- **devices**: HWID persistence and auto-rescan on device ID shift
- **scripts**: add VM monitor and deploy-autostart helpers
- **api**: extend /config endpoint with credentials and preset
- **login**: add LOGIN_USERNAME/LOGIN_PASSWORD env var fallback
- **config**: persist active preset across restarts
- **api**: add login action to run-action endpoint

### Fix

- **mcp**: update funkytown host IPs to internal network
- **capture**: broaden bettercam init exception catch
- **gui**: rate-limit CursorSafety moves to 0.3s minimum
- **interception**: safe print for cp1252 VM consoles
- **api**: return 400 on malformed JSON instead of unhandled crash

### Refactor

- replace .env with JSON settings, split GUI, add movement stats

## 1.35.0 (2026-02-22)

### Feat

- **skills**: add /feature-dev and /improve workflows

## 1.34.0 (2026-02-21)

### Feat

- **mcp**: add funkytown2 server config for second VM
- **movement**: add telemetry events and adjust accuracy fixes
- **rune**: add multi-strategy local solver with API fallback
- **input**: improve win32 mouse reliability on Hyper-V

### Fix

- **cash-shop**: use named constants for click delays

## 1.33.1 (2026-02-21)

### Fix

- **wh**: swap ROPE/JAGUAR_RUSH keys and remove unused Teleport command

## 1.33.0 (2026-02-21)

### Feat

- **input**: add win32 mouse fallback for Hyper-V synthetic devices

## 1.32.0 (2026-02-21)

### Feat

- **api**: add load_preset action for programmatic preset loading
- **consumables**: meso cap rotation tracking and buff icon verification

## 1.31.0 (2026-02-21)

### Feat

- **mcp**: add run_action, run_command tools and frame_coords click support

## 1.30.2 (2026-02-21)

### Fix

- **devices**: apply frozen device IDs from project config on startup

## 1.30.1 (2026-02-21)

### Fix

- **interception**: robust device config path resolution

## 1.30.0 (2026-02-21)

### Feat

- **consumables**: centralized potion manager + remove stage fright

## 1.29.2 (2026-02-20)

### Refactor

- **assets**: restructure flat asset folder into organized hierarchy

## 1.29.1 (2026-02-20)

### Fix

- **ardent**: reset timer on abort to prevent infinite retry loop

## 1.29.0 (2026-02-20)

### Feat

- **devices**: HWID-based device ID persistence across restarts

## 1.28.0 (2026-02-20)

### Feat

- **notifier**: add stray window detection and post-revive cleanup

## 1.27.0 (2026-02-20)

### Feat

- **api**: add self-update tools for remote code push and restart

## 1.26.0 (2026-02-20)

### Feat

- **notifier**: bulletproof midnight and max-meso swap flows

## 1.25.0 (2026-02-20)

## 1.24.0 (2026-02-20)

### Feat

- **api**: enable network access for remote VM bots
- **events**: wire event_bus.emit() across core modules

## 1.23.0 (2026-02-20)

### Feat

- add API server, MCP bridge, and event system

### Fix

- removed unused fountain skill from lumi

### Refactor

- remove docs, agent prompts, and stale refs

### Perf

- **adjust**: calibrate decel, margin scale, and entry settle

## 1.22.2 (2026-02-17)

### Fix

- **adjust**: revert dead-band to 1.5x quantum to stop oscillation

### Perf

- **adjust**: fix dead-band/tolerance mismatch and VM-safe stuck detection

## 1.22.1 (2026-02-17)

### Fix

- **notifier**: preserve login state when alerting on disconnect

## 1.22.0 (2026-02-17)

### Feat

- **rune-solver**: add base64 PNG image encoding for API solver

### Fix

- **login**: select correct character slot based on active preset
- **game**: add click verification to character swap and cash storage

## 1.21.1 (2026-02-16)

### Fix

- **capture**: recreate DXFactory singleton between bettercam retries

## 1.21.0 (2026-02-16)

## 1.20.9 (2026-02-16)

### Feat

- **login**: add disconnected dialog template

### Fix

- **capture**: retry bettercam DuplicateOutput during construction

## 1.20.8 (2026-02-16)

### Fix

- **capture**: handle bettercam E_INVALIDARG on Hyper-V VMs

## 1.20.7 (2026-02-16)

### Fix

- **capture**: patch BetterCam.__del__ to suppress AttributeError

## 1.20.6 (2026-02-16)

## 1.20.5 (2026-02-16)

### Fix

- **capture**: release bettercam camera before interpreter shutdown
- **notifier**: add retries for exposed dialog detection

## 1.20.4 (2026-02-15)

### Fix

- **rune**: revert timing changes — double interact was the root cause

## 1.20.3 (2026-02-15)

### Fix

- **rune**: press interact once and remove redundant release_all_keys

## 1.20.2 (2026-02-15)

### Fix

- **rune**: release held keys after interact and increase solve retries
- **rune**: increase post-interact delay for slower machines

## 1.20.1 (2026-02-15)

### Fix

- **rune**: increase wait times for arrow UI to render on slower machines

## 1.20.0 (2026-02-15)

### Feat

- **capture**: auto-fallback to next backend on repeated screenshot failures

## 1.19.1 (2026-02-15)

### Fix

- **detection**: guard against None window and template-size mismatch in matchTemplate

## 1.19.0 (2026-02-15)

### Perf

- **movement**: improve micro-walk accuracy with adaptive margins and self-calibrating deceleration

## 1.18.16 (2026-02-15)

### Feat

- **disconnect**: handle disconnected dialog on login screen

### Fix

- **input**: prevent cursor blocking and NoneType crash in PIN keyboard

### Refactor

- improve code quality across core modules and command books

## 1.18.15 (2026-02-13)

### Refactor

- **movement**: add Adjust class vars, key safety, eliminate boilerplate

## 1.18.14 (2026-02-13)

### Fix

- **movement**: key leak in micro-walk, faster stuck detection, remove pala Upper Charge from step

## 1.18.13 (2026-02-13)

### Fix

- **movement**: eliminate step vertical dead zone and rope overshoot

## 1.18.12 (2026-02-13)

### Fix

- **adjust**: defer X walks for rope overshoot and Y drift

## 1.18.11 (2026-02-12)

### Perf

- **movement**: replace sliding-window velocity with EMA estimator

## 1.18.10 (2026-02-12)

### Fix

- updated pala routine

## 1.18.9 (2026-02-12)

### Fix

- **adjust**: eliminate over-adjusting after rope jump lands at target

### Refactor

- **timing**: remove VM scaling and adaptive profiling\n\nReplace AdaptiveTiming with fixed timing constants. All systems\nuse the same values — no auto-detection, no VM multiplier, no\nlow-power mode. Removes PERFORMANCE_PROFILE and LOW_POWER_MODE\nfrom .env.sample, timing.multiplier references from capture,\ncommand_timing, components, and main startup banner.">

### Perf

- **movement**: implement accuracy improvements\n\n- Promote velocity prediction constants (_DECEL_TIME, _STOP_MARGIN,\n  _VELOCITY_WINDOW) to class-level on Adjust for per-class override\n- Add _POSITION_LATENCY (15ms) to compensate for capture pipeline\n  staleness in velocity-based predictive stopping\n- Promote _PIXEL_QUANTUM and _DEAD_BAND to class-level constants\n- Tighten rope monitoring: STOPPED_REQUIRED 3→2, NEAR_TARGET 0.035→0.025,\n  reach tolerance 25%→20%, stopped-time floor 80ms→60ms, settle 100ms→80ms\n- Tighten post-vertical stabilization: required_stable 4→3, poll 50ms→40ms,\n  settle 150ms→120ms\n- Update movement.md with per-class tuning docs and fixed-timing tables">

## 1.18.8 (2026-02-12)

### Fix

- updated pala routine

## 1.18.7 (2026-02-12)

### Fix

- **pala**: remove redundant adjust point and fix SolJanus platform targeting

## 1.18.6 (2026-02-12)

### Fix

- **capture**: add mss fallback for WGC runtime failures\n\nWhen _CAPTURE_BACKEND was 'wgc' (selected at import time), the\n_create_backend() method had no try/except around start(), so a\nDirectX error from start_free_threaded() crashed the entire\ncapture thread with no recovery. This happened on a Hyper-V VM\nwhere WGC imported successfully but failed at runtime with\n\"DirectX error: Windows API Error: Unspecified error (0x80004005)\".\n\nFixes:\n- Wrap WGC direct path in try/except with mss fallback\n- Broaden bettercam→WGC fallback catch from (ImportError, OSError)\n  to Exception (DirectX errors are generic Exceptions)\n- Extract _fallback_to_mss() helper to DRY all three fallback paths\n- Fix latent NameError in else branch (bare mss.mss() when mss\n  wasn't the import-time backend)"

## 1.18.5 (2026-02-12)

### Fix

- **world_map**: use bookmark header for slot click positioning\n\nThe v1.17.6 change switched _detect() from BOOKMARK_HEADER to\nBOOKMARK_ICON for open/close detection, but travel_to_bookmark()\nwas also calling _detect() to anchor the first bookmark slot\nclick. The 32px Y offset was calibrated for the header position,\nnot the icon (which sits at the top of the world map UI), causing\nclicks to land far above the actual bookmark entries.\n\nFix travel_to_bookmark() to explicitly use BOOKMARK_HEADER via\ndetect_template() for click positioning, keeping _detect() with\nBOOKMARK_ICON for its intended open/close state detection role.\n\nAlso removes unused adaptive_sleep import."

## 1.18.4 (2026-02-12)

### Fix

- **capture**: centralize BGRA→BGR conversion at capture source\n\nbettercam outputs BGRA but the entire codebase assumes BGR. The previous\nfix only patched filter_color, missing 9+ other cv2 call sites\n(get_gray_frame, click_verify, ui_interaction, rune_solver, etc.).\n\nConvert once in screenshot() so all downstream code works uniformly:\n- Add BGRA→BGR conversion in capture.py screenshot()\n- Revert per-function BGRA guards in utils.py (no longer needed)\n- Update rune_solver.py for BGR input (was assuming BGRA)\n- Update capture.md with new pipeline step

## 1.18.3 (2026-02-12)

### Fix

- **detection**: handle BGRA frames in color filtering\n\nbettercam captures in BGRA (4 channels) but filter_color assumed BGR\n(3 channels). The cv2.COLOR_BGR2HSV call on a 4-channel image threw\nan OpenCV exception that killed the notifier thread, preventing all\nsubsequent rune and player detection.\n\n- Add BGRA→BGR conversion in filter_color before HSV conversion\n- Add try/except around notifier handler calls to prevent thread death\n- Add minimap validity guards before color filtering after revive\n- Update detection.md and modules.md with BGRA handling notes

## 1.18.2 (2026-02-12)

### Fix

- **notifier**: guard against corrupted frames crashing thread\n\nCopy frame before processing to avoid race with capture thread.\nWrap cv2.cvtColor in try/except so a bad frame skips the iteration\ninstead of killing the notifier thread (and rune detection with it).

## 1.18.1 (2026-02-12)

### Fix

- **capture**: add runtime validation for bettercam on Hyper-V VMs

## 1.18.0 (2026-02-12)

### Feat

- **capture**: add windows-capture WGC as mid-tier capture backend\n\nAdded 3-tier capture chain: bettercam (DXGI DD) → windows-capture\n(WGC) → mss (GDI BitBlt). On Hyper-V GPU-PV VMs where bettercam\nfails, windows-capture uses the Windows Graphics Capture API via\nthe DWM compositor, providing ~240+ FPS vs mss's ~75 FPS.\n\nAdded _WGCCamera adapter class that wraps WGC's callback-based API\ninto bettercam's synchronous grab(region=) interface. Uses monitor\ncapture so coordinate systems are identical across all backends.\n\nAlso fixed camera re-creation spam: camera is now created once\nbefore the main loop instead of on every calibration cycle,\neliminating bettercam singleton warnings and mss teardown churn."

### Fix

- **capture**: add mss fallback for Hyper-V GPU-P VMs\n\nbettercam uses DXGI Desktop Duplication which requires full D3D11\nsupport. Hyper-V GPU-P (GPU Partitioning) uses a paravirtualized\ndriver that doesn't support DDA, causing DXFactory() to crash with\n\"NULL COM pointer access\" at import time.\n\nCapture now tries to import bettercam first and falls back to mss\nwhen it fails. The screenshot() method handles both backends\ntransparently. Print at startup shows which backend was selected.\n\nAlso updated detection.py test block and re-added mss to\nrequirements.txt as a required fallback dependency.

## 1.17.7 (2026-02-12)

### Refactor

- **deps**: swap mss→bettercam, pygame→miniaudio, keyboard→GetAsyncKeyState\n\nReplace three dependencies with lighter, faster alternatives:\n\n1. mss → bettercam: DXGI Desktop Duplication capture (~240Hz ceiling,\n   ~3-5ms latency vs GDI BitBlt ~75Hz, ~8-12ms). Returns native numpy\n   BGRA arrays. Removed CAPTUREBLT hack and mss context managers.\n\n2. pygame → miniaudio: Lightweight C audio library (~1MB vs ~30MB SDL).\n   New _AudioPlayer class wraps miniaudio with load/play/stop/volume API.\n   Daemon thread playback, supports MP3/WAV/OGG/FLAC via WASAPI.\n\n3. keyboard → ctypes GetAsyncKeyState: Eliminates system-wide\n   WH_KEYBOARD_LL hook entirely. New src/common/key_state.py provides\n   is_pressed() and read_key() using Win32 API (~0.001ms per call,\n   zero hooks, zero dependencies). Removed keyboard.unhook_all()\n   cleanup — no hooks to clean up.\n\nRelated: docs/dependency-optimization.md

## 1.17.6 (2026-02-12)

### Fix

- **notifier**: remove hash pre-screen from death detection\n\nThe dHash pre-screen compared the center ROI hash against the\nrevive template hash, but these images are fundamentally different\n(full screen region vs small button template). The Hamming distance\nvaried with map background, causing false negatives on maps like\nArdentmill where the background shifted the hash beyond the\nmax_distance=10 threshold.\n\nDeath detection is safety-critical. The template matching on the\ncenter ROI costs only ~0.3-0.5ms per 50ms cycle (~1% CPU), making\nthe hash optimization unnecessary for this check."
- **world_map**: use bookmark icon for open detection and close verification\n\nSwitch _detect() from bookmark header to bookmark icon template,\nwhich reliably indicates the world map is open regardless of\nwhich tab is active. Update _ensure_closed() to check bookmark\nicon visibility and retry ESC up to 5 times to guarantee the\nworld map is dismissed after teleporting.

## 1.17.5 (2026-02-12)

### Fix

- **notifier**: prevent ardent during revive, add disconnect detection, clean up notifier\n\nRefactored notifier._main() from 200+ line monolith into named handler\nmethods for each detection responsibility (_handle_revive, _handle_black_screen,\n_handle_rune, etc.).\n\nFixed ardent/revive race condition:\n- visit_ardent() now checks state == ENABLED before setting ARDENT\n- travel_to_ardent() checks can_visit_ardent() before and after opening menu\n- Post-revival ardent timer reset prevents immediate re-trigger\n\nAdded server disconnect detection after black screen:\n- After black screen clears, checks world_map_icon for in-game state\n- If not in game, checks for LOGIN_BUTTON template (login screen)\n- Retries login detection after 2s delay for slow transitions\n- Sets LOGIN state and alerts on disconnect detection"

## 1.17.4 (2026-02-12)

### Fix

- **movement**: prevent hang from infinite A* loop and teleport-away waste\n\nAdded visited set and 200-iteration cap to Layout.shortest_path() A*\nloop. Without deduplication, dense quadtrees caused unbounded re-expansion\nof nearby nodes, hanging the bot indefinitely after [Cmd] Move.\n\nAdded teleport-away detection in Adjust._handle_y_adjustment(): if\nposition error more than doubles after vertical move (and exceeds 0.15),\nabort immediately instead of wasting all 8 steps walking back.\n\nFixed misleading _post_rope_x_correction log that said \"error X < 2×\ntolerance\" when the actual skip reason was wrong platform Y or no steps.\n\nRemoved unused d_x parameter from _handle_y_adjustment (code-simplifier).\n\nCloses: §32, §33 in movement-improvements.md"

## 1.17.3 (2026-02-12)

### Fix

- layout unpickling error fixed
- **movement**: guard config.layout access against None\n\nRace condition: reloading a routine mid-run calls routine.clear()\nwhich sets config.layout = None on the GUI thread, while the bot\nthread is still executing Move.main() or Teleport.main(). The bot\nthen hits config.layout.add() or .shortest_path() and crashes with\nAttributeError: 'NoneType' object has no attribute 'add'.\n\nAdded None guards at all 5 config.layout access points in\ncomponents.py (Move.main path/add calls, Teleport.main add call,\nAdjust._get_rope_search_target layout search)."

## 1.17.2 (2026-02-12)

### Fix

- **adjust**: improve rope search walk distance and add exhaustion handling\n\nRope Connect fails at certain X positions due to map geometry (no valid\ntarget above). The search walk recovery was insufficient:\n- Single _micro_walk covered only ~0.1 distance (1s cap)\n- Only 1 search walk allowed\n- After exhaustion, rope failures cycled until step budget ran out\n\nFixes:\n- Multi-segment search walks (up to 3 segments per search, ~0.3 total)\n- Increased _MAX_ROPE_SEARCH_WALKS from 1 to 2\n- Added _MAX_TOTAL_ROPE_FAILURES (8) hard limit to stop cycling\n- Added exhaustion acceptance when all search walks depleted\n- Track _total_rope_failures across full Adjust lifetime\n\nRelated-to: movement-improvements.md §31"

### Perf

- **detection**: add frame differencing, perceptual hash, and rune frame crop\n\nThree CV pipeline optimizations to reduce CPU usage:\n\n1. Frame differencing pre-screen (utils.minimap_changed): fast absdiff\n   check skips ~70-90% of template matches on static minimap frames.\n   Saves ~17ms/sec of CPU.\n\n2. Perceptual hash (dHash) pre-screen for UI presence detection:\n   revive, unable CC, and end chat checks use 64-bit hash comparison\n   (~0.05ms) before running full template match (~0.3-0.5ms).\n   10-20x faster for the common case (element not present).\n\n3. Rune solver: replaced PIL ImageGrab.grab() with direct crop from\n   config.capture.frame, eliminating a redundant GDI BitBlt (~3-6ms)\n   and removing PIL/ctypes/win32gui imports from the module."

## 1.17.1 (2026-02-11)

### Fix

- **adjust**: add delay after mobbing key release before rope\n\nClasses with held mobbing keys (Len's Plum Blossom, WH's WAB) failed\nto rope upward because the game was still processing the skill\nanimation when rope was pressed immediately after key release.\n\nAdded a conditional input_registration delay (~50ms) between\nrelease_all_mobbing_keys() and _move_up() in _do_vertical_move().\nOnly applies when keys were actually released (zero impact on\nclasses without mobbing keys).\n\nrelease_all_mobbing_keys() now returns True when it physically\nreleased keys, enabling the conditional delay.\n\nRelated-to: movement-improvements.md §30"

## 1.17.0 (2026-02-11)

### Feat

- **rune**: color-agnostic local arrow detection\n\nReplaced red→green-only gradient tracing with two-strategy\ncolor-agnostic detection that handles arrows of any color:\n\n1. Generalized gradient tracing — accepts any saturated/bright\n   pixel, traces smooth hue transitions in all 4 directions,\n   uses signed cumulative hue change for direction inference\n   with circular hue wraparound handling.\n\n2. Contour-based fallback — saturation/brightness masking with\n   morphological cleanup, contour moment analysis to determine\n   direction from centroid offset vs bounding box center.\n\nAlso fixes scan region (was starting at row 150 of ~228-row\ncropped image) and adds step=2 scanning with early exit for\nperformance.\n\nBased on research from qlvbrknp/maple-bot and tanjeffreyz/auto-maple.

### Fix

- **rune**: revert API payload to img.tolist() format for server compatibility\n\nThe refactored _solve_api() sent base64-encoded PNG but the API server\nat 172.16.11.230:8001 still expects raw numpy arrays as nested JSON\nlists, causing 422 Unprocessable Entity errors.\n\nReverted to img.tolist() format. Removed unused base64 and io imports.\nTODO: migrate API server to accept base64 PNG for ~50-100x smaller\npayloads and ~2s latency improvement."

## 1.16.0 (2026-02-11)

### Feat

- **bot**: show error dialog when command book fails to load

## 1.15.5 (2026-02-11)

### Feat

- **calibration**: make device calibration window always appear on top
- **rune**: extract rune solvers to module with configurable API/local toggle\n\nExtracted runesolver3() and find_arrow_directions() from bot.py into\nsrc/modules/rune_solver.py with unified solve_rune() dispatcher.\nLocal CV solver preserved as configurable alternative (not deleted).\n\nChanges:\n- New src/modules/rune_solver.py with API and local CV backends\n- GUI radio toggle in Automation panel (API default / Local CV)\n- Persisted via Configurable settings\n- bot.py reduced from 775 to 457 lines (-318 LOC)\n- Deleted 80 LOC commented-out load_commands (M1)\n- Deleted __main__ test block\n\nAlso includes previously staged C3+C4:\n- C3: Decomposed Adjust.main() into 10 focused methods\n- C4: Consolidated _wait_for_y_stable() into movement.py\n\nRelated: docs/rune-solver-module.md, docs/refactoring-research.md"

### Perf

- **startup**: skip HWID scan when saved device values exist
- **bot**: encode runesolver3 payload as base64 PNG\n\nReplaced img.tolist() JSON payload (~5-10 MB) with base64-encoded PNG\n(~50-100 KB) for 50-100x bandwidth reduction and ~2s latency\nimprovement per rune solve. Removed unnecessary async/asyncio.run()\nwrapper since runesolver3 uses synchronous requests.post(). Removed\nunused numpy array conversion.\n\nAdded codebase analysis report and refactoring research docs\ncovering 10 CRITICAL, 16 MEDIUM, 12 LOW findings across 65+ files\nwith 4-phase implementation plan (~1,225-1,275 LOC removable).\n\nCloses: C1, M5 in docs/refactoring-research.md

## 1.15.4 (2026-02-11)

### Fix

- **cash-shop**: restore state before equipping pets after exit

## 1.15.3 (2026-02-11)

### Fix

- **cash-shop**: verify tab clicks and add inter-pet delay for pet equip/unequip\n\nPet tab and Cash tab selection now use verified_interception_click\ninstead of raw operational_click. If a tab click fails (driver-level\ndrop), the operation aborts early instead of clicking wrong positions\nfor all pets.\n\nAdded _SERVER_DELAY between each pet double-click to let the server\nprocess the action before the next one fires. Individual pet click\nfailures are now logged with warnings.\n\nPreviously, a single dropped tab click caused ALL pet equip/unequip\nto silently fail because the wrong tab was displayed."

## 1.15.2 (2026-02-10)

### Fix

- **cash-shop**: revert storage/inventory buttons to raw interception\n\nMove to Cash Storage and Move to Inventory buttons don't need\nverified clicks. Only pet equip/unequip slots and item grid\nselections use verification.

## 1.15.1 (2026-02-10)

### Fix

- **cash-shop**: limit verified clicks to pet/item operations only\n\nRevert tab and filter navigation clicks back to raw interception\ncalls with fixed delays. Verified clicks now only apply to:\n- Pet equip/unequip slots\n- Item selection in inventory/storage grids\n- Move to Cash Storage / Move to Inventory buttons"

## 1.15.0 (2026-02-10)

### Feat

- **click-verify**: add ROI pixel-change click verification for pets/storage\n\nAdded src/common/click_verify.py with cursor-excluded MAD + 2-frame\ndebounce to verify clicks caused visual change. Replaced all\nfire-and-forget interception grid clicks in cash_shop.py with\nverified_interception_click() that retries up to 3 times on failure.\n\nCovers: pet equip/unequip, cash storage store/retrieve, tab clicks.\nExits early on success (faster than fixed delays), retries on failure.\n\nRelated-to: docs/click-verification-system.md"

### Fix

- **click-verify**: crop ROI immediately, release full frame reference\n\nCopy the small ROI from the before-frame immediately on entry and\ndel the full frame reference. Ensures only the 80x80 area around\nthe click position is held during the polling loop, not the entire\ngame window frame."
- **click-verify**: track cursor position in before/after comparison\n\nCapture before-frame BEFORE moving cursor (not after click).\nRecord prior cursor position via GetCursorPos and mask both\nold and new cursor positions in ROI comparison to prevent\nfalse positives from cursor arrival/departure.\nRe-move cursor on retries to handle drift."
- **adjust**: layout-guided rope search walk for dead zone regions\n\nWhen Rope Connect fails repeatedly at an X position (no upper platform\nabove), Adjust now searches the layout graph for known nodes at the\ntarget Y level and walks to the nearest valid rope position. Falls\nback to walking 0.12 toward map center if no layout data exists.\n\nFixes Len failing to rope up on royallib2 left side where the upper\nplatform doesn't extend to X≈0.10-0.20. Previously burned all 8\nAdjust steps (19.8s) on futile rope retries.\n\nNew state: rope_search_walks (max 1), rope_search_pending (suppresses\nP2 X-correction after search walk so P3 can retry rope from new\nposition). Uses _find_rope_search_x() with layout.search() API.\n\nAlso updated AGENTS.md workflow Step 3 with combination evaluation\n(compare A+B combined solutions using comparison tables) and added\nAccuracy to evaluation criteria.\n\nRelated-to: movement-improvements.md §29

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
