# Log events

Generated from the code by `python -m maple_devtools.checks --write`. Do not edit. The rules are in `docs/standards/logging.md`.

| Event | Level | Where | Fields |
|---|---|---|---|
| `bus.handler_failed` | exception | `packages/core/src/maple_core/bus.py` | `event_type` |
| `bus.handler_slow` | warning | `packages/core/src/maple_core/bus.py` | `elapsed_ms`, `event_type`, `handler` |
| `fsm.listener_failed` | exception | `packages/core/src/maple_core/fsm.py` | `trigger` |
