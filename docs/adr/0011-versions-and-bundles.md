# ADR-0011: One version, and deploys as bundles

- **Status:** accepted, amended 2026-12-23 and 2026-12-27 (see the end)
- **Date:** 2026-12-14

## Context
- **November's plan** gave each package its own semantic version and tags, and assumed VMs update with `git pull`.
- **What happened:** the VMs are not git checkouts. Files are copied onto their disks offline by `scripts/vm/Repair-GuestOffline.ps1`, and `/version` reports `1.37.0` with no revision whatever was deployed. The VMs' Python has none of the new packages' dependencies (`pydantic`, `structlog`).
- **Nothing consumes the packages separately:** they are built, tested and deployed together.

## Decision
- **One version for the workspace.** Packages are not versioned or tagged on their own. The root version tracks the legacy bot until the cutover, which is `2.0.0`.
- **API versions are separate from the product version.** `maple_contracts.api.v1` is frozen to additive changes from the first agent that serves it (roadmap R6; decided 2026-12-24, when R5 was complete but nothing served it yet); a breaking change after that is a `v2` module. Until then nothing implements or calls it, and it may still be corrected (as the capture backend values were on 2026-12-14).
- **A bundle is the unit of deployment:** a self-contained folder holding the code, a Python environment with every dependency already installed, and a build stamp (version, commit, build time, SHA-256 of the bundle manifest).
- **The UI is an optional part of a bundle.** `maple-ui` and its Qt libraries are left out of a bundle for a headless VM. Their size is measured when the UI is built (roadmap R6); only the Qt modules the UI uses are bundled.
- **The agent reports its build stamp** in `/version` and in its snapshot, so "what is running" has one answer.
- **Delivery:** the offline VM tool copies a bundle next to the previous one and switches a pointer, so a rollback is switching back. The orchestrator will trigger the same steps later (ADR-0007). A game machine needs neither git nor internet.
- **The git-pull updater is not carried into the rewrite.** Hot reload of routines and command books stays, fed by a bundle's `resources/`.

- **First step, roadmap R1 (2026-12-14):** the VMs keep their existing environment and scheduled task. New dependencies are installed into that environment from a wheelhouse, offline, by a run-once script that refuses to change a package already installed; the deploy writes the build stamp and can restore the files of an earlier deploy (`docs/runbooks/vm-deploy.md`). The self-contained bundle with a pointer switch needs our own launcher, which arrives with the agent (R6).

## Consequences
- Every deploy is identifiable and reversible.
- Bundles are large (the rune model alone is 244 MB): the tool copies only what changed between two bundles.
- The per-package Commitizen settings are removed.

## Alternatives considered
- **Per-package versions:** bookkeeping with no consumer.
- **Installing dependencies on the VM from the internet:** the VMs must work offline, and an install can fail half way.
- **Keeping git checkouts on the VMs:** was abandoned in practice; it also needs credentials on every VM.

## Amendment, 2026-12-23: what makes an addition harmless
**Context.** v1 is frozen to additive changes, but every model refused unknown fields and every enum was closed. A field, a state or an event added by a newer agent would have been an error in an older UI or orchestrator, so no change was really additive.

**Decision.**
- **Requests are strict:** an agent refuses a field, a kind or a value it does not know, because it must not half-understand an order.
- **Responses and events are open** (`Report`): a reader ignores fields it does not know.
- **An enum in a response or an event is open** (`OpenEnum`): a value a reader does not know reads as `UNKNOWN`. An event or a command result of an unknown type reads as `UnknownEvent` (its envelope keeps its `seq`) or `UnknownResult`. A known type with wrong fields is still an error.
- **`ClientPoint` and `ClientBox` are closed,** because requests use them too. They will not grow.
- **After the freeze these are additive:** a new optional request field, a new field in a response or an event, a new value of an open enum, a new event, result, command kind or route. Not additive: removing or renaming anything, a new meaning or a narrower range for a field, and changing which fields go with a command state that already exists.

**Alternatives considered.**
- **A documented rule that clients parse loosely, with strict models:** each client would have to write its own tolerant copy of the models.

## Amendment, 2026-12-27: the shape of a bundle
Proposed with the agent's third part (`scripts/vm/Build-AgentBundle.ps1`, `maple_agent.bundle`). It fills in "a self-contained folder" and changes nothing above.

**A bundle has an interpreter of its own.** Both ways were measured on the development PC:

| | Own interpreter (chosen) | The VM's interpreter, the bundle's packages first on its path |
|---|---|---|
| On disk | 181.5 MB, 3321 files: 41 MB interpreter, 140 MB packages, 0.2 MB assets | 141 MB |
| Needs on the VM | Windows | the legacy bot's environment, as it is today |
| Risk | the interpreter's fixes come with a new bundle only | the VM's older `maple-*` wheels and whatever else is installed there stay on the path: a module that is missing in the bundle is quietly taken from there. A repair of that environment changes the agent |

- **The search path is a file,** `python311._pth` beside `python.exe`. With it Python takes nothing from `PYTHONPATH`, `PYTHONHOME`, the registry or the user's folder.
- **Layout:** `python/` (the interpreter, and all packages in its `Lib/site-packages`), `assets/`, the starters, `bundle_manifest.json` and `build_stamp.json`. The agent finds its assets as in a checkout: at or above its own file.
- **The manifest** lists every file with its size and SHA-256; the stamp holds the SHA-256 of the manifest. What starts the agent checks both first, and starts nothing when a file is missing, changed, or too many among the code and the assets.
- **Compiled files are made by the build,** and are not checked against their sources: the program starts faster and writes nothing into its folder.
- **From the internet comes only what `uv` fetches:** a uv-managed Python of a fixed version, and the wheels of `uv.lock`, checked against its hashes.
- **The first bundle is watch-only.** It leaves out the Interception package, which comes from git and not from PyPI, so an agent from it could not send input whatever its settings say. It also leaves out every asset such an agent does not read (the rune model of 244 MB among them), `opencv-python` (the headless build of the same version gives the same module), OpenCV's video reader, `tkinter`, `pip` and the tests. Part 4 of `docs/plans/agent.md` has to say how the driver package gets in.
- **Not built yet:** the folder beside the previous one and the pointer between them. The watch-only check has one folder, `C:\funkytown\agent-bundle`, which the next copy replaces; the switch comes with the cutover (part 13).
