# Contributing to maple / funkytown

This file is the process: how a change gets from a branch into `main`. The rules the code must follow (coding standards, naming, patterns, commit messages, hooks) are in [`README.md`](README.md), and only there.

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
- **`fix/*` for the legacy bot** branches from `main`, merges into `main`, then `main` is merged back into `develop` straight away so the port works against the current legacy code. What a legacy fix must contain is in the README ("Fixing the legacy bot").
- **Both `main` and `develop` are protected:** merge by PR only.

## Workflow: one port, one branch, one worktree
```bash
git fetch && git worktree add ../funkytown-wt/<subsystem> -b port/<subsystem> develop
cd ../funkytown-wt/<subsystem>
uv sync --all-packages
# ... work, commit (README: Commits) ...
# open a PR into develop; merge (no-ff) only when every gate below is green
git worktree remove ../funkytown-wt/<subsystem> && git branch -d port/<subsystem>
```
The git hooks are installed once per clone, and every worktree uses them (README: Hooks).

For every change that is more than a one-liner:
1. **Identify** the problem and its context.
2. **Evaluate** two to four options, ranked by the priority in the README (input lag first).
3. **Implement** it following the README.
4. **Commit** in small commits, one topic each.

## Merge gates (every PR)
| Gate | Command |
|---|---|
| Lint + format | `uv run ruff check packages && uv run ruff format --check packages` |
| Types (strict) | `cd packages && uv run pyright` |
| Import boundaries | `uv run lint-imports` |
| Repository checks | `uv run python -m maple_devtools.checks` |
| API contract | `uv run python -m maple_contracts.openapi --check` |
| Commit messages | CI `commits` job (`maple_devtools.hooks.commit_msg --range`) |
| Tests + coverage ≥ 80% | `uv run pytest --cov=<pkg> --cov-fail-under=80` |
| Performance budgets | `uv run pytest packages -m bench` |
| Parity (ports) | `uv run pytest tests/parity` (legacy vs new on the same frames) |
| **In-game (every feature)** | `MAPLE_LIVE=1 uv run pytest -m live tests/live/<feature>`. Attach the recorded frame folder and the numbers to the PR |

Every feature ships an in-game live scenario, run on a test VM. A PR without one isn't done. A bare-metal run is added when a bare-metal machine is in use.

## Definition of done
A pull request into `develop` is done when:
1. every merge gate above is green, with the generated files regenerated (`python -m maple_devtools.checks --write`);
2. the reviewer has checked the README standards that say "review";
3. a decision that changes an ADR amends that ADR, and the ADR index lists any new one;
4. for a port: its rows in `docs/port-backlog.md` are deleted, and `docs/roadmap.md` shows the phase's state.

## Testing layers
1. **Unit**: `packages/*/tests`. Pure, fast, using `FakeClock`, the in-memory bus and fake backends.
2. **Contract**: OpenAPI snapshot and schema checks; orchestrator mocks built from contract examples.
3. **Benchmark**: `packages/*/benchmarks`, marked `bench`, one per enforced budget.
4. **Simulator**: lie detector simulators with accuracy gates (`-m slow`, nightly).
5. **Replay**: recorded frame folders through the replay capture backend, asserting the answers and intents.
6. **Parity**: legacy and new code on the same frames give the same detections.
7. **Bundle**: `-m bundle`, by hand after `scripts/vm/Build-AgentBundle.ps1`: the built bundle's own starter and Python against stand-ins for the game and the legacy bot (`packages/agent/tests/test_agent_bundle_trial.py`). Not in CI: a build takes two minutes and 180 MB, the trial four more.
8. **Live (in-game)**: `-m live`, opt-in with `MAPLE_LIVE=1`. Each one records a frame folder and always releases keys.

## Versions
- **One version (ADR-0011):**
  - Packages are not versioned or tagged on their own. The root version tracks the legacy bot until the cutover, which is `2.0.0`.
  - What is deployed is a bundle with a build stamp (version and commit); the agent reports it.
- **API versions:**
  - `maple_contracts.api.v1` is frozen to additive changes from the first agent that serves it (roadmap R6). Until then it may still be corrected.
  - After that, anything breaking needs a `v2` module.
  - Regenerate the OpenAPI snapshot when you change a route.

## Documents
- **ADRs:** a significant decision gets one in `docs/adr/` (copy `0000-template.md`) and a line in `docs/adr/README.md`.
- **Rules** go in `README.md` and nowhere else; `docs/standards/` holds the detail for logging and performance.
