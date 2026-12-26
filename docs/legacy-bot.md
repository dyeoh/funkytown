# The legacy bot

The legacy bot (`main.py`, `src/`, `resources/`) runs the fleet until the cutover (roadmap R7). It takes bug fixes only, and the rules for those fixes are in the README (section "Fixing the legacy bot"). This page says how it runs and how its code is put together, so a fix lands in the right place.

## Running it
You need Windows 10 or 11, Python 3.11 with `uv`, the [Interception driver](https://github.com/oblitum/Interception), and MapleStory in windowed mode.

1. Clone the repository and run `uv sync`.
2. Run `uv run python create_shortcut.py`. It installs the Interception driver if it is missing (asking for admin rights) and makes a desktop shortcut. A freshly installed driver loads only after a reboot; the script offers a reboot, or disabling and re-enabling the keyboard and mouse devices instead (this briefly interrupts input).
3. Start the bot with `uv run python main.py` (or the shortcut). In Settings, Devices, the calibration popup finds the keyboard and mouse device IDs.
4. Pick a preset (command book and routine), then start.

Default hotkeys (changeable in the settings):

| Key | Action |
|---|---|
| F10 | Start or stop |
| F6 | Reload the routine |
| F7 | Record the position |
| F8 / F9 | Store / retrieve pets |
| F5 | Travel and start |
| F4 | Swap to the next character |
| F3 | Log in |

**Troubleshooting**
- *Interception device not found:* the driver needs a reboot after it is installed; then calibrate the devices again.
- *Inputs do nothing:* run as administrator, and check the device IDs.
- *The window opens but nothing happens:* the capture is waiting for the game window; the Logs tab says so.
- *Slow on a VM:* use the `VM` timing profile (below); flash-jump classes can add `flash_jump_gap=0.09`.

## Layout
```
src/
├── command_book/     # Loads each class's skills
├── common/           # Config, timing, input, movement, CV helpers
│   ├── config.py         # Global shared state
│   ├── local_settings.py # JSON settings (.settings/config.json)
│   ├── movement_state.py # In-memory movement telemetry and session stats
│   └── interfaces.py     # Configurable base (pickle persistence)
├── detection/        # Rune model, template matching
├── game/             # In-game controllers (menus, Cash Shop, Ardent, PIN, storage, ...)
├── gui/              # tkinter GUI, Gruvbox theme
│   ├── window_manager.py  # Geometry, resize, drag, DPI scaling
│   ├── title_bar.py       # Dark title bar with its controls
│   ├── system_tray.py     # Tray icon and menu
│   └── settings/          # Presets, devices, login, automation toggles
├── login/            # Login flow
├── modules/          # Bot, Capture, Listener, Notifier, RuneSolver, GUI,
│                     # StatusServer (read-only), Updater (git pull)
└── routine/          # Components, Layout (A* pathfinding), routine loader

resources/
├── command_books/    # One file per class; _template.py to start a new one
├── keybindings/      # Key configuration per class
├── layouts/          # Map platforms and edges
└── routines/         # Routines per class (CSV)
```

## Settings
Settings live in `.settings/config.json` (moved from `.env` on first run). `.settings.sample/` holds an example.

```json
{
  "presets": {
    "1": {"command_book": "kanna", "routine": "lowerlevel3loot", "auto_ardent": true},
    "2": null
  },
  "notifications": {"sms_enabled": false, "char_name": ""},
  "rune_solver": {"base_url": "http://127.0.0.1:8001"},
  "api_server": {"enabled": true, "host": "0.0.0.0", "port": 8377},
  "updater": {"enabled": false, "interval_sec": 300, "auto_restart": false}
}
```

- Optional, under `"lie_detector"`: `"name_list": false` makes the Lie Detector type the networks' own reading instead of the one weighed by NPC and monster names; `"paths_tracker": false` plays the figure minigame with the older filter tracker instead of the path tracker. Both are on by default. `"text_check": true` makes the notifier ignore a confirmed starburst sighting whose text is not the notice's (`src/detection/starburst_text.py`); it is off by default, and the text score is then only recorded.
- Optional, under `"consumables"`: `"wealth_key"` (default `"y"`) and `"union_meso_key"` (default `"7"`) are the keys of the two consumables the bot presses for every class, right after the class's own buffs, each about every 30 minutes and not once the daily meso cap is reached. A command book whose character has them elsewhere names its own (`WEALTH` or `WEALTH_POTION`, `UNION_MESO` in its `Key` class), and an empty setting turns one off. Nothing else is pressed: the EXP buff, the mush buff, double EXP and union luck were dropped on 2026-12-25.
- Environment overrides for the VMs: `FUNKYTOWN_API_HOST`, `FUNKYTOWN_API_PORT`, `FUNKYTOWN_UPDATER=1`.
- Timing profiles scale every delay (`src/common/timing.py`): `HIGH_END` 1.0x, `MEDIUM` 1.5x, `LOW_END` 2.5x, `VM` 3.5x.

## Status server (read-only)
A standard-library HTTP server (`src/modules/status_server.py`) that answers GET only, so it cannot change the bot's state. Turn it off with `api_server.enabled: false`.

| Path | What it returns |
|---|---|
| `/status` | Bot state, player position, routine |
| `/screenshot` | The current frame as JPEG (`?region=x,y,w,h&quality=N&format=json`) |
| `/minimap` | The current minimap as PNG |
| `/logs` | Session log lines (`?lines=N`) |
| `/movement` | Movement state now |
| `/movement/stats` | Movement statistics for the session |
| `/movement/history` | The last N finished movements |
| `/movement/analysis` | Accuracy per movement type |
| `/version` | App version and git revision |
| `/memory` | Free memory, commit charge, and the programs using most memory (`?top=N`) |

## Updates on the VMs
Content reaches the VMs by `git pull` (`src/modules/updater.py`, enabled on VMs only); no model is involved.
- A change to `resources/` only is reloaded during the farm through `Bot.request_reload()`, taken at the bot loop boundary, the same path as the reload hotkey.
- A code change writes `.update_pending` and waits for a manual restart. `updater.auto_restart` lets the bot restart itself when it is idle or at the login screen.

Deploys are moving to bundles (ADR-0011); see `docs/runbooks/vm-deploy.md`.

## How the code is put together
- **Bot states:** one `BotState` enum (`src/common/bot_state.py`) says what the bot is doing, from client start and login to farming, Ardent, the Cash Shop, reviving and changing channels.
- **In-game controllers** (`src/game/`): each declares `VALID_STATES`, the bot states in which it may open; the base class checks this in `open()` and, in any other state, prints why and does not open.
- **Command books** (`resources/command_books/`): a `Key` class with the bindings, a movement `step` built by a factory (`teleport_step_factory`, `flash_jump_step_factory`, with a custom vertical skill where the class has one), and one `Command` subclass per skill. Each skill sets an `ACTION_TYPE`; the timing for each type is in one place (`src/common/action_types.py`). A new class starts from `_template.py` and adds its key file in `resources/keybindings/`.
- **Routines and layouts:** a routine is a list of points, each with the commands to run there (`src/routine/components.py` holds the 11 base commands); a layout holds a map's platforms and edges for A* pathfinding.
- **Input:** `src/common/vkeys.py` is the adapter over `maple_input` (the Interception backend and its `KeyGuard`) and keeps the old function names.
- **Rune solver:** `src/modules/rune_solver.py` is the adapter over `maple_solver.rune` (the YOLO network, checked against `assets/models.toml`, and the rune service's API, each the other's fallback). It keeps `solve_rune()` and `preload()`, crops the rune area from the capture's frame and reads the mode and the service's address from the settings.
- **Captcha reader:** `src/detection/captcha_solver.py` is the adapter over `maple_solver.captcha` (three networks, checked against `assets/models.toml`, read a run of strip frames and vote; a second answer weighs the readings by the NPC and monster names in `assets/detection/lie_detector/captcha_clip/names.txt`). It keeps `ClipReader`, `Reading`, `crop_strip` and `replay`; the networks load when the `ClipReader` is made, at the import of `src/game/lie_detector.py`. The Lie Detector flow around it is an adapter too (next line).
- **Text Lie Detector:** `src/detection/lie_detector.py` and `src/game/lie_detector.py` are adapters over `maple_solver.lie_detector`: the panel and its strip, the pass notice, which frames go into a reading, the attempts (what to do next) and the answer to type are decided there. The adapters keep every legacy name (`find_panel`, `CaptchaDetector`, `LieDetectorSolver`, `find_pass_notice`, `pass_notice_at`, `lie_detector_solver`, ...) and do what the library may not: take the capture's frames, click, type, park the cursor, wait, read `lie_detector.name_list` and write `logs/captcha/<time>/` with the same events and printed lines.
- **Lie Detector entry notice ("starburst"):** `src/detection/starburst.py` and `src/detection/starburst_text.py` are adapters over `maple_solver.entry_notice`: the stroke picture, the match at every tilt, the text lines, the bars, when the notice is confirmed (`StarburstDetector`), how the clicker follows it (`NoticeTracker`) and the learned text check are decided there, and the history of every rule is in its module texts. The adapters keep every legacy name and signature (the constants, `Starburst`, `score_frame`, `best_match`, `best_of`, `find_starburst`, `StarburstDetector(clock=...)`, `NoticeTracker(tilt, seen)`, `text_score`, `check_refuses`, ...); the detector and the tracker look up the adapter's `score_frame`, `best_match` and `lines_present` at every call, as legacy's did. They load the template through `src/common/templates.py` and the asset registry (pinned in `assets/manifest.json`), read the text weights at `WEIGHTS_PATH` only when they are the file `assets/models.toml` describes (`entry_notice_text`), print the `[Starburst]` lines and read `lie_detector.text_check`. The clicker (`src/modules/starburst_clicker.py`: its clicks, waits, logs and its own rules for when a click counted and when the notice has gone) and the Notifier's handling around it are legacy code that uses those names.
- **Violetta minigame:** `src/detection/violetta_fit.py` and `src/detection/violetta_tracker.py` are adapters over `maple_solver.violetta`: the figure network's input and output, the start slot from the reveal, the window and its cyan buttons, the global fit of a shuffle (one move or two), the two greedy passes behind it and the turns are decided there, and the history of every rule is in its module texts. The adapters keep every public legacy name, each in its own module, and every signature but for a few parameter names (`window` for `window_bgr`, for example; the parity test lists them all, and nobody passes them by keyword) and `TurnResult`'s added field; they read the three sprites with `cv2.imread` (they are not pinned yet), read the network when an `MseaFinder` is made, only when it is the file `assets/models.toml` describes (`violetta_figures`), and print the `[Violetta]` lines. The solver (`src/modules/violetta_solver.py`: finding the window, the clicks, the waits, the round's log) is legacy code that uses those names.
- **Figure minigame:** the modules of `src/detection/figure/` are adapters over `maple_solver.figure`: the lock-on in the countdown, the standby test, the path tracker, the filter tracker with its motion tracker, the choice between the two and the filter taking over when the path tracker raises are decided there, and the history of every rule is in its module texts. Each adapter keeps its legacy module's public names, parameter names and constants. They do what the package may not: read `lie_detector.paths_tracker`, read the standby sprite with `cv2.imread` (it is not pinned yet), time the updates and print the `[FigureSolver] path tracker failed` line. A constant changed in an adapter is not heard, except `pose_filter.SEED`, `paths.MIN_UPDATE_S` and `paths.ANGLE_CHECK`. Attributes of the classes that are named otherwise or gone: `CursorFilter.P` and `MotionTracker.P` are `covariance`, `MotionTracker.tmpl` is `appearance.look`, `PoseFilter.prev_lit` is `letters.prev_lit`, `PathTracker._grays` is `_greys.by_time`; `PoseFilter.lite_top` exists from the start (0.0), not from the first weighing on; the lock finder's tracks are objects, not dicts; private methods that became functions of the package (`PoseFilter._maps`, `_score`, `_neutral`, `_stalled`, `_without_glow`; `MotionTracker._predict`, `_correct`, `_clamp`, `_background`, `_template`, `_white_level` and others) are gone. The solver (`src/modules/figure_solver.py`: finding the window, the mouse, the threads and waits, the frames it hands over, the round's log and result) is legacy code that uses those names.
- **Mobbing keys:** `vkeys.hold_mobbing_key` / `release_mobbing_key`; they are lifted around buffs and runes with `release_all_mobbing_keys` / `restore_all_mobbing_keys`.
- **Capture:** done by `maple_vision` (window capture through WGC, client area, capture-time stamps, read-only frames in a `FrameBuffer`); `src/modules/capture.py` is the adapter, and `config.capture.frames` is the frame buffer to wait on.
- **Minimap and player position:** also `maple_vision` (`maple_vision.minimap`: border finder, calibration, per-map cache in `resources/maps`, marker match), run on the capture worker for every frame. The adapter copies the result into `config.player_pos`, `config.player_sample` and `config.capture.minimap`. To recalibrate, set `config.capture.calibrated = False` (set `force_recalibrate = True` first to measure instead of reading the cache) and wait until it reads True.
- **Cursor:** smooth Bezier paths (`smooth_cursor.py`); a click is verified by a pixel difference in a region (`click_verify.py`).
- **Frames per second:** 60 while farming, 15 when idle.
