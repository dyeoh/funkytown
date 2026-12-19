# ADR-0005: UI assets extracted from game data, pinned by a manifest

- **Status:** accepted, amended 2026-12-19 (see the end)
- **Date:** 2026-11-27

## Context
- **Screenshot templates are fragile.** Legacy templates are cropped from screenshots, which bakes in the background, scaling, the capture backend and compression. Patches and UI changes break them silently.
- **Matching got worse in 2026.** The user reports that matching worked well before the early-2026 changes. Those changes were template optimisation (f9774ea, 2026-01-21), pre-screen hashing and skipping in February, and default template scaling in July.
- **The game data has the originals.** The MSEA client stores the UI art in WZ files, with an alpha channel and origin vectors. `tools/wzdump` (WzComparerR2) already extracts it for the lie detector.

## Decision
- **Catalog:** `assets/catalog.toml` maps asset ids to WZ paths.
- **Extraction:** `maple-assets extract` runs the wzdump scripts and writes the images plus `assets/manifest.json` (schema `maple_contracts.assets.AssetManifest`). The manifest records the game version, region and extractor SHA, and sha256, size, origin and alpha for each entry.
- **Matching:** uses the alpha channel as a mask (`TM_CCORR_NORMED` with mask), so backgrounds never affect a score.
- **Declared assets:** controllers declare `ASSETS`, validated at startup, so a missing asset fails fast.
- **After a game patch:** run `maple-assets verify`, review the manifest diff, then run the replay and live smoke tests (runbook `game-patch-day.md`).
- **Screenshot templates as a fallback:** only for elements with no WZ source, flagged `source="legacy_screenshot"` in the manifest.
- **Parity gate (P1):**
  - The WZ templates must reach recall ≥ legacy with false positives ≤ legacy on the replay corpus.
  - Measured against two references: the current baseline (`legacy-baseline`, `main` @ `c59e09e6` since 2026-12-13) and the pre-2026 matching code (`ref/matching-pre-2026`).

## Consequences
- Templates are exact and versioned, and patches show up as reviewable diffs.
- Extraction needs the game installed plus WzComparerR2 (Windows). CI consumes the committed manifest rather than re-extracting.
- Some rendered UI (scaled, composited or server-drawn) has no WZ source and stays on the flagged fallback path.

## Amendment, 2026-12-19: the registry as built (R3, second part)
- **The registry:** `maple_vision.assets.registry.AssetRegistry` reads `assets/manifest.json` and serves an image by asset id. Every load reads the file, checks its sha256, decodes it as stored and checks width, height and alpha against the entry. It raises `AssetError` on an unknown id, a file outside the assets folder (an absolute path, a `..` that climbs out, a link out), a missing file, a changed file, a size or alpha unlike the entry, or a file that cannot be read or decoded. Nothing is cached: assets are loaded at start-up, not per frame.
- **"Size" is width and height.** The manifest has no byte count; the sha256 covers the bytes.
- **Declared assets:** `AssetRegistry.require(ids)` checks a set of ids at once and names every problem. The agent's controllers will declare `ASSETS` and the agent will call it at start-up (R6); until then nothing declares `ASSETS`.
- **`maple-assets verify` was never built.** A game patch is checked offline by the parity test of the committed manifest (`tests/parity/test_asset_registry_parity.py`) and in game by `maple-assets verify-live`.
- **Legacy does not fail fast.** The legacy `load_game_asset` goes through the registry, but a sprite that fails a check, or any error in the registry, is answered by the legacy read and the fault is reported by the start-up health check, which does not stop the bot. Failing fast in legacy would change what a running bot does; it is listed in `docs/port-backlog.md`.
- **The manifest does not yet pin every sprite under `assets/game`.** Nine were missing from the catalog; since the Lie Detector's OK button was pinned (2026-12-20) seven are, and `maple-assets extract` would delete them (`docs/port-backlog.md`).
- **Still open:** the matching method (`TM_CCOEFF_NORMED`, as legacy, against `TM_CCORR_NORMED` above) and the switch to WZ templates with the parity gate (P1), which needs a labelled replay corpus.
