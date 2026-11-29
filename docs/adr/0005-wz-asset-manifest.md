# ADR-0005: UI assets extracted from game data, pinned by a manifest

- **Status:** accepted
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
  - Measured against two references: the current baseline (`legacy-baseline`, `main` @ `9c1f68ae` since 2026-11-29) and the pre-2026 matching code (`ref/matching-pre-2026`).

## Consequences
- Templates are exact and versioned, and patches show up as reviewable diffs.
- Extraction needs the game installed plus WzComparerR2 (Windows). CI consumes the committed manifest rather than re-extracting.
- Some rendered UI (scaled, composited or server-drawn) has no WZ source and stays on the flagged fallback path.
