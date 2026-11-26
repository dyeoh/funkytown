# Contributing to maple / funkytown

This repo is being rebuilt as a monorepo (`docs/adr/0001-monorepo.md`).
The legacy bot (`src/`, `main.py`, `resources/`) keeps running the fleet
until cutover. New code goes into `packages/*` and follows everything below.

## Branches
```
port/<subsystem>, feat/*, docs/*  ──PR──▶  develop  ──milestone PR──▶  main
                                     (integration)          (what the fleet runs)
fix/<legacy-hotfix>  ──PR──▶  main, then merged back into develop
```
- **`main`** is the code the legacy fleet runs (VMs `git pull` it) and the only branch the release workflow tags. It changes only through:
  - milestone merges from `develop`: a completed phase, after its soak (P5: 4 h farm parity, P6: 48 h unattended, P9: 72 h per VM);
  - legacy hotfixes.
- **`develop`** is the integration branch for the rewrite. Every `port/*`, `feat/*` and `docs/*` branch starts from `develop` and merges back into it by PR with `--no-ff`, so each port stays a visible unit in history.
- **`fix/*` for the legacy bot** branches from `main`, merges into `main`, then `main` is merged back into `develop` straight away so the port works against the current legacy code. Each hotfix also gets a port-backlog issue and a parity test.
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
| API contract | `uv run python -m maple_contracts.openapi --check` |
| Tests + coverage ≥ 80% | `uv run pytest --cov=<pkg> --cov-fail-under=80` |
| Parity (ports) | `uv run pytest tests/parity` (legacy vs new on the same frames) |
| **In-game (every feature)** | `MAPLE_LIVE=1 uv run pytest -m live tests/live/<feature>`. Attach the `.mrec` recording to the PR |

Every feature ships an in-game live scenario, run on a test VM and on bare metal. A PR without one isn't done.

## Coding standards
These are enforced by `packages/ruff.toml` where a rule exists.
- **No nested ternaries.** Use if/else or early returns.
- **At most 3 indent levels** inside a function (`PLR1702`). Use guard clauses, early returns and helpers.
- **Named constants**, e.g. `CAST_TIME = 0.6` rather than `sleep(0.6)` (`PLR2004`).
- **Single responsibility.** One function does one job; complexity ≤ 10 (`C901`).
- **Docstrings** on public modules, classes and functions (`D1`). Comments only for non-obvious *why*.
- **Explicit over compact.** A 5-line if/else beats a dense one-liner.
- **Timing uses `time.perf_counter`**, through `maple_core.timing.Clock`.
- **Timeouts on every wait.** Pass a `Deadline`; there is no unbounded loop.
- **Every sleep can be preempted.** Use `maple_core.timing.sleep(seconds, abort)`. Raw `time.sleep` is banned (`TID251`).
- **Keys are always released**, in `finally` / `KeyGuard`, including when a step is aborted.
- **No `print`** (`T20`). Use `maple_core.logging.get_logger(__name__)` with structured fields.
- **No globals or module singletons.** Dependencies come in through constructors (`AppContext`, ADR-002). Nothing loads at import time.
- **No secrets in settings or code.** Use `SecretRef` strings (ADR-006).
- **Client-area coordinates everywhere.** Only the input backend converts to screen coordinates.
- **Assets come from game data.** Templates and sprites are extracted from WZ (ADR-005), never cropped from screenshots.

**Priority when trading off:** input lag > frame drops > CPU > reliability > simplicity.

## Commits and versions
- **Commit messages:** [Conventional Commits](https://www.conventionalcommits.org):
  - format `<type>(<scope>): <subject>`, imperative mood, subject ≤ 50 characters;
  - types: `feat`, `fix`, `docs`, `refactor`, `perf`, `style`, `test`, `build`, `ci`, `chore`;
  - scopes: `capture`, `movement`, `adjust`, `gui`, `timing`, `detection`, `login`, `settings`, `api`, `contracts`, `core`, `vision`, `input`, `agent`, `solver`, `orchestrator`, `assets`.
- **SemVer per package (ADR-011):**
  - Each `packages/*/pyproject.toml` has its own Commitizen config and tag format, e.g. `core-v0.2.0`.
  - The legacy root keeps plain `X.Y.Z` tags.
  - Packages stay `0.x` until fleet cutover (`agent-v1.0.0`).
- **API versions:**
  - `maple_contracts.api.v1` is frozen. Additive changes are minor bumps.
  - Anything breaking needs `v2` plus a major bump of `maple-contracts`.
  - Regenerate the OpenAPI snapshot when you change a route.

## Testing layers
1. **Unit**: `packages/*/tests`. Pure, fast, using `FakeClock`, the in-memory bus and fake backends.
2. **Contract**: OpenAPI snapshot and schema checks; orchestrator mocks built from contract examples.
3. **Simulator**: lie detector simulators with accuracy gates (`-m slow`, nightly).
4. **Replay**: recorded `.mrec` frames through a fake capture backend, asserting the emitted inputs.
5. **Parity**: legacy and new code on the same frames give the same detections.
6. **Live (in-game)**: `-m live`, opt-in with `MAPLE_LIVE=1`. Each one records an `.mrec` and always releases keys.

## Debugging in game
Use the recorder (`maple-agent record --seconds N` or `POST /v1/debug/record`). It saves the frames, inputs and state changes around a problem as an `.mrec`, which can become a replay test.

## Documentation
- **ADRs:** a significant decision gets one in `docs/adr/` (copy `0000-template.md`).
- **Package READMEs:** each package keeps its README current (purpose, public API, allowed dependencies, tests).
- **Runbooks:** `docs/runbooks/` for operations (bare metal, Hyper-V fleet, game patch day, …).
