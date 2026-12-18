# ADR-0010: Standards are enforced by tools, documents are checked, and README.md is the one rule file

- **Status:** accepted, amended 2026-12-18 (see the end)
- **Date:** 2026-12-14

## Context
- **Rules that are only written down drift.** The documents cited four ADRs that did not exist, described three capture backends after two were removed, and named a recorder format nobody defined.
- **Requirement (2026-12-14):** coding standards enforced by lint, logging standards, good performance, and documentation that stays up to date.
- **Already enforced** in `packages/`: no prints, no raw sleeps, complexity, nesting depth, named constants, docstrings, strict typing, import layers, the API snapshot, coverage of at least 80%.

## Decision
- **Every standard names what enforces it.** A tool wherever a tool can express the rule; review only where judgement is needed, and then the document says so. Nothing is described as enforced that is not. Three kinds of tool:
  1. **ruff and pyright** (`packages/ruff.toml`, `packages/pyrightconfig.json`) for anything they can express, including banned calls.
  2. **import-linter** (`.importlinter`) for the layer order and for third-party imports a package must not use.
  3. **Check scripts** (package `devtools`, run by `python -m maple_devtools.checks` and in CI) for the rest: module-level state, log-event names, ADR references, package READMEs, and generated references being current.
- **Logging** follows `docs/standards/logging.md`. A script checks what can be read from the code (event names, keyword fields, no secret or personal fields) and generates the event catalogue. Units in field names, levels and volume are guidance held in review.
- **Performance** follows `docs/standards/performance.md`: a budget per hot path in `docs/standards/performance.toml`, benchmarks marked `bench` that fail when over budget, and the same numbers recorded on a VM in every port's live check.
- **Documentation:**
  - what can be generated is generated, and CI fails when the committed copy is stale: the API snapshot, the log-event catalogue, the package table, the budget table and each README's public-API block. A settings reference joins them when the agent's settings model exists (roadmap R5);
  - every `ADR-NNNN` reference must resolve to a file, and the ADR index must list every ADR;
  - each package README has fixed sections and lists exactly the package's public names;
  - a decision that changes an ADR amends that ADR in the same pull request.
- **Legacy `src/`** keeps its basic lint. Only the freeze in ADR-0009 applies to it.

## Consequences
- A pull request cannot merge with a stale reference, an undocumented public name or an over-budget hot path.
- The checks are code and need their own tests; each one is tested with a seeded fault.
- Benchmarks on shared CI runners are noisy, so budgets carry margin and the VM numbers are the real measure.

## Alternatives considered
- **Review alone:** it is what let the drift above happen.
- **A documentation site generator:** adds a build to maintain and does not by itself detect staleness.

## Amendment, 2026-12-18: one rule file, hooks, and leading underscores
**Context.** The rules were written four times: `README.md` (which still described the legacy bot), `CLAUDE.md`, `.cursorrules` and `CONTRIBUTING.md`, and the copies had drifted. `.cursorrules` still described three capture backends, two of which had been removed, and `CLAUDE.md` listed six commit types against ten in `CONTRIBUTING.md`. Nothing ran before a commit, so a fault surfaced only in CI. In the legacy code half of all functions are private, and `Notifier` has 62 private methods out of 68, which is the shape the rewrite should avoid. The owner decided:
1. `README.md` is the single source of truth for people and for coding agents; `AGENTS.md` is a symbolic link to it.
2. Guidelines, patterns and naming conventions are enforced by lint and hooks, not by prose alone.
3. A name starts with `_` only where that makes sense, and this is checked before each commit.
4. The roadmap order stays as it is, and legacy `src/` is not refactored in place.

**Decision.**
- **Where the rules live.** Every rule is stated once, in `README.md`: coding standards with what enforces each, naming conventions, patterns, commit rules, hooks, and the rules for legacy fixes. `CONTRIBUTING.md` holds the process only. `docs/standards/` keeps the detail for logging and performance that the README points to. `AGENTS.md` is a symbolic link to `README.md`. `CLAUDE.md` is the one line `@README.md`, because Claude Code reads `CLAUDE.md` and follows the import. There is no `.cursorrules`. A check script (`agent_docs`) fails when the git index says otherwise. It reads git, not the disk, because a Windows clone without symbolic links checks `AGENTS.md` out as a text file. What only the old files knew about the legacy bot moved to `docs/legacy-bot.md`.
- **Hooks are a fourth layer.** They run the same tools earlier, and CI stays the authority:
  - git hooks, tracked in `.githooks/` and installed once per clone by `python -m maple_devtools.hooks.install`. pre-commit runs ruff on the staged copy of the Python files under `packages/`, where the underscore rules run. commit-msg checks the Conventional Commits format with a subject of at most 50 characters. pre-push runs pyright, import-linter and the check scripts. All of them block;
  - a Claude Code `PostToolUse` hook in the tracked `.claude/settings.json` lints each file an agent edits under `packages/` and hands the findings back to it;
  - CI gained one job for the one rule it did not run: commit messages, on pull requests.
- **Legacy gets no hook.** CI does not lint `src/` or `main.py`, and their lint is not clean (ruff with the root configuration reports 111 errors on `develop`), so a blocking hook there would stop every hotfix.
- **Leading underscores.** `_name` means one thing: not used outside its own module or class. Each part is enforced by a tool:
  - ruff `SLF001` (already on) stops attribute access from outside;
  - ruff `PLC2701` stops imports of private names across packages. It is a preview rule, switched on alone through `explicit-preview-rules`;
  - ruff `RUF052` stops a used local named `_x`. It is also a preview rule, and it checks local variables only;
  - the `private_names` check script covers the rest. It finds private imports within a package and used parameters named `_x`, and it caps private methods at 10 per class. Measured when the cap was set: 149 classes in `packages/*/src`, 132 with no private method, all but two at 9 or fewer. The two over it, `HorizontalWalker` (20) and `CaptureService` (14), carry a `# private-methods: N (why)` marker. They may not grow, and the marker goes once they are within the cap.

**Consequences.**
- An agent reads the same rules whether it opens `README.md`, `AGENTS.md` or `CLAUDE.md`, and a second copy of the rules fails a check.
- A lint fault reaches its author while the change is being made, at the commit, or at the push, before CI.
- The hooks call `uv run --no-sync`, so a new worktree needs `uv sync --all-packages` before its first commit.
- `HorizontalWalker` and `CaptureService` are known debts: the next change that grows either one has to split it first.

**Alternatives considered.**
- **The `pre-commit` framework,** which was preferred and tried first. Its migration mode keeps the Git LFS hook as `pre-push.legacy` and runs it from Windows Python, which cannot resolve the hook's `#!/bin/sh`, so every push failed. It also spent about 5 seconds of its own on each commit, against about 2 for the tracked hook.
- **`core.hooksPath` pointing at `.githooks/`:** a branch without that folder, which is `main` until its next milestone merge and every older `fix/*` branch, would run no hooks at all, Git LFS's included. The installed stubs run Git LFS on every branch instead.
- **Raising the private-method cap to 20, the current maximum:** it would allow nine more classes as large as the walker. Named markers keep the cap honest and show the debt where it is.
