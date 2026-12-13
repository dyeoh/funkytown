# ADR-0010: Standards are enforced by tools, and documents are checked

- **Status:** accepted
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
