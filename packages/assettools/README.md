# maple-assettools

Offline build tool that turns MapleStory WZ game data into the template assets
the bot matches against (ADR-0005). Nothing at runtime imports it
(import-linter: `assettools-offline`).

## Pipeline

```
tools/wzdump/wzexport.ps1           WZ -> assets/wz/raw/<Folder>/<img>/.../*.png + properties.tsv   (gitignored)
maple-assets find-sources            legacy screenshot templates -> ranked WZ candidates               (build/sources/)
maple-assets catalog                 report -> assets/catalog.toml (hand-reviewed source of truth)
maple-assets extract                 catalog -> assets/game/<id>.png + assets/manifest.json            (committed)
maple-assets extract --add-only      catalog -> only the entries assets/manifest.json lacks             (committed)
```

### find-sources
For each legacy template it tries every size-compatible sprite:

- **sprite in template**: masked `TM_CCOEFF_NORMED` over the sprite's fully
  opaque pixels only. Background in the screenshot crop is ignored, and so are
  the soft edge pixels, which the game blends over whatever lies behind. The
  opaque pixels must cover at least a quarter of the sprite and 30% of the
  crop; a sprite with fewer is not scored at all. A sprite with no opaque pixel,
  or whose opaque pixels are all one grey (white text, whose shape is in the
  alpha), is scored on every visible pixel put on black, as before; that is
  right on a dark background only;
- **template in sprite**: the template is a crop of a larger sprite (window headers).

Grayscale scores find the structure. Near-ties are then re-ranked by masked
colour agreement (the right button *state*: normal, hover, disabled), and then
by node name (the WZ reuses identical art under several names, e.g.
`minimap/rune` and `minimap/baldrixCrack2`). It writes `sources.json` and a
`sources.png` contact sheet (template | best sprite | score) to review.

### catalog statuses
| status | meaning |
|---|---|
| `wz` | grayscale ≥ 0.95 and colour ≥ 0.90 |
| `review` | grayscale ≥ 0.85; confirm the node/state on a live MapleSEA client |
| `legacy_screenshot` | no WZ source yet (rendered text, NPC art, unexported imgs); the screenshot stays as a flagged fallback |

`catalog` refuses to overwrite an existing catalog without `--force`, because
the catalog holds review decisions.

### A crop legacy still loads: `pin_legacy`
The manifest entry of a `wz` or `review` id pins the game sprite,
`game/<id>.png`. When the legacy bot still loads the screenshot crop of that
id (the catalog's `legacy` file), `pin_legacy = true` in the catalog pins the
crop too, by a second entry placed right after the sprite's:

| field | value |
|---|---|
| `id` | `<id>.legacy_crop` (`manifest.crop_id`) |
| `source` | `legacy_screenshot` |
| `wz_path` | empty |
| `file` | the crop, relative to `assets/` |

Both `extract` and `extract --add-only` write it. The id is never a sprite's
id, and the suffix says what the entry is. Two entries may not share an id or
a file, not even in another letter case: `extract` refuses such a catalog,
because Windows would take the two for one file and a lookup by file name
(`AssetRegistry.entry_for_file`) would find only the first. `pin_legacy` on
a `legacy_screenshot` entry is refused too: that entry pins the crop already.
`verify-live` reads the catalog, not the manifest, and is not affected.

### extract and extract --add-only
`extract` rebuilds the whole manifest: it needs the WZ export for every `wz`
and `review` entry, writes a new header (`game_version`, `extracted_at`,
`extractor_sha`) and deletes every file under `assets/game` that no entry
names. Run it after a game patch.

`extract --add-only` adds the entries the manifest lacks and changes nothing
else:

- every entry already there stays byte for byte as it is, in its place; a new
  one goes right after the entry before it in catalog order, so the entries
  come out as `extract` would write them;
- the header is kept: `extracted_at`, `extractor_sha` and `game_version` still
  say when the WZ sprites were extracted. An entry added later is dated by its
  commit (`git log -p assets/manifest.json`);
- nothing under `assets/game` is changed or deleted. The only file written
  there is the sprite of a new `wz` or `review` entry, copied from the export,
  which is read for nothing else: adding screenshot crops needs no export.
  Add a sprite only from an export of the game version in the header; after a
  patch, run the full `extract`;
- a new sprite already under `assets/game` (one no entry named) is pinned as
  it is when it equals the export's, and refused when it differs.

It writes nothing, names every problem and exits 1 when an entry already in
the manifest no longer matches its file (sha256, width, height, alpha) or the
catalog (`file`, `wz_path`, `source`), when the manifest has an entry the
catalog does not ask for, when a new entry's file or export sprite is not
there, or when the manifest is not in the exact form `extract` writes. Such an
entry is never rewritten quietly: a changed file means a patch or a mistake,
and both need a person. The origin of an entry already there is not checked;
that needs the export. `--game-version` is refused with `--add-only`. A second
run with nothing new writes nothing.

## Usage

```powershell
.\tools\wzdump\wzexport.ps1 -Paths 'UIWindow2.img','Basic.img'   # needs a MapleSEA install
uv run maple-assets find-sources
uv run maple-assets catalog            # first time only
uv run maple-assets extract --game-version <patch>
uv run maple-assets extract --add-only          # a new catalog entry, between patches
```

Paths may contain Korean node names; images are read with
`np.fromfile` + `cv2.imdecode` because `cv2.imread` can't open non-ASCII paths on Windows.

## Public API
<!-- public-api:start -->
Generated by `python -m maple_devtools.checks --write`. Do not edit between the markers.

| Module | Public names |
|---|---|
| `maple_assettools.capture` | `FrameSampler`, `capture`, `fetch_frame`, `fetch_state`, `frame_name`, `has_game_window`, `may_save` |
| `maple_assettools.catalog` | `Entry`, `Status`, `asset_id`, `build_catalog`, `build_entry`, `classify`, `load_catalog`, `state_siblings`, `to_toml` |
| `maple_assettools.cli` | `capture_cmd`, `catalog_cmd`, `extract_add_only_cmd`, `extract_cmd`, `find_sources_cmd`, `main`, `verify_live_cmd` |
| `maple_assettools.live` | `AssetResult`, `FrameCounts`, `Match`, `Verdict`, `best_match`, `containment`, `crop_roi`, `load_frames`, `parity_failures`, `result_json`, `verdict`, `verify_entry`, `verify_live` |
| `maple_assettools.manifest` | `Addition`, `FileFacts`, `Planned`, `add_missing`, `build_manifest`, `copy_new`, `crop_id`, `file_facts`, `git_sha`, `plan`, `prune_game_dir`, `read_manifest`, `read_origins`, `remove_files`, `serialise`, `sha256`, `spelled_as_on_disk`, `write_manifest` |
| `maple_assettools.sources` | `Candidate`, `Relation`, `SpritePixels`, `TemplateImage`, `color_score`, `find_sources`, `load_template`, `name_match`, `name_tokens`, `relation_for`, `score_pair`, `sprite_pixels` |
| `maple_assettools.sprites` | `Sprite`, `has_alpha`, `imread_any`, `iter_sprites`, `load_bgr_and_mask`, `load_gray_and_mask`, `read_png_header`, `wz_path_for` |
<!-- public-api:end -->

## Dependencies
- **Depends on:** `maple-contracts`, `maple-core`, `numpy`, `opencv-python-headless`.
- **Imports from maple:** `maple_contracts`, `maple_core`; no runtime package may import it (import-linter).

## Tests
`uv run pytest packages/assettools` runs on synthetic sprites with no game data needed.
Live verification against a running client is part of the `game-patch-day` runbook.
