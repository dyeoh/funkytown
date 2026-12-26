# The watch-only check of the agent on a game VM

The new agent runs for an hour beside the farming legacy bot, sees what it sees, and sends no input.
Then the two are compared. Passing on Maple3 is milestone M1 of `docs/plans/agent.md`.

**The legacy bot goes on farming all the time.** The check only reads its status page, and ends the
agent as soon as the legacy bot would suffer.

| Step | Where | Who | Time |
|---|---|---|---|
| 1. Build the bundle | host | anyone | 2 minutes |
| 2. Copy it into the VM | host, elevated | the owner, at the PC | a few minutes; the VM restarts once |
| 3. The short try, then the check | at the VM | the owner | 8 minutes, then 65 |
| 4. Read the result | host | anyone | |

## 1. Build the bundle (host)
```powershell
git status                              # nothing uncommitted: the build stamp names the commit
.\scripts\vm\Build-AgentBundle.ps1      # -> dist\agent-bundle, about 180 MB
```
It needs the internet the first time only. The last lines must say `the bundle is as it was built`
and `bundle ready`. Not between 03:00 and 04:00: the VMs swap characters then, and it is hard on the disk.

## 2. Copy it into the VM (host, elevated; the VM is restarted)
```powershell
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple3 -RunOnce None -GuestFolder "$PWD\dist\agent-bundle=agent-bundle"
```
- **What it does:** it shuts the VM down, copies the folder to `C:\funkytown\agent-bundle` (an older one is
  replaced), and starts the VM again. The legacy bot starts by itself, as after every restart. Nothing of it is changed.
- **When:** not while the bot is in a Lie Detector or a character swap. Look at `http://10.0.100.12:8377/status` first.
- **The elevation prompt** cancels itself after about two minutes: be at the PC.
- **No `-WriteStamp`:** that stamp is the legacy bot's, and would name this commit for files that were not deployed.
- **Together with a deploy,** the VM restarts only once: add `-GuestFolder "...=agent-bundle"` to the deploy's own command
  (`docs/runbooks/vm-deploy.md`). There `-WriteStamp` belongs, as always, and lists this folder too.

## 3. Run it (at the VM)
**Before:** the character is in the game world and the legacy bot farms. Give the VM ten minutes after its restart, and
keep clear of a character swap: a swap or a restart of the game lowers the capture rate, and the check then ends.

1. Open `C:\funkytown\agent-bundle` and double-click **`run-watch-check-smoke.cmd`**: 5 minutes with the agent, 8 in all.
2. When its result is good (step 4), double-click **`run-watch-check.cmd`**: 60 minutes with the agent, 65 in all.

**Leave the window open until it says `Done`.** It may be minimised. It shows:
```
[14:02:11] checking the bundle...
[14:02:31] the bundle is whole: 1.37.0 @ 4d086a34
[14:02:31] the legacy bot is Enabled
[14:03:20] it captured 29.4 images a second in its last minute
[14:04:20] it captured 29.1 images a second in its last minute
[14:04:22] starting the agent, watch-only, on 127.0.0.1:7777...
[14:04:30] the agent watches and cannot send input; 60 minutes to go
[15:04:33] the agent has ended (exit code 0)
[15:04:34] COMPLETE
[15:04:34] verdict: ...
Done. You can close this window.
```
It waits up to 15 minutes for the bot to farm, and starts nothing when it does not.

- **To end it early:** Ctrl+C. The agent is stopped and the result written, as `ABORTED`. Windows then asks whether to
  end the batch job: either answer will do.
- **If the window is closed half way,** Windows ends the check and the agent with it, at once. Nothing is left running, the
  legacy bot is not touched, and `watch_summary.json` stays at `RUNNING` with the time it was last written.

## 4. Read the result (host)
The legacy bot's status page serves three files:
```powershell
$vm = 'http://10.0.100.12:8377'
Invoke-RestMethod "$vm/debug/file?path=debug/agent/watch_summary.json" | ConvertTo-Json -Depth 8
(Invoke-WebRequest -UseBasicParsing "$vm/debug/file?path=debug/agent/watch_run.log").Content     # what the check did
(Invoke-WebRequest -UseBasicParsing "$vm/debug/file?path=debug/agent/watch_agent.log").Content   # the agent's own log
```
The summary is there from the start and is written anew every minute.

| Field | Meaning |
|---|---|
| `outcome`, `reason` | `RUNNING`, `COMPLETE` or `ABORTED`, and why. A `RUNNING` whose `written_at` is old: the window was closed |
| `build` | Which bundle ran |
| `verdict.result` | `pass`; `fail`: see `failed`; `not_exercised`: nothing failed, and what is in `not_exercised` did not happen in this hour, so it is not shown |
| `verdict.criteria` | Each criterion of M1: what it wants, its result, what was found. The numbers are explained in `docs/plans/agent.md` |
| `sightings.<kind>` | How often each has seen it; `pairs` that belong together; `only_legacy` with the legacy line: **the agent missed it**; `only_agent`: legacy does not look while it is idle, solves or alerts, so this is no fault by itself |
| `legacy.capture_rate_before`, `_during` | Images a second over finished minutes: median, 5th percentile, lowest |
| `agent` | Its capture, the age of its frames, its loop, its watchers, the time between two looks for a death, memory, processor time, refused input |
| `machine.memory_lowest_free_mb` | The least memory that was free, with the biggest programs at that moment |

**A short try is good** when it is `COMPLETE` and nothing is in `failed`. `length` is always `not_exercised` there.

## ABORTED: what to do
The agent has ended and the legacy bot farms on. Nothing has to be repaired.

| `reason` | What it means | Do |
|---|---|---|
| `the bundle is not whole: ...` | A file is missing or changed: the copy failed, or something on the VM touched it | Copy it again (step 2) |
| `the legacy bot's status page ... does not answer`, `did not farm for a whole minute ...` | Nothing was started | See that it farms, start the check again |
| `only ... MB of memory is free` | Less than 1500 MB before the start. Nothing was started | Do not force it; tell whoever works on the agent |
| `the legacy bot's capture fell to ...` | Under 80% of the baseline for two minutes in a row, or under 60% for one. A swap, a change of map or a restart does this too, in about one hour in nine | Look in `/logs` for one of those at that time. If there is one, run it again. **If there is none, or it happens twice, do not run it again:** the agent slows the bot, and that is the check's answer |
| `the machine has only ... MB of memory free` | Under 1000 MB for 15 s, or under 500 MB | Do not run it again; report `machine` of the summary |
| `the agent's API ...`, `the agent ended by itself ...`, `the agent's watchers cannot look ...` | The agent's fault | `watch_agent.log` and `watch_run.log` say why |
| `something listens on port 7777 already` | Another program, or an agent that somebody started by hand | End it |
| `it was ended by hand` | Ctrl+C | |

## Remove it
Nothing of the legacy bot was changed, so removing is deleting, at the VM:
1. `C:\funkytown\agent-bundle`, the bundle;
2. `%LOCALAPPDATA%\maple-agent` of the Windows user who ran it: the agent's log and its API token;
3. `C:\funkytown\logs\debug\agent`, the results, when nobody needs them any more.

All three may also stay: nothing starts from them by itself, and the next copy replaces the first.

## What the check does not show
- **What did not happen in that hour.** Three or four runes are usual; a Lie Detector or a death is not.
- **That the agent sees more than legacy does.** The legacy log is the measure: what both missed is in no file.
- **A quick dip of the legacy capture.** It reports whole minutes, so the guard comes one to three minutes late.
- **Anything about input,** movement or solving: this agent has none, and the driver is not in the bundle.
- **An unattended night,** a restart of the game, a swap, or two bots' worth of agents on one host.
