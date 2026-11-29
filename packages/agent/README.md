# maple-agent

The bot runtime, ported from legacy funkytown one subsystem at a time (ADR-009).

| Module | Use it for |
|---|---|
| `movement.walker` | `HorizontalWalker.walk(x, bounds=, deadline=, abort=)`: closed-loop walk to a minimap x. Moves are HOLD (far) or PULSE (near), each followed by a SETTLE; frames are gated by `seq` and age, keys are always released |
| `movement.types` | The ports: `PositionSample(x, y, seq, captured_at)`, `PositionSource.latest()`, `KeyActuator.press/release` |
| `movement.sim` | `SimPlayer`: 1-D physics fake (latency, accel/coast, frame rate, drops, whole-pixel minimap, edges, walls) on a `FakeClock` |
| `movement.calibrate` | `measure_walk()`: a class's walking speed and `stop_s` (latency + coast), for `WalkTuning` |

## Tuning
`WalkTuning.stop_s` is the only class-specific number. It is the distance the
player keeps going after the release decision, as seconds of walking, so it
does not depend on the map's minimap scale. Measure it per class with
`measure_walk` (median of several runs each way).

## Dependencies
- **Depends on:** `maple-contracts`, `maple-core`.
- **Imports from maple:** `maple_contracts`, `maple_core` (import-linter).

## Tests
`uv run pytest packages/agent`: walker convergence against the sim on fast,
slow and laggy-VM profiles, plus edges, walls, stale feeds, aborts and deadlines.
