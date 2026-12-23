# Live checks on a game VM

The `tests/live` checks compare the frozen legacy code with the packages on a game machine itself:
its Python, its OpenCV, its game window. A VM has the bot's folder and its environment only (no
checkout, no uv, no pytest), and nobody on the host can run a command inside a guest. So the
checks travel as a folder, someone at the VM starts them, and the results come back through the
bot's status page.

| Check | What it compares | Needs the game | Time on a VM |
|---|---|---|---|
| `assets` | every pinned picture, loaded the legacy way and through the registry; the start-up check's time | no | under a minute |
| `rune` | the rune model loaded both ways, on the saved rune pictures and through `solve_rune()` | no | one to two minutes |
| `captcha` | both captcha readers on the recorded strips | no | about four minutes |
| `lie_detector` | the text Lie Detector both ways: the panel, the pass notice and 18 simulated solves on recorded pictures, then the panel and notice searches on frames of the running game (alone and with a recorded panel and notice put on them) | yes | about six minutes |
| `entry_notice` | the entry notice both ways: every recorded notice picture and look-alike, the detector and the tracker over real-frame sequences and scripted runs, then every result on frames of the running game (alone and with a recorded notice put on them), with a detector of each side on them | yes | about six minutes |
| `violetta` | the Violetta minigame both ways: every recorded window through the buttons, the reveal and the figure network, the 18 recorded shuffles and made ones through the fit, one recorded round's figures and made rounds through the tracker, then two trackers of each side on frames of the running game (alone and with a recorded Violetta window put on them) | yes | about eight minutes |
| `figure` | the figure-tracking Lie Detector both ways: every recorded figure picture, the shapes at every angle, recorded and made countdowns through the lock, the bundled recorded round and drawn rounds through both trackers (the filter taking over among them), then the lock, the standby test and both trackers on frames of the running game (alone and with a recorded figure window put on them); and how long one update of each tracker takes on each side. The recorded part runs 6 of the 29 drawn rounds of `tests/parity/figure_cases.py`: all of them take about three minutes on the development PC and several times that on a busy VM, and the 6 reach both trackers, long steps, START over the figure, a lost figure and the filter taking over; CI and the development PC run all 29 | yes | about ten minutes |
| `matching` | the legacy matcher and `maple_vision.matching` on frames of the running game | yes | five minutes |

## 1. Build the bundle (host)
```powershell
git lfs pull                               # the rune model, if the checkout has only its pointer
.\scripts\vm\Build-LiveCheckBundle.ps1     # -> dist\live-check
```
- It holds the checkout's tracked files the checks read, the source of the packages the bot
  uses, pytest (unpacked into `live-deps`), `live_run.py` and `run-live-checks.cmd`.
- The offline tools (`maple_assettools`, `maple_devtools`) are not in it and not on a VM. No
  live check may import them; `tests/test_live_checks_run_on_a_vm.py` holds that.

## 2. Copy it into the VM (host, elevated; the VM is restarted)
```powershell
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce None -GuestFolder "$PWD\dist\live-check=live-check"
```
- The VM is shut down, the folder becomes `C:\funkytown\live-check` (an older one is replaced),
  and the VM starts again. Check first that its bot is not in a Lie Detector or a character swap.
- Do it together with a deploy when one is due: `-GuestFolder` goes on the same command.

## 3. Run it (at the VM)
- Run `C:\funkytown\live-check\run-live-checks.cmd`. It can be started right after logon: it
  waits until the bot is in the game world.
- Leave its window open until it says `Done`. Closing the window stops the checks.
- One check alone, for example after a fix to it: `run-one-live-check.cmd` asks which (it sets the runner's
  `LIVE_ONLY`). `all_done.json` then lists only the checks that ran.
- It sends no input to the game. The rune, captcha and Lie Detector checks run below normal priority, because
  at normal priority they cut a farming bot's capture from 30 to between 4 and 16 pictures a
  second (Maple2, 2026-12-20).

## 4. Read the results (host)
Each check's summary and output are served by the bot's status page as soon as the check ends:
```powershell
$vm = 'http://10.0.100.11:8377'
Invoke-RestMethod "$vm/debug/file?path=debug/live/all_done.json"          # exit codes; there when all have run
Invoke-RestMethod "$vm/debug/file?path=debug/live/captcha_summary.json"   # also assets, rune, lie_detector, entry_notice, violetta, figure, matching
Invoke-WebRequest -UseBasicParsing "$vm/debug/file?path=debug/live/captcha_run.log" | Select-Object -Expand Content
```
- Use a timeout of 40 s or more while a check runs: the status page answers slowly then.
- `differences` must be empty (0 for `matching`). The numbers go into the pull request of the
  change, next to legacy's.
- A check that failed has no summary; its `_run.log` says why.

## Afterwards
`C:\funkytown\live-check` can stay on the VM: nothing reads it, and the next bundle replaces it.
