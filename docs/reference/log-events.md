# Log events

Generated from the code by `python -m maple_devtools.checks --write`. Do not edit. The rules are in `docs/standards/logging.md`.

| Event | Level | Where | Fields |
|---|---|---|---|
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
| `capture.turn_failed` | exception | `packages/vision/src/maple_vision/capture/service.py` |  |
| `capture.unwritten_run` | warning | `packages/vision/src/maple_vision/capture/service.py` | `backend`, `streak_count` |
| `fsm.listener_failed` | exception | `packages/core/src/maple_core/fsm.py` | `trigger` |
