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
| `input.guard_overhead` | 50 us | enforced | R2 | One key down and up through the KeyGuard on the fake backend: name already resolved, bookkeeping under the lock |
| `input.driver_dispatch` | 0.5 ms | planned | R2 | One key event through the Interception driver, from the call to the driver's return (measured on a VM) |
| `solver.rune_decode` | 10 ms | enforced | R4 | Decoding, threshold, NMS and left-to-right order of the three outputs of one 416x416 rune read |
| `solver.rune_read` | 1000 ms | enforced | R4 | One rune read of a 576x228 crop with the real network: resize, forward pass, decoding (needs the model file) |
| `solver.captcha_read` | 5000 ms | enforced | R4 | One captcha reading: 70 strip frames through the three networks and their vote, without the names |
| `solver.captcha_names` | 1500 ms | enforced | R4 | The name search of one reading: beam search, one-letter edits and the names' scores |
| `solver.figure_frame` | 8 ms | planned | R4 | One figure-tracker step on one frame |
| `agent.preemption` | 15 ms | planned | R6 | From a CRITICAL intent to every held key released |
| `agent.memory` | 1200 mb | planned | R6 | Private memory of the agent process with every model loaded |
