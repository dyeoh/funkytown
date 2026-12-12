# Port backlog: legacy hotfixes to carry over

Every fix that lands on the legacy bot (`main`) after a phase's port started must be
carried into the rewrite, with a parity test that runs legacy and new code on the same
input (CONTRIBUTING: "each hotfix also gets a port-backlog issue and a parity test").

Legacy reference: tag `legacy-baseline` = `main` @ `8223feb7` (2026-12-13, #30, #31, #32), the
code the VMs run. Read legacy sources at that tag, not at a branch.

| Hotfix (legacy commits) | Legacy code | Target | Parity test needed |
|---|---|---|---|
| Client error dialog: close it, relaunch (`824c4466`) | `src/login/launcher_screen.py` `find_client_error_dialog`, `src/modules/server_monitor.py` | P6 `watchdogs/disconnect` | a fake `#32770` owned by the client PID gives the same verdict and relaunch |
| Login: OTP re-check after password nag, patcher hang, character-creation guide, v255 world/channel select, relaunch a client closed before login (`814f827e`, `0e70c4c7`, `7b34d466`, `7923ecee`, `3dfa1ee8`) | `src/login/*`, `src/modules/server_monitor.py` | P6 login controllers | replay of recorded login screens: same screen detections and clicks |
| Auto-load the first usable preset at startup (`180f19c7`) | `src/common/config.py` `startup_preset`, `src/gui/view/status.py` | P5 settings / P7 | same preset chosen for the same `.settings` |
| Max meso: windowed hits on recorded-like (JPEG grid-aligned) frames (`0f935aeb`, `1d4dbf84`, `e2dc8c66`) | `src/detection/meso_cap.py`, `Notifier._handle_max_meso` | P6 `watchdogs/meso_rotation` | `tests/fixtures/meso_cap/*` and live captures: same confirm/no-confirm per sequence |
| Load the new preset's command book and routine after a swap (`6c823cc3`) | `Bot.request_preset`, `Notifier._resume_farming` | P6 `watchdogs/meso_rotation` (swap step) | after a swap the agent's routine and minimap calibration follow the new preset |
| Closed-loop horizontal walker trial (`a03cb345`) | `src/common/closed_loop/*` | P5 movement (`port/movement`) | same `SimPlayer` profiles: arrival rate and final error no worse than legacy, no stuck keys |
| Lie Detector: layout detection, false-alarm guard, recording (`0e518c5c`, `76c0958d`, `87a1b5fc`, `a449a8c1`) | `src/detection/lie_detector.py`, `src/game/lie_detector.py`, `Notifier._handle_lie_detector` | P8 | `tests/fixtures/lie_detector/*` plus the Laboratory false-positive frame: same detect / false-alarm verdicts |
| Status reports `daily_limit_reached` (`d0b5ae07`) | `src/modules/status_server.py` | P7 `/v1/status` | contract field present with the same value |
| Capture: a position only for a new WGC image, stamped with its arrival time (`99f09898`) | `src/modules/capture.py` `_same_image_as_last_grab`, `_WGCCamera.frame_info` | P2 `port/capture` (FrameBuffer seq) | repeated image -> no new sample; sample time = image arrival |
| Minimap calibration: provisional before game, cached only while farming, plausibility, wider search, never stall capture (`d4f82dea`, `b909f4ed`, `2e7f5a25`, `95d2269e`) | `src/modules/capture.py` (`in_game`, `farming`, `plausible_minimap`), `src/modules/map_cache.py` | P2 `port/capture` / P1 assets (minimap via WZ) | login, Henesys, covered-corner frames: same accept/reject as legacy |
| Adjust trusts the closed-loop walker: one more X walk at most, WALK_FAILED, fresh allowance after a rope (`037bb5d0`, `f4c412ea`) | `src/routine/components.py` `Adjust`, `src/common/closed_loop/legacy.py` | P5 routine engine (Adjust) | Adjust on HYPERV_HAYATO: one walk median, no drift |
| Hayato remastered command book + `lockeddoorvac` (#27) | `resources/command_books/hayato.py`, `resources/routines/hayato/` | P5 command books | book loads and its commands resolve |
| Page up/down sent under the driver's key names (#31, `b2c014d1`) | `src/common/vkeys.py` | P2 input | the same key names give the same scan codes |
| Input: VM detection from BIOS, per-device self-test, mouse always through Interception, input latency test (#30) | `src/common/vm_detect.py`, `src/common/vkeys.py`, `src/modules/input_latency.py` | P2 input | the same BIOS strings give the same verdict; the self-test reports the same devices |
| Capture: per-minute stats and benchmark, WGC window capture only, torn images counted and not published, docked minimap found by the marker sprite (#30) | `src/modules/capture.py`, `src/modules/capture_stats.py`, `src/modules/capture_bench.py` | P2 `port/capture` | recorded torn and whole images: the same ones are dropped; the same minimap and player position |
| Pet storage with a hidden Shadower: Dark Sight cancelled, equipped-pet dialog answered (#32, `8d00d341`); the check logs its score and a buff bar picture; cash shop loading screen gets 60 s; an abort looks before it presses keys (`f410cbe3`) | `src/game/buff_bar.py`, `src/game/cash_shop.py` | P6 `watchdogs/meso_rotation` (pet step) | recorded buff bars: same clicks; a faked slow load is waited out; no keys on a black screen or in the game world |
| Lie Detector minigames: starburst notice clicker, figure tracker, Violetta shuffle fit, round recording and watch, resume after a pass (#30) | `src/detection/starburst.py`, `src/detection/figure/`, `src/detection/violetta_fit.py`, `src/detection/violetta_tracker.py`, `src/modules/figure_solver.py`, `src/modules/violetta_solver.py`, `src/modules/starburst_clicker.py`, `src/modules/round_watch.py` | P3 solver | recorded rounds: the same clicks and answers |
| Captcha: three networks read 70 frames and vote by joint CTC likelihood (`6c6dc686`) | `src/detection/captcha_solver.py`, `src/game/lie_detector.py`, `assets/detection/lie_detector/captcha_clip/` | P3 solver | recorded strips: the same answers and agreement |
| Rune: the YOLO network inside the bot as ONNX, API as the other mode (`770a98a4`) | `src/detection/rune_model.py`, `src/modules/rune_solver.py`, `assets/detection/rune/` (model in Git LFS) | P3 solver | saved crops: the same directions |
| Login: post-login dialogs routed, login screen confirmed gone, login and Ardent input at 1.0x (#30) | `src/login/*`, `src/game/ardent.py` | P6 login controllers | replay of recorded login screens: same screen decisions |
| Status server: memory readout, debug listing and files, session logs kept on restart (#30, `22a14db3`) | `src/modules/status_server.py`, `src/common/debug_shots.py` | P7 `/v1/status` and debug endpoints | contract fields present with the same values |

When an entry is ported, its parity test merged and green, delete the row in the same PR.
