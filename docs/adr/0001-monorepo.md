# ADR-0001: One uv monorepo, ported by strangler

- **Status:** accepted, amended 2026-12-14 (see the end)
- **Date:** 2026-11-27

## Context
- **Three repos have drifted apart:**
  - funkytown, the bot: about 30k LOC.
  - bubut, the rune and lie detector solver service.
  - mushroom-world, the Hyper-V fleet orchestrator.
- **Incident:** funkytown removed its control API (c8572d2), but mushroom-world, which pins funkytown as a submodule, still calls it. The rotation, restart and credential-push features have been silently broken since.
- **Duplication:** shared types (states, payloads) are duplicated by hand in each repo.

## Decision
- **One repo:** the funkytown repo becomes the monorepo (it keeps its history and Forgejo remote).
- **Workspace:** the root `pyproject.toml` is a uv workspace, and new code lives in `packages/*`:
  - `contracts`: wire models and the API route table.
  - `core`: timing, bus, FSM, settings, secrets, logging.
  - `vision`, `input`, `solver`, `agent`, `ui`, `orchestrator`, `assettools`.
- **Dependency direction**, enforced by import-linter:
  - `contracts` < `core` < `vision`, `input` < `solver` < `agent`;
  - `ui`, `orchestrator` and `assettools` may use `contracts` and `core` only.
- **The legacy bot stays in place** (`src/`, `main.py`, `resources/`) as the root workspace member until the cutover.
- **Strangler port:**
  - Each subsystem is ported on its own `port/*` branch and worktree, branched from the integration branch `develop`.
  - It merges back into `develop` (no-ff) when its parity tests and in-game scenario pass.
  - `develop` merges into `main` only at phase milestones, after a soak, because `main` is what the fleet runs.
  - Fleet VMs move over one at a time after their own soak.
- **bubut and mushroom-world:** inference code and exported models are copied into the packages during their port phases, recording the source commit in the commit message. Training and research stay in bubut (ADR-0008).

## Consequences
- **One lockfile, one CI, atomic cross-package changes.** Contract drift becomes a CI failure, not a production incident.
- **Two coexisting worlds** until cutover: legacy `src/` (basic lint and typing) and `packages/` (strict). Root config versus `packages/ruff.toml` and `packages/pyrightconfig.json` keep them separate.
- **The root project depends on Windows-only wheels.** Linux CI therefore installs only the platform-neutral packages, and a Windows runner covers the rest.
- **Fleet updates** are bundles copied to each machine (ADR-0011), not `git pull`.

## Alternatives considered
- **Separate repos plus a shared contracts package:** keeps the version skew that caused the incident.
- **Big-bang rewrite:** nothing new runs in game until the end; too risky for a live fleet.
- **New `maple` repo:** loses funkytown's history and Forgejo setup for no gain.

## Amendment, 2026-12-14
- **Solver** moved below `agent` as a library (ADR-0008); it was a separate service beside it.
- **`ui`** added as a package: the desktop window is a client of the agent's API (ADR-0002).
- **Orchestrator** became optional (ADR-0007).
- **Leaf packages go live through the legacy bot** before the cutover (ADR-0009); "nothing new runs until the end" no longer holds.
- **Fleet updates** are bundles, and packages share one version (ADR-0011).
