# Funkytown

<p align="center">
  <img src="assets/icon.png" alt="Funkytown Logo" width="128" height="128">
</p>

**Funkytown** plays MapleStory on its own. There is no game API: everything it knows comes from screen captures (template matching, pixel analysis), and it acts through the Interception input driver. It runs on Windows, one bot per game machine (a Hyper-V VM or a PC).

> **Disclaimer:** for educational purposes only. Use at your own risk.

This file is the one place the project's rules live, for people and for coding agents alike. `AGENTS.md` is a link to it and `CLAUDE.md` imports it. `CONTRIBUTING.md` holds the process: branches, worktrees, merge gates, definition of done.

## Start here
- **The repository is mid-rewrite.** The legacy bot (`main.py`, `src/`, `resources/`) runs the fleet until the cutover. New code goes in `packages/*` and follows every rule below.
- **Where your change goes:**
  - a feature or a port: a package under `packages/`, on a branch from `develop` (`CONTRIBUTING.md`);
  - a bug in the running bot: the legacy code, as a bug fix only (see [Fixing the legacy bot](#fixing-the-legacy-bot));
  - never refactor legacy code in place. It is replaced package by package, in the order of `docs/roadmap.md`.
- **Read before you design anything:** `docs/architecture/overview.md` (the target shape), `docs/roadmap.md` (the phase order), `docs/adr/` (the decisions and why).
- **Lint runs as you work.** In Claude Code, every edited file under `packages/` is linted at once and the findings come back to you; fix them before going on. Git hooks check each commit and push ([Hooks](#hooks)). CI runs everything again and has the last word.
- **Generated files are never edited by hand.** Run `uv run python -m maple_devtools.checks --write`.

## Repository layout
```
packages/        the rewrite: one folder per package (uv workspace, ADR-0001)
  contracts/       wire models, route table, OpenAPI snapshot
  core/            timing, event bus, state machine, settings, secrets, logging
  vision/          capture, frame buffer, minimap and player tracking
  input/           key table, Interception backend, KeyGuard
  solver/          model manifest and solvers as a library (rune, captcha, Lie Detector)
  agent/           the bot process (runtime, watchers, control surface, local API, movement today; it only watches; routines later)
  assettools/      offline WZ extraction and the asset manifest
  devtools/        repository checks and hook entry points (never imported at run time)
  ruff.toml, pyrightconfig.json   strict lint and typing for every package
src/, main.py    the legacy bot (docs/legacy-bot.md)
resources/       legacy command books, keybindings, layouts, routines, map cache
assets/          game assets extracted from WZ data, the rune model (Git LFS)
tests/           legacy tests and parity tests (tests/parity)
tools/, scripts/ one-off tools, VM and CI scripts
docs/            architecture, roadmap, ADRs, standards, runbooks, generated references
```
The package table with each package's dependencies is generated in `docs/reference/packages.md`.

## Set up, run and test
```bash
uv sync --all-packages                         # once per clone or worktree
uv run python -m maple_devtools.hooks.install  # once per clone, from any up-to-date checkout (see Hooks)

uv run pytest packages/<name>                  # one package's tests
uv run ruff check packages && uv run ruff format --check packages
uv run python -m maple_devtools.checks         # repository checks; --write regenerates generated files
```
- Run one test process at a time on a machine that also runs game VMs, and prefer one package's tests over the whole suite.
- Live tests need the game: `MAPLE_LIVE=1 uv run pytest -m live tests/live/<feature>`.
- Every merge gate, with its command, is listed in `CONTRIBUTING.md`.
- Running the legacy bot: `docs/legacy-bot.md`.

### Windows clones and AGENTS.md
`AGENTS.md` is a symbolic link to this file. On Windows it materialises as a link only when Developer Mode is on (Settings, System, For developers) and git is told to make links: clone with `git clone -c core.symlinks=true ...`, or in an existing clone run `git config core.symlinks true` and then `git checkout -- AGENTS.md`. Otherwise it is a small text file holding only the words `README.md`, and an agent that opens it finds no rules. The repository check reads the link from git, not from the disk, so it passes in both cases.

## Coding standards
Every standard names what enforces it (ADR-0010): a tool wherever one can express the rule, review where judgement is needed. They apply to everything under `packages/`; legacy fixes follow [their own list](#fixing-the-legacy-bot).

| Standard | Enforced by |
|---|---|
| **No nested ternaries.** Use if/else or early returns. | review |
| **At most 3 indent levels** inside a function. Use guard clauses, early returns and helpers. | ruff `PLR1702` |
| **Small functions.** Complexity ≤ 10, at most 40 statements, 10 branches, 7 arguments, 6 returns. More arguments: pass a dataclass. | ruff `C901`, `PLR0915`, `PLR0912`, `PLR0913`, `PLR0911` |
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
| **Configuration through `maple_core.settings`,** never `os.environ` directly. | ruff `TID251` |
| **No secrets in settings, code or logs.** Use `SecretRef` strings (ADR-0006). | ruff `S`; `maple_devtools.checks.log_events` |
| **Client-area coordinates everywhere.** Only the input backend converts to screen coordinates. | contracts types (`ClientPoint`, `ClientBox`), pyright |
| **Assets come from game data.** Templates and sprites are extracted from WZ (ADR-0005), never cropped from screenshots. | asset manifest validation |
| **Package layers and third-party imports** as in `docs/architecture/overview.md`. | import-linter (`.importlinter`) |
| **Hot paths have a budget and a benchmark** and follow the hot-path rules in `docs/standards/performance.md`. | benchmarks (`-m bench`), `maple_devtools.checks.budgets`, review |
| **A TODO names its author and cites an issue.** | ruff `TD002`, `TD003` |
| **Strict typing.** | pyright strict (`packages/pyrightconfig.json`) |
| **Generated files are current:** the API snapshot, `docs/reference/`, and each package README's public-API block. | `python -m maple_contracts.openapi --check`, `maple_devtools.checks` |
| **Each package README** has its purpose, a generated `## Public API` block listing exactly the package's public names, `## Dependencies` and `## Tests`. | `maple_devtools.checks.readmes`; the purpose: review |
| **Every `ADR-NNNN` reference** resolves to a file, and the ADR index lists every ADR. | `maple_devtools.checks.adr_refs` |
| **This README is the only rule file:** `AGENTS.md` is a link to it, `CLAUDE.md` holds only `@README.md`, and there is no `.cursorrules`. | `maple_devtools.checks.agent_docs` |

**Priority when trading off:** input lag > frame drops > CPU > reliability > simplicity.

A rule may be switched off on one line with a reason, in the form `# noqa: RULE (why)` or `# module-state: why`. A bare `noqa` is not accepted in review.

## Naming conventions
| Convention | Enforced by |
|---|---|
| `snake_case` functions, methods and variables; `CapWords` classes; `UPPER_CASE` constants. | ruff `N` |
| Module level holds only `UPPER_CASE` constants (and the module's `log`). | `maple_devtools.checks.module_state` |
| A quantity names its unit: `timeout_s`, `downtime_ms`, `speed_px_s`. | review; log fields: `docs/standards/logging.md` |
| Log events are fixed dotted lower-case names, e.g. `capture.session_restarted`. | `maple_devtools.checks.log_events` |
| A package lives in `packages/<name>`, is distributed as `maple-<name>` and imported as `maple_<name>`. | review |
| A test name says what happens, as a sentence: `test_a_class_over_the_private_method_cap_is_found`. | review |

### Leading underscores
A name starts with `_` only where that makes sense. Most names are public; that is the default.

| Rule | Enforced by |
|---|---|
| **`_name` means one thing:** it is not used outside its own module (a function, a constant) or its own class (a method, an attribute). Anything another module or class uses is public, and then documented. | — (the rules below) |
| **Nothing reaches into another module's or object's private names.** | ruff `SLF001` (attributes), ruff `PLC2701` (imports across packages), `maple_devtools.checks.private_names` (imports within a package) |
| **Local variables and parameters never start with `_` unless they are unused.** | ruff `RUF052` (locals), `maple_devtools.checks.private_names` (parameters) |
| **A class with many private methods is doing several jobs.** Split it into collaborators with public interfaces. At most 10 private methods per class; a class that was over the cap when it was set carries `# private-methods: N (why)` on its `class` line, may not grow, and loses the marker once it is within the cap. | `maple_devtools.checks.private_names` |

Tests may read the private members of the code they test (`SLF` is off under `tests/`); importing a private name in a test needs a `noqa` with its reason.

## Patterns
- **Constructor injection:** a component gets what it needs (clock, settings, bus, backends) through its constructor; the `AppContext` wires them (ADR-0002). This is what makes `FakeClock`, fake backends and the in-memory bus possible in tests.
- **Time:** `maple_core.timing` gives the `Clock`, the `Deadline` and the abortable `sleep`; `FakeClock` stands in for the clock in tests and benchmarks.
- **Intents:** solvers and watchdogs do not press keys. They hand the bot thread an intent or a click target, and a critical intent preempts gameplay (ADR-0003, ADR-0008).
- **Frames:** the capture worker publishes each frame once, read-only, to a single-slot `FrameBuffer`; a consumer waits for the next frame and copies one before drawing on it.
- **Legacy adapters:** legacy uses a finished package through a thin adapter on the legacy side, and the legacy copy is then deleted (ADR-0009).
- **Recorder:** to debug in game, record. A recording is a folder of frames (lossless or JPEG) with a JSONL index of sequence numbers, capture times, inputs and state changes, and can become a replay test. It is written under a temporary name and renamed when complete, so a half-written folder is never mistaken for a recording.

## Commits
| Rule | Enforced by |
|---|---|
| The first line reads `<type>(<scope>): <subject>`; the scope may be left out. Types: `feat`, `fix`, `docs`, `refactor`, `perf`, `style`, `test`, `build`, `ci`, `chore` (and `revert`, `bump` from tools). | commit-msg hook, CI (`commits` job) |
| The subject is at most 50 characters, not counting a pull-request number such as ` (#57)`. | commit-msg hook, CI |
| The subject is in the imperative mood: "add", not "added". | review |
| The scope names the area: `capture`, `movement`, `adjust`, `gui`, `timing`, `detection`, `login`, `settings`, `api`, `contracts`, `core`, `vision`, `input`, `solver`, `agent`, `ui`, `orchestrator`, `assets`, `devtools`. | review |
| Small commits, one topic each. | review |

## Hooks
Install once per clone with `uv run python -m maple_devtools.hooks.install`, from any checkout that has it. It writes a small stub for `pre-commit`, `commit-msg` and `pre-push` into `.git/hooks`, which all worktrees share. When a hook fires, the stub runs that checkout's own `.githooks/<hook>`; a branch from before the hooks (such as `main` until its next milestone merge) has none and commits as before. The `pre-push` stub runs Git LFS first, on every branch, in place of the Git LFS hook it replaces. The other Git LFS hooks and every other file in `.git/hooks` are left alone.

| Hook | Runs | Blocks |
|---|---|---|
| pre-commit | `maple_devtools.hooks.staged`: `ruff check` and `ruff format --check` on the staged copy of the Python files under `packages/` (with `packages/ruff.toml`), in about two seconds | yes |
| commit-msg | `maple_devtools.hooks.commit_msg` ([Commits](#commits)) | yes |
| pre-push | `git lfs pre-push`, then `pyright`, `lint-imports`, `python -m maple_devtools.checks` | yes |
| Claude Code, after each Edit or Write | `maple_devtools.hooks.lint_edit`: ruff on the edited file when it is under `packages/` (`.claude/settings.json`) | returns the findings to the agent |

The hooks leave legacy `src/` and `main.py` alone, as CI does: legacy lint is not clean, and a blocking hook there would stop every hotfix. Each hook runs the tools of the checkout it fires in, so run `uv sync --all-packages` in a new worktree before its first commit.

## Fixing the legacy bot
How the legacy bot runs and is built: `docs/legacy-bot.md`.

| Rule | Enforced by |
|---|---|
| **Bug fixes only.** Each fix commits the failing frame or state as a fixture and adds a row to `docs/port-backlog.md` (ADR-0009). | review |
| **Input** goes through `src/common/vkeys.py` (the adapter over `maple_input`), never the `interception` package directly. | review |
| **In-game UI** is driven through the controllers in `src/game/`, never raw pixel clicks. | review |
| **Settings** are read with `local_settings.get('presets.1.command_book')`. | review |
| **Never call `routine.load()` from another thread;** use `config.bot.request_reload()`. | review |
| **Timing** uses `time.perf_counter()` (legacy has no `Clock`); every wait has a timeout; held keys are released in `finally`. | review |
| The coding standards above apply wherever the legacy code allows it. | review |

CI runs the legacy tests (`tests/`, on Windows) but no lint on legacy code.

## Documents
| Where | What |
|---|---|
| `CONTRIBUTING.md` | Branches, worktrees, merge gates, definition of done, versions |
| `docs/architecture/overview.md` | The target architecture: processes, packages, threads, deployment |
| `docs/roadmap.md` | The phases of the rewrite and what waits until after it |
| `docs/adr/` | Architecture decisions ([index](docs/adr/README.md)) |
| `docs/standards/logging.md`, `docs/standards/performance.md` | Logging rules; performance budgets and hot-path rules |
| `docs/port-backlog.md` | Legacy fixes each port must carry over |
| `docs/legacy-bot.md` | Running and fixing the legacy bot |
| `docs/runbooks/` | Operations: VMs, deploys, CI runners, game patch day |
| `docs/reference/` | Generated: log events, packages, budgets |
| `docs/plans/` | Plans: the agent (R6), and work that waits |

## License
MIT. See [LICENSE](LICENSE).

## Credits
- [Interception driver](https://github.com/oblitum/Interception)
- [Gruvbox theme](https://github.com/morhetz/gruvbox)
- The original Auto Maple community contributors
