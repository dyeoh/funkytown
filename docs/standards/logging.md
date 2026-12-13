# Logging standard

Applies to everything in `packages/`. Decided in ADR-0010. The legacy bot keeps its `print` lines until each part is ported.

## Rules checked by a tool
| Rule | Enforced by |
|---|---|
| Get a logger with `log = get_logger(__name__)` from `maple_core.logging`. No `print`, no `logging.getLogger`. | ruff `T20`, `TID251` |
| The event is a fixed dotted name in lower case: `subsystem.what_happened`. | `maple_devtools.checks.log_events` |
| Data goes in keyword fields. Never format it into the event, never pass it positionally or through `extra=`. | `maple_devtools.checks.log_events` |
| No secrets in fields: no `password`, `secret`, `token`, `otp`, `pin`, `pic`, `api_key`. | `maple_devtools.checks.log_events` |
| No field that says who the player is: no `account`, `username`, `user`, `email`, `character`, `char_name`. Use the agent id. | `maple_devtools.checks.log_events` |
| Name each field: no `**mapping` in a log call. | `maple_devtools.checks.log_events` |
| Every event is listed in `docs/reference/log-events.md`, which is generated. | CI fails when it is stale |

```python
log = get_logger(__name__)

log.info("capture.session_restarted", reason="window_recreated", downtime_ms=412)   # right
log.info(f"capture restarted after {ms} ms")                                         # wrong: formatted
log.info("Capture restarted", extra={"ms": ms})                                      # wrong: name, extra
```

## Guidance
The rest of this page cannot be read from the code by a tool. It is held in review.

### Naming
- **Event:** `<subsystem>.<what_happened>`, past tense for something that happened (`bus.handler_failed`, `capture.session_restarted`), present for a state (`capture.window_missing`). The subsystem is the module's area, not its file name.
- **Fields:** `snake_case`. A number carries its unit in the name: `_ms`, `_s`, `_px`, `_mb`, `_pct`, `_per_s`. Counts end in `_count` or are plural nouns.
- **Do not log account names, character names or anything typed at login**, under any field name. Use the agent id.

### Levels
| Level | Meaning | Example |
|---|---|---|
| `debug` | Detail for a developer. Off in production. May be per frame. | a match score |
| `info` | Something changed that an operator would want in the record. At most a few a minute in steady state. | state change, calibration, a solve result |
| `warning` | Something went wrong and the bot recovered by itself. | a session restart, a slow handler, a retry |
| `error` | An operation failed and was given up. Somebody should look. | a solve that timed out, a login that failed |
| `critical` | The bot cannot continue. | no input device, no game window after every retry |
| `exception` | Only inside an `except` block, for an error that was not expected. Carries the traceback. | a handler that raised |

### Volume
- **Nothing per frame above `debug`.** A rate or a distribution is logged as one summary per minute (as capture statistics are).
- **Log a change, not a state.** "Still waiting" every loop is noise; log when the wait starts and when it ends, with the duration.
- **One event per fact.** If two lines always appear together, they are one event with more fields.
- A `debug` call in a hot path costs time even when it is switched off: it has a budget (`core.logging.filtered_debug` in `performance.toml`).

### Where logs go
- **Console:** readable lines. **File:** JSON lines with size-based rotation.
- **Ring buffer:** the newest records, served by `/v1/logs` with the event and its fields kept apart.
- **Bound context:** fields that hold for a whole operation (the agent id, a round id) are bound once with `structlog.contextvars`, not repeated on each call.
