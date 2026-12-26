# Performance budgets

Generated from `docs/standards/performance.toml` by `python -m maple_devtools.checks --write`. Do not edit. The rules are in `docs/standards/performance.md`.

| Budget | Limit | Status | Phase | What is measured |
|---|---|---|---|---|
| `core.bus.publish` | 50 us | enforced | R0 | One publish to one sync handler and one queue subscriber |
| `core.logging.filtered_debug` | 25 us | enforced | R0 | One debug log call with two fields while the level is INFO |
| `core.timing.deadline_check` | 5 us | enforced | R0 | Deadline.expired plus AbortToken.fired, the pair every wait loop polls |
| `capture.callback` | 3000 us | enforced | R1 | Crop, copy and unwritten-image check of one 1366x768 image inside the capture callback |
| `capture.convert_publish` | 4000 us | enforced | R1 | One worker turn for a 1366x768 image: take it, BGRA to BGR, publish to the frame buffer |
| `vision.player_match` | 3 ms | enforced | R2 | Player marker match on one 237x72 minimap picture |
| `vision.player_match_edge` | 5 ms | enforced | R2 | Player marker match on one 237x72 minimap picture without a whole marker: both searches |
| `vision.minimap_find` | 20 ms | enforced | R2 | One border search of a 683x256 area whose border the cursor has cut (the slow path) |
| `vision.match_region` | 12 ms | enforced | R3 | Multi-hit match of an 82x29 grayscale template in a 683x384 region of a 1366x768 grayscale client |
| `vision.match_sprite` | 40 ms | enforced | R3 | Multi-hit match of an 83x26 BGRA sprite, masked by its alpha, in a 683x384 region |
| `vision.match_frame` | 50 ms | enforced | R3 | Grayscale of a 1366x768 client plus a multi-hit match of a 28x22 template over all of it |
| `input.guard_overhead` | 50 us | enforced | R2 | One key down and up through the KeyGuard on the fake backend: name already resolved, bookkeeping under the lock |
| `input.driver_dispatch` | 0.5 ms | planned | R2 | One key event through the Interception driver, from the call to the driver's return (measured on a VM) |
| `solver.rune_decode` | 10 ms | enforced | R4 | Decoding, threshold, NMS and left-to-right order of the three outputs of one 416x416 rune read |
| `solver.rune_read` | 1000 ms | enforced | R4 | One rune read of a 576x228 crop with the real network: resize, forward pass, decoding (needs the model file) |
| `solver.captcha_read` | 3000 ms | enforced | R4 | One captcha reading: 70 strip frames through the three networks and their vote, without the names |
| `solver.captcha_names` | 1500 ms | enforced | R4 | The name search of one reading: beam search, one-letter edits and the names' scores |
| `solver.lie_panel_find` | 400 ms | enforced | R4 | The Lie Detector panel searched for in a whole 1366x768 frame (half-resolution outlines, three spots checked) |
| `solver.lie_strip_frames` | 33 ms | enforced | R4 | Five frames of a strip reading: five crops and one strip check |
| `solver.lie_outcome_look` | 1000 ms | enforced | R4 | One frame after an answer with neither outcome on it: the pass notice in the whole frame, then the panel |
| `solver.notice_score_frame` | 15 ms | enforced | R4 | The entry notice's template matched on the stroke picture of a whole 1366x768 frame (upright) |
| `solver.notice_update` | 40 ms | enforced | R4 | One entry notice detector update on a frame without the notice: upright score and lines, one tilt of the round |
| `solver.notice_track_frame` | 75 ms | enforced | R4 | One look of the clicker's tracker with the notice out of sight: its tilt, three swept tilts, the low track |
| `solver.notice_text_score` | 5 ms | enforced | R4 | The text check of one entry notice sighting: three cut-outs, their stroke pictures, times the weights |
| `solver.violetta_frame` | 100 ms | enforced | R4 | One Violetta window crop during the reveal: the frame sprite, the figure network, the buttons, both faces at four slots |
| `solver.violetta_shuffle` | 2000 ms | enforced | R4 | One Violetta shuffle decided by the global fit, the slowest of the recorded ones |
| `solver.figure_paths_update` | 100 ms | enforced | R4 | One update of the figure path tracker on a new field of a recorded round, after the launch |
| `solver.figure_filter_update` | 100 ms | enforced | R4 | One update of the figure filter tracker on a new field of a recorded round, after the launch |
| `solver.figure_lock_frame` | 100 ms | enforced | R4 | One countdown frame of the figure lock-on: the white blobs, their repaired masks, both ways to a lock |
| `agent.control_idle` | 2 us | enforced | R5 | One bot loop turn's look for a command when none is waiting |
| `agent.control_snapshot` | 100 us | enforced | R5 | Building one status snapshot with every field and part, and publishing it with a changed field to one listener |
| `agent.control_event` | 50 us | enforced | R5 | One command_ended event numbered and queued for four listeners whose queues are full |
| `agent.control_submit` | 200 us | enforced | R5 | One action checked, queued and acknowledged, with no other thread contending |
| `agent.loop_turn` | 50 us | enforced | R6 | One turn of the bot loop with a game window and nothing to do: look, state, command, intent, no snapshot due |
| `agent.loop_status` | 100 us | enforced | R6 | Building one status snapshot from the running agent's own parts, and publishing it to one listener |
| `agent.step_tick` | 50 us | enforced | R6 | One tick of a running step with nothing due: the look at the world, the state, the commands that may end it |
| `agent.intent_submit` | 50 us | enforced | R6 | Handing in one GAMEPLAY and one CRITICAL intent, with the token and the flush, and taking the second |
| `agent.preemption` | 15 ms | enforced | R6 | From a CRITICAL intent to the last of four held keys let go, 95th percentile of 60 |
| `agent.watch_death` | 30 ms | enforced | R6 | One look for the revive dialog, the frame turned gray included |
| `agent.watch_max_meso` | 30 ms | enforced | R6 | One look for the max meso message |
| `agent.watch_entry_notice` | 60 ms | enforced | R6 | One look for the entry notice, upright and at one tilt, the mean over a round of tilts |
| `agent.watch_text_panel` | 100 ms | enforced | R6 | One look for the Lie Detector's text panel |
| `agent.watch_minigames` | 150 ms | enforced | R6 | One look for the two minigame windows' titles |
| `agent.watch_room_of_truth` | 10 ms | enforced | R6 | One look for the Room of Truth |
| `agent.watch_rune` | 5 ms | enforced | R6 | One look for a rune on the minimap |
| `agent.watch_lost_game` | 250 ms | enforced | R6 | One look for a lost game without a player: the client's process and windows, the disconnect dialog, the login screen |
| `agent.watch_pass` | 200 ms | enforced | R6 | The longest pass of the watcher thread when every watcher is due: the quick looks and one dear one |
| `agent.watch_death_gap` | 250 ms | enforced | R6 | Between two looks for a dead character with every watcher at work, 95th percentile |
| `agent.watch_loop_turn` | 5 ms | enforced | R6 | A turn of the bot loop on its thread while the watchers look at 30 images a second, 95th percentile |
| `agent.watch_answer` | 200 us | enforced | R6 | The bot thread's answer to one sighting: the event, the log line and a tick |
| `agent.memory` | 1200 mb | planned | R6 | Private memory of the agent process with every model loaded |
