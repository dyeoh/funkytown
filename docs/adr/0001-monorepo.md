# ADR-0001: One uv monorepo, ported by strangler

- **Status:** accepted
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
  - `vision`, `input`, `agent`, `solver`, `orchestrator`, `assettools`.
- **Dependency direction**, enforced by import-linter:
  - `contracts` < `core` < `vision`, `input` < `agent`;
  - `solver` may use `contracts`, `core` and `vision`;
  - `orchestrator` may use `contracts` and `core`.
- **The legacy bot stays in place** (`src/`, `main.py`, `resources/`) as the root workspace member until fleet cutover. VMs that `git pull` `main` keep running it unchanged.
- **Strangler port:**
  - Each subsystem is ported on its own `port/*` branch and worktree, branched from the integration branch `develop`.
  - It merges back into `develop` (no-ff) when its parity tests and in-game scenario pass.
  - `develop` merges into `main` only at phase milestones, after a soak, because the fleet pulls `main`.
  - Fleet VMs move over one at a time after their own soak.
- **bubut and mushroom-world:** their code is copied into the packages during their port phases, recording the source commit in the commit message. Their own repos stay as read-only history.

## Consequences
- **One lockfile, one CI, atomic cross-package changes.** Contract drift becomes a CI failure, not a production incident.
- **Two coexisting worlds** until cutover: legacy `src/` (basic lint and typing) and `packages/` (strict). Root config versus `packages/ruff.toml` and `packages/pyrightconfig.json` keep them separate.
- **The root project depends on Windows-only wheels.** Linux CI therefore installs only the platform-neutral packages, and a Windows runner covers the rest.
- **Fleet updates:** VMs running the git-pull updater will see new commits on `main`. They are harmless to the legacy runtime, but code changes trigger `.update_pending`.

## Alternatives considered
- **Separate repos plus a shared contracts package:** keeps the version skew that caused the incident.
- **Big-bang rewrite:** nothing new runs in game until the end; too risky for a live fleet.
- **New `maple` repo:** loses funkytown's history and Forgejo setup for no gain.
