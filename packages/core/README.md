# maple-core

Runtime foundations shared by the agent, solver and orchestrator.

| Module | Use it for |
|---|---|
| `timing` | `Deadline` (shared wait budgets), `AbortToken` (cooperative preemption), `sleep`/`wait_until` (always interruptible, always bounded), `FakeClock` for tests |
| `bus` | `EventBus`: typed pub/sub. Sync handlers are isolated from each other. Queue subscribers are bounded and drop the oldest event when full |
| `fsm` | `StateMachine` driven by an explicit `{(state, trigger): Transition}` table with guards and an `ANY` wildcard source |
| `settings` | `load_settings(Model, toml, env_prefix, cli)`: defaults < TOML < `MAPLE_A__B` env < CLI. `apply_patch`, `write_toml` (atomic) |
| `secrets` | `SecretRef` strings (`dpapi:`, `credman:`, `env:`) resolved by `SecretResolver`. DPAPI is primary on headless VMs, Credential Manager on bare metal |
| `logging` | `configure_logging()` (console + rotating JSON file), `get_logger(__name__)`, and the `RING` buffer that serves `/v1/logs` |
| `errors` | `MapleError`, `AbortedError`, `WaitTimeoutError`, `IllegalTransitionError`, `SettingsError`, `SecretUnavailableError` |

## Rules
- **No raw `time.sleep` in agent code.** Use `timing.sleep(seconds, abort)` so a CRITICAL event (lie detector, death) can preempt any step.
- **No unbounded waits.** Every wait takes a `Deadline`.
- **No `print`.** Use `get_logger(__name__)`.
- **No secrets in settings.** Settings hold references; values come from the resolver.

## Dependencies
- **Depends on:** `maple-contracts`, `pydantic`, `structlog`, `keyring`.
- **Imports from maple:** only `maple_contracts` (enforced by import-linter).

## Tests
`uv run pytest packages/core` (the DPAPI round-trip test runs on Windows only).
