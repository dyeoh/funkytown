# Deploying to a game VM

A VM is not a git checkout and may have no network. Everything reaches it through
`scripts/vm/Repair-GuestOffline.ps1`, which shuts the VM down, mounts its disk on the host,
copies files and starts it again. Run it from an elevated PowerShell on the host.

The VM runs the bot from `C:\funkytown` with the environment in `C:\funkytown\.venv`,
started by a scheduled task at logon.

The VMs are Maple (`10.0.100.10`), Maple2 (`10.0.100.11`) and Maple3 (`10.0.100.12`).
Building a new one is in `docs/runbooks/vm-new.md`.

## 1. Code that needs a new or changed package: environment first
The legacy bot uses `maple_vision` and its dependencies from the VM's environment. They are
installed from a wheelhouse, offline, **before** any bot code that imports them is deployed.

```powershell
# on the host, in the repository: wheels of our packages and of every locked dependency
.\scripts\vm\Build-Wheelhouse.ps1

# copy it in and run the install once at the next logon; bot code is not touched
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce Invoke-GuestInstall.ps1 `
    -GuestFolder "$PWD\dist\wheelhouse=wheelhouse"
```

`Invoke-GuestInstall.ps1` plans the install first and refuses to go on if it would replace
a compiled package that is already installed (numpy, opencv: the bot may have its files
loaded). Pure-Python packages may be upgraded, and our own `maple-*` packages are always
refreshed. It then imports the new packages with the bot's Python and writes
the result to `C:\funkytown\logs\debug\deploy\install_<time>.json`.

Read the result from the host:
```
GET http://<vm>:8377/debug                      # lists debug/deploy/install_*.json
GET http://<vm>:8377/debug/file?path=debug/deploy/install_<time>.json
```
Go on only when it says `"ok": true`. If it does not, the bot is running exactly as before,
and `stage` says where the install stopped.

### Updating our own packages afterwards
Once the bot imports `maple_vision`, a run-once install at logon would race the bot's start.
A new build of our own packages therefore goes in while the VM is off:
```powershell
.\scripts\vm\Build-Wheelhouse.ps1
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce None -WriteStamp `
    -GuestWheel (Get-ChildItem dist\wheelhouse\maple_*.whl).FullName
```
`maple_input` goes in the same way. Its one third-party dependency, the Interception package, is the legacy bot's own and is already on the VM; `Build-Wheelhouse.ps1` therefore builds the `maple_input` wheel without exporting that dependency. Before the first deploy of bot code that uses `maple_input`, check the VM's copy of the package: export `.venv\Lib\site-packages\interception` with `-ExportFolder` and confirm its `key_down` takes a `delay`.

`maple_solver` goes in the same way. Its third-party dependencies are numpy and OpenCV
(which `maple_vision` brings) and requests, the legacy bot's own; `Build-Wheelhouse.ps1`
builds its wheel without exporting them. The bot code that uses it needs two more files on
the VM: `assets/models.toml` (the model manifest) and the new `src/modules/rune_solver.py`;
`src/detection/rune_model.py` is no longer used. The model file
`assets/detection/rune/rune_yolov4_mish_416.onnx` must be the one the manifest names (size
and sha256), or the bot runs the rune solver without a model.

The captcha reader (`maple_solver.captcha`) is in the same wheel. Its bot code is the new
`src/detection/captcha_solver.py` and `src/detection/captcha_names.py`, with an
`assets/models.toml` that lists the six captcha network files; the network files
themselves (`assets/detection/lie_detector/captcha_clip/*.onnx`), `reader.json` and
`names.txt` are unchanged and already on the VM. A network file that differs from the
manifest (size or sha256) means no captcha reader: the bot then hands every Lie Detector to
a person, as it does when the files are missing.

The text Lie Detector around the reader (`maple_solver.lie_detector`) is in the same wheel.
Its bot code is the new `src/detection/lie_detector.py` and `src/game/lie_detector.py`; they
need the `maple_solver` wheel of the same build (an older wheel has no `lie_detector` module
and the bot stops at import). They read the notice's pictures as before, through
`src/common/templates.py` and the asset registry (`assets/manifest.json`, the OK button
sprites and `ui/dialog/lie_detector_passed_text.png`), which the VMs already have. No other
file changes.

The Lie Detector's entry notice (`maple_solver.entry_notice`) is in the same wheel. Its bot
code is the new `src/detection/starburst.py` and `src/detection/starburst_text.py`, with
`src/common/templates.py` (it pins the notice's template) and three asset files:
`assets/manifest.json` (its entry for `detection/lie_detector/starburst_text_edges.png`),
`assets/catalog.toml` and `assets/models.toml` (its entry for the text check's weights,
`starburst_text_weights.npy`). The template and the weights themselves are unchanged and
already on the VM. The bot code needs the `maple_solver` wheel of the same build (an older
wheel has no `entry_notice` module and the bot stops at import). A weights file that differs
from `assets/models.toml` is not used: the notice is still clicked, its text score is not
recorded. The clicker (`src/modules/starburst_clicker.py`) and the notifier do not change.

The Violetta minigame (`maple_solver.violetta`) is in the same wheel. Its bot code is the new
`src/detection/violetta_fit.py` and `src/detection/violetta_tracker.py`, with one asset file:
`assets/models.toml` (its entry `violetta_figures`). The network
(`assets/detection/lie_detector/violetta_msea_net3.onnx`) and the sprites are unchanged and
already on the VM; the solver (`src/modules/violetta_solver.py`) does not change.
The bot code needs the `maple_solver` wheel of the same build (an older wheel has no `violetta`
module and the bot stops at import). Do not leave `assets/models.toml` out: without the entry, or
with a network file that differs from it, the solver cannot start and the bot does not answer the
round. Deploy `src/modules/notifier.py` with it: from 2026-12-23 it still records such a round and
sounds the siren; the older one did neither (`docs/port-backlog.md`). Check the network's sha256 on the VM
before the deploy: it must be the `sha256` of the `violetta_figures` entry in `assets/models.toml`.

The figure minigame (`maple_solver.figure`) is in the same wheel. Its bot code is all twelve files of
`src/detection/figure/`; deploy them together, they import each other. It has no model and no new
asset: the sprites (`assets/game/ui.figure.*.png`) and the benchmark clip are unchanged and already
on the VM, and the solver (`src/modules/figure_solver.py`) and the notifier do not change. The bot
code needs the `maple_solver` wheel of the same build (an older wheel has no `figure` module and the
bot stops at import). After the start, compare the two `[FigureSolver] benchmark:` lines of the
session log with the ones from before the deploy: the update times must not have grown.

This replaces the package folders in the VM's environment directly. It takes our own
pure-Python wheels only; a new or changed third-party dependency still needs step 1, with
the bot code that imports it deployed afterwards.

## 2. Bot code
```powershell
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce None -AllOrNothing -WriteStamp `
    -BotFile src/modules/capture.py, src/modules/burst_recorder.py `
    -BaseRef <commits the VM's copies may be at>
```
- `-BaseRef` protects a file that was changed on the VM: it is copied only if the VM's copy
  equals the file at one of the given commits.
- `-AllOrNothing` copies none of the files if any is refused.
- `-WriteStamp` writes `C:\funkytown\build_stamp.json`. The bot reports it:
  `GET http://<vm>:8377/version` gives the version, the commit and what was deployed.
- The log prints the deploy's stamp (`yyyyMMddHHmmss`): every replaced file has a backup
  `<file>.bak-<stamp>` beside it.

## 3. Undo
```powershell
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce None -Restore <stamp> -WriteStamp
```
puts back every file that deploy replaced and rewrites the build stamp, marked as a
restore. Files the deploy added are left in place, and installed packages are not removed:
the old code does not import them.

## Order for a change that touches both
1. Wheelhouse and install on the VM; read the result.
2. Bot code on one VM; compare the bot's per-minute `[Capture] stats` line before and after.
3. Soak (`docs/roadmap.md`), then the next VM.

## Limits
- Each deploy restarts the VM and needs the operator at the host for the elevation prompt.
- The run-once install runs at logon, at about the time the bot starts. It must not be
  combined with bot code that already imports a package the install is still writing: that
  is why the environment goes first, on its own.
- This is the first step towards the bundle of ADR-0011 (a self-contained folder with a
  pointer switch). That needs our own launcher in place of the scheduled task, which
  arrives with the agent (roadmap R6).
