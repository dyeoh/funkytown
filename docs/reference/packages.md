# Packages

Generated from each package's `pyproject.toml` by `python -m maple_devtools.checks --write`. Do not edit.
The allowed import directions are enforced by `.importlinter`.

| Package | Purpose | Uses (workspace) | Third-party |
|---|---|---|---|
| `maple-agent` | Bot runtime: movement, routine engine, game/login controllers, watchdogs, control API | `maple-contracts`, `maple-core`, `maple-input`, `maple-solver`, `maple-vision` | `pydantic` |
| `maple-assettools` | Game-data asset pipeline: WZ sprite source finding, catalog and manifest building, verification | `maple-contracts`, `maple-core` | `numpy`, `opencv-python-headless` |
| `maple-contracts` | Versioned wire contracts (pydantic v2) shared by the maple agent, solver and orchestrator | — | `pydantic` |
| `maple-core` | Runtime foundations for maple: timing, event bus, FSM, settings, secrets, logging | `maple-contracts` | `keyring`, `pydantic`, `structlog`, `tomli-w` |
| `maple-devtools` | Repository checks and generated references (ADR-0010); never imported at run time | — | — |
| `maple-input` | What the bot presses: key and mouse backends, the held-key guard, key state and device self-test | `maple-contracts`, `maple-core` | `interception-python` |
| `maple-solver` | What the bot works out from pictures: the model manifest and the solvers (rune today), frames in and answers out | `maple-core` | `numpy`, `opencv-python-headless`, `requests` |
| `maple-vision` | What the bot sees: capture, frame buffer, recorder, minimap, template matching, the asset registry | `maple-contracts`, `maple-core` | `numpy`, `opencv-python-headless`, `windows-capture` |
