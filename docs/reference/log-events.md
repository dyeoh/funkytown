# Log events

Generated from the code by `python -m maple_devtools.checks --write`. Do not edit. The rules are in `docs/standards/logging.md`.

| Event | Level | Where | Fields |
|---|---|---|---|
| `agent.start_failed` | critical | `packages/agent/src/maple_agent/program.py` | `detail` |
| `agent.starting` | info | `packages/agent/src/maple_agent/program.py` | `api_host`, `api_port`, `commit`, `data_folder`, `deployed`, `image_threads`, `input_backend`, `legacy_preset_count`, `version`, `watch_only` |
| `agent.stop_step_failed` | exception | `packages/agent/src/maple_agent/bootstrap.py` | `step` |
| `agent.stopped` | info | `packages/agent/src/maple_agent/bootstrap.py` | `reason` |
| `agent.stopped_badly` | warning | `packages/agent/src/maple_agent/bootstrap.py` | `api_ended`, `bot_ended`, `capture_ended`, `control_ended`, `input_let_go`, `reason`, `watchers_ended` |
| `api.build_stamp_unreadable` | warning | `packages/agent/src/maple_agent/api/version.py` | `detail` |
| `api.connection_failed` | exception | `packages/agent/src/maple_agent/api/places.py` | `failed_count` |
| `api.connection_failed` | exception | `packages/agent/src/maple_agent/api/server.py` | `failed_count` |
| `api.connections_full` | warning | `packages/agent/src/maple_agent/api/server.py` | `refused_count` |
| `api.listening` | info | `packages/agent/src/maple_agent/api/server.py` | `host`, `port` |
| `api.listening_failed` | exception | `packages/agent/src/maple_agent/api/server.py` |  |
| `api.not_listening` | warning | `packages/agent/src/maple_agent/api/server.py` | `detail`, `port`, `reason`, `retry_s` |
| `api.request_failed` | exception | `packages/agent/src/maple_agent/api/connection.py` | `failed_count`, `route` |
| `api.threads_left` | warning | `packages/agent/src/maple_agent/api/server.py` | `left_count` |
| `api.token_changed` | info | `packages/agent/src/maple_agent/api/auth.py` | `new_token_fingerprint`, `old_token_fingerprint` |
| `api.token_created` | info | `packages/agent/src/maple_agent/api/tokens.py` | `token_fingerprint` |
| `api.token_missing` | warning | `packages/agent/src/maple_agent/api/server.py` | `missing_count` |
| `api.token_not_reread` | warning | `packages/agent/src/maple_agent/api/auth.py` | `detail`, `failed_count`, `reason` |
| `api.unauthorized` | warning | `packages/agent/src/maple_agent/api/connection.py` | `client_host`, `refused_count` |
| `api.unencrypted` | warning | `packages/agent/src/maple_agent/api/server.py` | `host`, `port` |
| `bot.intent_ignored` | info | `packages/agent/src/maple_agent/runtime/bot.py` | `ignored_count`, `intent`, `lane` |
| `bot.loop_ended` | info | `packages/agent/src/maple_agent/runtime/bot.py` |  |
| `bot.loop_started` | info | `packages/agent/src/maple_agent/runtime/bot.py` |  |
| `bot.state_changed` | info | `packages/agent/src/maple_agent/runtime/telling.py` | `current`, `previous`, `trigger` |
| `bot.step_aborted` | info | `packages/agent/src/maple_agent/runtime/bot.py` | `intent`, `reason` |
| `bot.step_timed_out` | warning | `packages/agent/src/maple_agent/runtime/bot.py` | `detail`, `intent` |
| `bot.thread_failed` | exception | `packages/agent/src/maple_agent/runtime/bot.py` |  |
| `bot.thread_stuck` | error | `packages/agent/src/maple_agent/runtime/bot.py` |  |
| `bot.turn_failed` | exception | `packages/agent/src/maple_agent/runtime/bot.py` | `failed_count` |
| `bus.handler_failed` | exception | `packages/core/src/maple_core/bus.py` | `event_type` |
| `bus.handler_slow` | warning | `packages/core/src/maple_core/bus.py` | `elapsed_ms`, `event_type`, `handler` |
| `capture.open_failed` | exception | `packages/vision/src/maple_vision/capture/service.py` |  |
| `capture.session_stalled` | warning | `packages/vision/src/maple_vision/capture/service.py` | `backend`, `idle_s` |
| `capture.session_started` | info | `packages/vision/src/maple_vision/capture/service.py` | `backend`, `failed_start_count`, `height_px`, `width_px` |
| `capture.session_stop_failed` | exception | `packages/vision/src/maple_vision/capture/wgc.py` | `backend` |
| `capture.source_closed` | info | `packages/vision/src/maple_vision/capture/service.py` | `backend` |
| `capture.source_missing` | info | `packages/vision/src/maple_vision/capture/service.py` |  |
| `capture.start_failed` | warning | `packages/vision/src/maple_vision/capture/service.py` | `backend`, `error` |
| `capture.stats` | info | `packages/vision/src/maple_vision/capture/service.py` | `age_p50_ms`, `age_p95_ms`, `backend`, `hop_p95_ms`, `images_per_s`, `overrun_count`, `unwritten_count` |
| `capture.stop_failed` | exception | `packages/vision/src/maple_vision/capture/service.py` | `backend` |
| `capture.tracker_failed` | exception | `packages/vision/src/maple_vision/capture/service.py` | `tracker` |
| `capture.turn_failed` | exception | `packages/vision/src/maple_vision/capture/service.py` |  |
| `capture.unwritten_run` | warning | `packages/vision/src/maple_vision/capture/service.py` | `backend`, `streak_count` |
| `control.announcement_failed` | exception | `packages/agent/src/maple_agent/control/surface.py` | `command_id` |
| `control.check_raised` | exception | `packages/agent/src/maple_agent/control/surface.py` | `command_id` |
| `control.command_ended` | info | `packages/agent/src/maple_agent/control/surface.py` | `command_id`, `detail`, `duration_s`, `kind`, `name`, `reason`, `state` |
| `control.command_raised` | exception | `packages/agent/src/maple_agent/control/surface.py` | `command_id` |
| `control.command_rejected` | warning | `packages/agent/src/maple_agent/control/surface.py` | `command_id`, `detail`, `kind`, `reason` |
| `control.ends_dropped` | warning | `packages/agent/src/maple_agent/control/surface.py` | `dropped_count` |
| `fsm.listener_failed` | exception | `packages/core/src/maple_core/fsm.py` | `trigger` |
| `input.backend_failed` | exception | `packages/input/src/maple_input/guard.py` | `backend`, `key` |
| `input.cursor_not_restored` | warning | `packages/input/src/maple_input/devices.py` | `x_px`, `y_px` |
| `input.key_up_failed` | warning | `packages/input/src/maple_input/guard.py` | `backend`, `error`, `key` |
| `input.refused` | error | `packages/agent/src/maple_agent/runtime/inputs.py` | `kind`, `reason`, `refused_count` |
| `input.released_all` | info | `packages/input/src/maple_input/guard.py` | `key_count`, `swept` |
| `input.selftest_failed` | error | `packages/input/src/maple_input/devices.py` | `configured_slot`, `working_slots` |
| `input.selftest_slot` | info | `packages/input/src/maple_input/devices.py` | `configured`, `hardware_id`, `moves`, `slot` |
| `input.swept_key` | warning | `packages/input/src/maple_input/guard.py` | `key` |
| `minimap.box_doubtful` | warning | `packages/vision/src/maple_vision/minimap/calibration.py` | `bottom_px`, `left_px`, `right_px`, `top_px` |
| `minimap.cache_rejected` | info | `packages/vision/src/maple_vision/minimap/calibration.py` | `map_key`, `reason` |
| `minimap.cache_save_failed` | exception | `packages/vision/src/maple_vision/minimap/cache.py` | `map_key` |
| `minimap.cache_saved` | info | `packages/vision/src/maple_vision/minimap/cache.py` | `height_px`, `map_key`, `width_px` |
| `minimap.cache_stale` | info | `packages/vision/src/maple_vision/minimap/cache.py` | `map_key`, `reason` |
| `minimap.cache_unreadable` | warning | `packages/vision/src/maple_vision/minimap/cache.py` | `map_key` |
| `minimap.calibrated` | info | `packages/vision/src/maple_vision/minimap/calibration.py` | `bottom_px`, `confirming`, `left_px`, `right_px`, `saved`, `source`, `top_px` |
| `minimap.calibration_dropped` | info | `packages/vision/src/maple_vision/minimap/calibration.py` | `reason` |
| `minimap.player_found` | info | `packages/vision/src/maple_vision/minimap/tracker.py` | `missing_s` |
| `minimap.player_lost` | warning | `packages/vision/src/maple_vision/minimap/tracker.py` | `missing_s` |
| `minimap.recalibrating` | info | `packages/vision/src/maple_vision/minimap/calibration.py` | `reason` |
| `minimap.stats` | info | `packages/vision/src/maple_vision/minimap/tracker.py` | `calibration_count`, `frames_per_s`, `lost_count`, `missed_count`, `samples_per_s` |
| `solver.captcha_names_timed_out` | warning | `packages/solver/src/maple_solver/captcha/answer.py` | `limit_s` |
| `solver.captcha_read` | info | `packages/solver/src/maple_solver/captcha/reader.py` | `agreement`, `answer`, `frame_count`, `listed`, `read_ms` |
| `solver.figure_paths_failed` | error | `packages/solver/src/maple_solver/figure/choice.py` | `exc_info`, `launched` |
| `solver.model_listener_failed` | exception | `packages/solver/src/maple_solver/loading.py` | `model` |
| `solver.model_load_failed` | exception | `packages/solver/src/maple_solver/loading.py` | `model` |
| `solver.model_loaded` | info | `packages/solver/src/maple_solver/loading.py` | `load_s`, `model` |
| `solver.model_unavailable` | warning | `packages/solver/src/maple_solver/loading.py` | `detail`, `fault`, `model` |
| `solver.rune_api_payload_failed` | exception | `packages/solver/src/maple_solver/rune/api.py` |  |
| `solver.rune_api_reply_failed` | exception | `packages/solver/src/maple_solver/rune/api.py` |  |
| `solver.rune_api_request_failed` | exception | `packages/solver/src/maple_solver/rune/api.py` |  |
| `solver.rune_read_failed` | warning | `packages/solver/src/maple_solver/rune/solver.py` | `error` |
| `solver.rune_solved` | info | `packages/solver/src/maple_solver/rune/solver.py` | `arrow_count`, `mode`, `steps` |
| `solver.violetta_fit_failed` | exception | `packages/solver/src/maple_solver/violetta/shuffle.py` | `frame_count` |
| `solver.violetta_turn` | info | `packages/solver/src/maple_solver/violetta/tracker.py` | `mapping`, `margin`, `missed_gap_s`, `slot`, `turn` |
| `watch.all_switched_off` | info | `packages/agent/src/maple_agent/watch/watchers.py` |  |
| `watch.ended` | info | `packages/agent/src/maple_agent/watch/watchers.py` |  |
| `watch.event_failed` | exception | `packages/agent/src/maple_agent/watch/answers.py` | `number`, `watcher` |
| `watch.hand_in_failed` | exception | `packages/agent/src/maple_agent/watch/watchers.py` | `failed_count`, `watcher` |
| `watch.look_failed` | exception | `packages/agent/src/maple_agent/watch/eye.py` | `failed_count`, `watcher` |
| `watch.model_missing` | error | `packages/agent/src/maple_agent/watch/kit.py` | `model`, `reason` |
| `watch.nobody_looks` | critical | `packages/agent/src/maple_agent/watch/answers.py` |  |
| `watch.pass_failed` | exception | `packages/agent/src/maple_agent/watch/watchers.py` | `failed_count` |
| `watch.score_invalid` | warning | `packages/agent/src/maple_agent/watch/answers.py` | `number`, `score`, `watcher` |
| `watch.seen` | info | `packages/agent/src/maple_agent/watch/answers.py` | `answered_ms`, `bottom_px`, `frame_seq`, `left_px`, `number`, `right_px`, `score`, `seen_at`, `text`, `text_score`, `tilt_deg`, `top_px`, `watcher`, `what` |
| `watch.sighting_ended` | info | `packages/agent/src/maple_agent/watch/watchers.py` | `frame_seq`, `lasted_s`, `look_count`, `number`, `watcher`, `what` |
| `watch.sightings_dropped` | warning | `packages/agent/src/maple_agent/watch/eye.py` | `dropped_count`, `last_number`, `watcher` |
| `watch.started` | info | `packages/agent/src/maple_agent/watch/watchers.py` | `off`, `watchers` |
| `watch.thread_failed` | exception | `packages/agent/src/maple_agent/watch/watchers.py` |  |
| `watch.turn_failed` | exception | `packages/agent/src/maple_agent/watch/watchers.py` | `failed_count`, `watcher` |
| `watch.watcher_back` | info | `packages/agent/src/maple_agent/watch/eye.py` | `failed_count`, `watcher` |
| `watch.watcher_failed_to_load` | exception | `packages/agent/src/maple_agent/watch/eye.py` | `watcher` |
| `watch.watcher_off` | error | `packages/agent/src/maple_agent/watch/eye.py` | `reason`, `watcher` |
