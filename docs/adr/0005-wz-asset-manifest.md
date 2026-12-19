# ADR-0005: UI assets extracted from game data, pinned by a manifest

- **Status:** accepted, amended 2026-12-19 and twice on 2026-12-20 (see the end)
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

## Amendment, 2026-12-20: screenshot templates through the registry (R3, third part)
- **Decoding on request.** `AssetRegistry.load(id, decode=...)` checks the file as stored (sha256, width, height, alpha) and then decodes it as stored (the default), in gray or in colour (`Decode`). Gray and colour are made by OpenCV's file reader, as `cv2.imread(path, flag)` makes them, not by converting the stored image: on the legacy screenshot templates the two grays differ by up to 71 levels, because the PNG reader applies a file's gamma chunks.
- **By file name.** `AssetRegistry.entry_for_file(file)` finds the entry that pins a file by its exact name in the manifest. The legacy `load_template` uses it: a file under `assets/` that the manifest pins by the very name legacy reads comes from the registry, checked and decoded with legacy's flag; anything else is read as before. As for the sprites, a pinned template that fails a check, or any error in the registry, is answered by the legacy read and named by the start-up health check, which does not stop the bot.
- **Pinning more screenshot templates waits.** `maple-assets extract` rebuilds the whole manifest: it needs the WZ export for every `wz` entry, writes a new `extracted_at` and `extractor_sha`, and deletes the unpinned sprites under `assets/game`. The Lie Detector's OK button was pinned (in place of the stale `ui.dialog.lie_detector_passed_ok`) by running `extract` on a copy of the assets folder and copying the two new entries into the committed manifest; the other entries came out identical. The templates legacy loads that are still unpinned are listed in `docs/port-backlog.md`.

## Amendment, 2026-12-20: a second entry for a crop, and adding without rebuilding (R3, templates)
- **A second entry for a crop legacy still loads.** One catalog entry gave one manifest entry, and for a `wz` or `review` entry that entry pins the game sprite, `game/<id>.png`. The screenshot crop the legacy bot still loads for the same thing was pinned nowhere. Now the catalog marks such an entry `pin_legacy = true`, and the manifest gets a second entry for the crop, right after the sprite's: id `<id>.legacy_crop`, `source = "legacy_screenshot"`, an empty `wz_path`, the crop's file. The contract (`maple_contracts.assets`) does not change. The suffix gives an id no sprite has, and it says what the entry is.
- **One file, one entry.** `maple-assets extract` refuses a catalog in which two entries would share an id or a file, also in another letter case: Windows takes the two for one file, and `AssetRegistry.entry_for_file` finds only the first entry of a file. The parity tests check the committed manifest the same way, and that each file is spelled as it is on disk, because CI's file system is case-sensitive.
- **Who reads the second entry.** The registry serves it by id and by its file; the legacy `load_template` finds it by the name it reads. `load_game_asset` reads `game/<id>.png` by the sprite's id and never meets it. `verify-live` reads the catalog, not the manifest, and does not change. Only `build_manifest` assumed one entry per catalog entry; the entries the catalog asks for are now listed by `maple_assettools.manifest.plan`.
- **Adding without rebuilding.** `maple-assets extract --add-only` adds the entries the manifest lacks and changes nothing else. Every entry already there keeps its bytes and its place; a new one goes right after the entry before it in catalog order, so the entries are those a full `extract` would write. The header is kept: `game_version`, `extracted_at` and `extractor_sha` still say when the WZ sprites were extracted, and an entry added later is dated by its commit. Nothing under `assets/game` is changed or deleted; the only file written there is the sprite of a new `wz` or `review` entry, copied from the export, which is read for nothing else. Screenshot crops need no export. When an entry already in the manifest no longer matches its file or the catalog, when the manifest has an entry the catalog does not ask for, or when a new entry cannot be described, it writes nothing, names each problem and exits 1. It never rewrites an entry quietly: a changed file is a patch or a mistake, and both need a person, then the full `extract`.
- **This replaces "Pinning more screenshot templates waits"** in the amendment above. All 89 screenshot templates under `assets/` that legacy loads with `load_template` are pinned (31 before, 58 added by `--add-only` without the WZ export: 53 as second entries, 5 with new `legacy_screenshot` catalog entries), and the start-up check covers them. The full `extract` still deletes the seven sprites under `assets/game` that no entry names (amendment of 2026-12-19); `--add-only` does not.
