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
```

### find-sources
For each legacy template it tries every size-compatible sprite:

- **sprite in template**: masked `TM_CCOEFF_NORMED` with the sprite's alpha, so
  background in the screenshot crop is ignored;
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

## Usage

```powershell
.\tools\wzdump\wzexport.ps1 -Paths 'UIWindow2.img','Basic.img'   # needs a MapleSEA install
uv run maple-assets find-sources
uv run maple-assets catalog            # first time only
uv run maple-assets extract --game-version <patch>
```

Paths may contain Korean node names; images are read with
`np.fromfile` + `cv2.imdecode` because `cv2.imread` can't open non-ASCII paths on Windows.

## Tests
`uv run pytest packages/assettools` runs on synthetic sprites with no game data needed.
Live verification against a running client is part of the `game-patch-day` runbook.
