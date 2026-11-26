# wzdump

PowerShell 5.1 scripts that read the MapleStory (MSEA) client data through
WzComparerR2's `WzComparerR2.WzLib.dll`. They only read the client files and
never modify them.

Moved from bubut (`tools/wzdump`, bubut@b9e38f1) into the monorepo in P1 (ADR-0005).

## Client layout
- **Split-WZ layout:** MSEA uses `Data/<Folder>/<Folder>_000.wz`, and the actual pixels live in `Data/UI/_Canvas/_Canvas_*.wz`.
- **Stubs:** in the UI tree, every PNG is a 1x1 stub carrying an `_outlink` into `_Canvas`. `wzexport.ps1` follows that link.

## Scripts
```powershell
# find nodes by name (UI + String)
.\wzsearch.ps1 -Pattern 'LieDetect|Violet|Macro'
# find nodes by name in any Data folder
.\wzfind.ps1 -Folders 'Etc' -Pattern '(?i)font|blur'
# print a node tree (any folder)
.\wztree.ps1 -Folders 'UI' -Paths 'UIWindow7.img\lieDetector' -MaxDepth 4
# export PNGs + properties.tsv; output paths keep the folder: UI\Basic.img\...
.\wzexport.ps1 -Paths 'Basic.img','MapHelper.img\minimap' -Folders 'UI','Map'
# export raw blobs (embedded TTF fonts) + MSDF atlases (default Etc/Font.img)
.\wzrawexport.ps1
# search String values
.\wzstrings.ps1 -Pattern 'Lie Detector'
# contact sheet for eyeballing
uv run python sheet.py <dir> <out.png> [min_side] [max_files]
```

- **Default outputs:** `assets/wz/raw` and `assets/wz/fonts`, both gitignored. The committed source of truth is `assets/catalog.toml` plus `assets/manifest.json` and the files they list (`maple-assets extract`).

## Environment overrides
- `WCR2_LIB`: the WzComparerR2 `Lib` folder.
- `MAPLE_DATA`: the client's `Data` folder.

## After a game patch
Follow `docs/runbooks/game-patch-day.md`:
1. Re-export.
2. `maple-assets verify`.
3. Review the manifest diff.
4. Run the replay and live smoke tests.
