# Runbook: game patch day

A MapleSEA patch can move, recolour or rename UI sprites. Re-extract and verify
before letting the fleet farm on new templates.

1. **Pause the fleet rollout.** VMs pull `main`, so don't merge asset changes until step 6 passes.
2. **Re-export WZ** on a PC with the patched client:
   `.\tools\wzdump\wzexport.ps1 -Paths <imgs listed in assets/catalog.toml>`
3. **Re-extract:** `uv run maple-assets extract --game-version <patch>`.
   Then check `git diff assets/manifest.json`: a changed `sha256` or size means the sprite changed in the patch.
   `extract` deletes every file under `assets/game` that the catalog does not list. Seven sprites the bot uses are not listed yet
   (`docs/port-backlog.md`): restore each with `git checkout -- assets/game/<file>` before committing.
   A missing WZ path makes `extract` fail. Search for the new node with
   `uv run maple-assets find-sources` and fix that entry in `assets/catalog.toml`.
   Use the full `extract` here, not `extract --add-only`: `--add-only` keeps every entry as it is
   and stops on one whose file changed, which after a patch is the point.
4. **Replay and parity tests:** `uv run pytest -m "not live"` (WZ templates against the recorded corpus).
5. **Live check on a Hyper-V MapleSEA client.** Connect over RDP (`mstsc /v:<vm-ip>`), log in yourself,
   and then return the session to the console (`tscon <id> /dest:console`) before disconnecting.
   Run `uv run pytest -m live` with `MAPLE_LIVE=1`. Any `review` entry that matched on screen is promoted to `wz`.
6. **Ship:** open a PR to `develop`, then merge to `main` at the next milestone after a soak.

## Adding an asset between patches
1. Add or change the entry in `assets/catalog.toml`. A screenshot crop with no WZ source gets
   `status = "legacy_screenshot"`; a crop the legacy bot loads whose `wz` or `review` entry pins the
   game sprite gets `pin_legacy = true`, which pins the crop as `<id>.legacy_crop`.
2. `uv run maple-assets extract --add-only`. It needs the WZ export (`--wz`) only for a new `wz` or
   `review` entry, and only from the game version in the manifest's header.
3. `git diff --minimal assets/`: the manifest only gains entries, and nothing under `assets/game`
   changes except a new entry's sprite. A second run must print `0 added`.
4. If legacy loads the file with `load_template`, add it to `PINNED_TEMPLATES` in
   `src/common/templates.py`, then run `uv run pytest tests/parity`.
