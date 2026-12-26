# Architecture decision records

One file per decision. Copy `0000-template.md` for a new one. A decision that changes an earlier ADR amends that ADR in the same pull request (ADR-0010).

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](0001-monorepo.md) | Monorepo, packages and their layers | accepted, amended 2026-12-14 |
| [ADR-0002](0002-appcontext-and-event-bus.md) | AppContext, event bus, and the UI as a client | accepted, amended 2026-12-14 and 2026-12-25 |
| [ADR-0003](0003-thread-model-and-preemption.md) | Thread model, preemption and timing | accepted, amended 2026-12-14, 2026-12-24 and 2026-12-25 |
| [ADR-0004](0004-capture-probing.md) | One capture backend with a health check | accepted, amended 2026-12-14 |
| [ADR-0005](0005-wz-asset-manifest.md) | WZ asset manifest | accepted |
| [ADR-0006](0006-secrets.md) | Secrets | accepted, amended 2026-12-14, 2026-12-24 and 2026-12-25 |
| [ADR-0007](0007-ways-of-running-and-control-surface.md) | Ways of running, and one control surface | accepted, amended 2026-12-23, 2026-12-24 and 2026-12-25 |
| [ADR-0008](0008-solver-as-a-library.md) | Solvers are a library; local and central mode | accepted |
| [ADR-0009](0009-legacy-adoption-and-freeze.md) | Legacy adopts leaf packages; the rest is frozen | accepted |
| [ADR-0010](0010-standards-and-their-enforcement.md) | Standards are enforced by tools; README.md is the one rule file | accepted, amended 2026-12-18 |
| [ADR-0011](0011-versions-and-bundles.md) | One version, and deploys as bundles | accepted, amended 2026-12-23 and 2026-12-27 |
