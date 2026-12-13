# Contributing to maple / funkytown

This repo is being rebuilt as a monorepo (`docs/adr/0001-monorepo.md`). Read `docs/architecture/overview.md` and `docs/roadmap.md` first.
The legacy bot (`src/`, `main.py`, `resources/`) runs the fleet until the cutover. New code goes into `packages/*` and follows everything below.

## Branches
```
port/<subsystem>, feat/*, docs/*  ──PR──▶  develop  ──milestone PR──▶  main
                                     (integration)          (what the fleet runs)
fix/<legacy-hotfix>  ──PR──▶  main, then merged back into develop
```
- **`main`** is the code the fleet runs and the only branch the release workflow tags. It changes only through:
  - milestone merges from `develop`: a completed phase, after its soak (`docs/roadmap.md`);
  - legacy hotfixes.
- **`develop`** is the integration branch for the rewrite. Every `port/*`, `feat/*` and `docs/*` branch starts from `develop` and merges back into it by PR with `--no-ff`, so each port stays a visible unit in history.
- **`fix/*` for the legacy bot** branches from `main`, merges into `main`, then `main` is merged back into `develop` straight away so the port works against the current legacy code.
- **Legacy shell freeze (ADR-0009):** the legacy bot takes bug fixes only. Every fix commits the failing frame or state as a fixture and adds a row to `docs/port-backlog.md`.
- **Both `main` and `develop` are protected:** merge by PR only.

## Workflow: one port, one branch, one worktree
```bash
git fetch && git worktree add ../funkytown-wt/<subsystem> -b port/<subsystem> develop
cd ../funkytown-wt/<subsystem>
uv sync --all-packages
# ... work, commit (conventional commits) ...
# open a PR into develop; merge (no-ff) only when every gate below is green
git worktree remove ../funkytown-wt/<subsystem> && git branch -d port/<subsystem>
```

## Merge gates (every PR)
| Gate | Command |
|---|---|
| Lint + format | `uv run ruff check packages && uv run ruff format --check packages` |
| Types (strict) | `cd packages && uv run pyright` |
| Import boundaries | `uv run lint-imports` |
| Repository checks | `uv run python -m maple_devtools.checks` |
| API contract | `uv run python -m maple_contracts.openapi --check` |
| Tests + coverage ≥ 80% | `uv run pytest --cov=<pkg> --cov-fail-under=80` |
| Performance budgets | `uv run pytest packages -m bench` |
| Parity (ports) | `uv run pytest tests/parity` (legacy vs new on the same frames) |
| **In-game (every feature)** | `MAPLE_LIVE=1 uv run pytest -m live tests/live/<feature>`. Attach the recorded frame folder and the numbers to the PR |

Every feature ships an in-game live scenario, run on a test VM. A PR without one isn't done. A bare-metal run is added when a bare-metal machine is in use.

## Definition of done
A pull request into `develop` is done when:
1. every merge gate above is green;
2. new public names are in the package README (`python -m maple_devtools.checks --write` regenerates the block);
3. new log events follow `docs/standards/logging.md`, and new hot paths have a budget in `docs/standards/performance.toml` with a benchmark;
4. a decision that changes an ADR amends that ADR, and the ADR index lists any new one;
5. for a port: its rows in `docs/port-backlog.md` are deleted, and `docs/roadmap.md` shows the phase's state.

## Coding standards
Every standard names what enforces it (ADR-0010): a tool wherever one can express the rule, review where judgement is needed. The right-hand column says which.

| Standard | Enforced by |
|---|---|
| **No nested ternaries.** Use if/else or early returns. | review |
| **At most 3 indent levels** inside a function. Use guard clauses, early returns and helpers. | ruff `PLR1702` |
| **Small functions.** Complexity ≤ 10, at most 40 statements, 7 arguments, 6 returns. More arguments: pass a dataclass. | ruff `C901`, `PLR0915`, `PLR0913`, `PLR0911`, `PLR0912` |
| **Named constants**, e.g. `CAST_TIME = 0.6` rather than `sleep(0.6)`. | ruff `PLR2004` |
| **Docstrings** on public modules, classes and functions. Comments only for a non-obvious *why*. No commented-out code. | ruff `D`, `ERA` |
| **No positional boolean flags.** A flag is keyword-only. | ruff `FBT` |
| **Explicit over compact.** A 5-line if/else beats a dense one-liner. | review |
| **Time comes from an injected `Clock`** (`maple_core.timing`). No `time.time`, `time.perf_counter` or `time.monotonic` elsewhere. | ruff `TID251` |
| **Timeouts on every wait.** Pass a `Deadline`; there is no unbounded loop. | review, `maple_core.timing` API |
| **Every sleep can be preempted.** Use `maple_core.timing.sleep(seconds, abort)`. Raw `time.sleep` is banned. | ruff `TID251` |
| **Keys are always released**, in `finally` / `KeyGuard`, including when a step is aborted. | tests of each input user |
| **No `print`, no `logging.getLogger`.** Use `maple_core.logging.get_logger(__name__)` and follow `docs/standards/logging.md`. | ruff `T20`, `TID251`; `maple_devtools.checks.log_events` |
| **No globals, module singletons or work at import.** Dependencies come in through constructors (`AppContext`, ADR-0002). | `maple_devtools.checks.module_state` |
| **No blind `except`.** Catch what you can handle; an unexpected error is logged with `log.exception`. | ruff `BLE`, `TRY` |
| **No access to another object's private members.** | ruff `SLF` |
| **Configuration through `maple_core.settings`,** never `os.environ` directly. | ruff `TID251` |
| **No secrets in settings, code or logs.** Use `SecretRef` strings (ADR-0006). | ruff `S`; `maple_devtools.checks.log_events` |
| **Client-area coordinates everywhere.** Only the input backend converts to screen coordinates. | contracts types (`ClientPoint`, `ClientBox`) |
| **Assets come from game data.** Templates and sprites are extracted from WZ (ADR-0005), never cropped from screenshots. | asset manifest validation |
| **Package layers and third-party imports** as in `docs/architecture/overview.md`. | import-linter (`.importlinter`) |
| **A TODO names its author and cites an issue.** | ruff `TD002`, `TD003` |
| **Strict typing.** | pyright strict (`packages/pyrightconfig.json`) |

**Priority when trading off:** input lag > frame drops > CPU > reliability > simplicity. Budgets and hot-path rules are in `docs/standards/performance.md`.

A rule may be switched off on one line with a reason, in the form `# noqa: RULE (why)` or `# module-state: why`. A bare `noqa` is not accepted in review.

## Commits and versions
- **Commit messages:** [Conventional Commits](https://www.conventionalcommits.org):
  - format `<type>(<scope>): <subject>`, imperative mood, subject ≤ 50 characters;
  - types: `feat`, `fix`, `docs`, `refactor`, `perf`, `style`, `test`, `build`, `ci`, `chore`;
  - scopes: `capture`, `movement`, `adjust`, `gui`, `timing`, `detection`, `login`, `settings`, `api`, `contracts`, `core`, `vision`, `input`, `solver`, `agent`, `ui`, `orchestrator`, `assets`, `devtools`.
- **One version (ADR-0011):**
  - Packages are not versioned or tagged on their own. The root version tracks the legacy bot until the cutover, which is `2.0.0`.
  - What is deployed is a bundle with a build stamp (version and commit); the agent reports it.
- **API versions:**
  - `maple_contracts.api.v1` is frozen to additive changes from the first agent that serves it (roadmap R5). Until then it may still be corrected.
  - After that, anything breaking needs a `v2` module.
  - Regenerate the OpenAPI snapshot when you change a route.

## Testing layers
1. **Unit**: `packages/*/tests`. Pure, fast, using `FakeClock`, the in-memory bus and fake backends.
2. **Contract**: OpenAPI snapshot and schema checks; orchestrator mocks built from contract examples.
3. **Benchmark**: `packages/*/benchmarks`, marked `bench`, one per enforced budget.
4. **Simulator**: lie detector simulators with accuracy gates (`-m slow`, nightly).
5. **Replay**: recorded frame folders through the replay capture backend, asserting the answers and intents.
6. **Parity**: legacy and new code on the same frames give the same detections.
7. **Live (in-game)**: `-m live`, opt-in with `MAPLE_LIVE=1`. Each one records a frame folder and always releases keys.

## Debugging in game
Use the recorder. It saves the frames (lossless or JPEG) with a JSONL index of sequence numbers, capture times, inputs and state changes into a folder, which can become a replay test. A folder is written under a temporary name and renamed when complete, so a half-written one is never mistaken for a recording.

## Documentation
- **Generated references** (`docs/reference/`, and the public-API block of each package README) are produced by `python -m maple_devtools.checks --write`. CI fails when a committed copy is stale. Never edit them by hand.
- **ADRs:** a significant decision gets one in `docs/adr/` (copy `0000-template.md`) and a line in `docs/adr/README.md`. A decision that changes an earlier ADR amends it in the same pull request. Every `ADR-NNNN` reference is checked.
- **Package READMEs:** purpose, a generated `## Public API` block, `## Dependencies`, `## Tests`.
- **Standards:** `docs/standards/logging.md`, `docs/standards/performance.md`.
- **Roadmap:** `docs/roadmap.md` holds the phases and the future features.
- **Runbooks:** `docs/runbooks/` for operations (Hyper-V fleet, game patch day, …).
