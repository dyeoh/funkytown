# Plan: the agent (R6), in parts, with a thin slice in the game first

Status: **in progress** (approved by the owner, 2026-12-25). Parts 1 to 3 (the skeleton, the watchers, the bundle with the watch-only check) are in the repository. The check's hour on Maple3, which is M1, is still to be run.

## Context
R1 to R5 are done: capture, input, matching, the asset registry, every solver and the control surface with its local API are in `packages/`, and all but the last run on the three game VMs through thin adapters. What still farms is the legacy shell: the bot loop, routines, command books, watchdogs, game and login controllers and the tkinter GUI, about 25,000 lines under `src/` plus 3,400 lines of command books.

R6 replaces that shell with the agent (`packages/agent`) and a new UI (`packages/ui`). Unlike R1 to R5 it rewrites code that earns today, so the plan meets the real game early and never risks the farming VMs before the agent has proven itself.

**Decided by the owner, 2026-12-25:**
- **A thin slice first:** the smallest agent that can farm one preset for one class, tried supervised on a VM early. Breadth follows.
- **Maple3 is the trial VM.** Maple and Maple2 stay on the legacy bot until the agent has passed its soaks.
- **Watch-only first:** before it sends any input, the agent runs beside the legacy bot on Maple3, and what it sees is compared with what legacy does.

**Unchanged rules:** the shell is replaced, not adapted, and legacy takes bug fixes only (ADR-0009). One bot thread sends input, and critical events preempt (ADR-0003). No globals, and the UI is its own process (ADR-0002). The soaks of `docs/roadmap.md` hold for the cutover.

## Milestones
| | Milestone | What is true when it is reached | Touches a VM |
|---|---|---|---|
| M1 | **Watch-only on Maple3** | The agent starts from a bundle, captures, tracks the player, detects runes and Lie Detectors, publishes snapshots and events, and serves its API on port 7777, beside the farming legacy bot, sending no input | Maple3, no input |
| M2 | **Supervised farm slice** | With the legacy bot stopped on Maple3, the agent farms one preset of one class for 4 h with the owner present: movement, skills, runes, the Lie Detector family, death. Anything else stops it and sounds the siren | Maple3 |
| M3 | **Whole bot** | Rotation (max meso, pets, Cash Shop, swap), login and recovery, dailies, every class's command book | Maple3 |
| M4 | **UI** | The PySide6 window replaces the tkinter GUI for everything done at a machine, including the "API access" page | Maple3 |
| M5 | **Unattended soak, then the fleet** | 48 h unattended on Maple3; then Maple2 and Maple, 72 h each. Legacy stays installed for an immediate switch back | all, one at a time |

R7 (removing the legacy shell, version 2.0.0) starts only after M5.

## Parts, in order
Each part is one pull request, or two when the review says so. It is new code in `packages/agent` unless said otherwise, with tests against simulators and recorded frames and, where legacy has a counterpart, parity with the frozen legacy code. A part starts on the owner's word, after the one before it is merged.

**Towards M1**
1. **Agent skeleton:** `bootstrap` and the frozen `AppContext`; typed `AgentSettings`, and a reader for today's `.settings/config.json` that never changes it; the bot thread with the three priority lanes and the state machine; a watch-only switch that makes sending input impossible; the `maple-agent` program. It wires what exists: capture and minimap, the control surface, the local API with its real sources and its token.
2. **Watchers** (done): what legacy's notifier sees, as watchers that return intents and never act: rune, the Lie Detector's entry notice, text panel and minigame windows and the Room of Truth (through `maple_solver`), death, max meso, a lost game. Compared on recorded frames with legacy's decisions. They run on a thread of their own (ADR-0003); the bot thread answers with an event and a log line.
3. **Bundle and launcher** (ADR-0011; done up to the run on the VM, which is the owner's): `scripts/vm/Build-AgentBundle.ps1` makes a self-contained folder with its own Python and build stamp; `maple_agent.watch_check`, started from it, runs the agent beside the farming legacy bot, ends it as soon as that bot would suffer, and compares what the two have seen. **M1 is this check passing on Maple3:** `docs/runbooks/agent-watch-only.md`.

**Towards M2**
4. **Timed input:** timed presses, key holds and the cursor (smooth paths, click verification) on `maple_input`, every wait preemptible; the timing profiles and action types. Parity of the produced input with `src/common/vkeys.py`, `smooth_cursor.py`, `click_verify.py` and `command_timing.py`.
5. **Movement and the routine engine:** the base commands and moves (`src/routine/components.py`, `src/common/movement.py`, on the walker in `maple_agent.movement`), layouts and pathfinding, the routine loader, hot reload through a command. Parity of the input stream on scripted and recorded position traces.
6. **Command books:** the loader and the first class (the one Maple3 farms) with its key bindings; then a harness that replays a routine against the simulator for any class.
7. **Acting on intents:** rune solving, the Lie Detector family (text, entry notice clicker, figure, Violetta, and the solver-side rules the R4 backlog left in legacy), death and revive, buffs and consumables, the siren and SMS. From this part on the agent ends itself when its watcher thread dies, as it does for the bot thread (the owner's decision, 2026-12-26; until then it only alerts). **M2 is 4 h of supervised farming on Maple3,** with the capture rate, input timing and rounds compared with the legacy bot's on the same preset.

**Towards M3**

8. **Game controllers:** menu, Cash Shop and pet storage, storage, character swap, PIN, dailies and scheduler, union, travel, channel change, Ardent. One or two controllers a part, each replayed on recorded screens.
9. **Rotation and recovery:** the max meso rotation, the midnight swap, disconnect and server monitoring, restart of the client.
10. **Login:** launcher, login screen, OTP, channel and character select, popups. The two bugs seen on Maple3 on 2026-12-24 are fixed in the new code, not ported.
11. **The other command books,** in the order the fleet uses them.

**M4 and M5**

12. **UI** (`packages/ui`, PySide6): status and minimap, presets, settings (devices, login details through the secret store, automation), logs, hotkeys, "API access". A client of the local API only.
13. **Cutover:** the soaks above, the deploy and switch-back runbook, then Maple2 and Maple.

The rows of `docs/port-backlog.md` marked R6 are carried by the part that ports their code, and deleted there.

## Verification
- **Every part:** the merge gates of `CONTRIBUTING.md`, budgets for whatever runs on the bot thread, and an outside review recorded on the pull request.
- **M1:** on Maple3, an hour beside the farming legacy bot, judged by the criteria below.
- **M2:** 4 h supervised. Mesos and kills an hour, rune and Lie Detector outcomes, input timing and loop time against the legacy bot on the same preset; a stop for anything unhandled.
- **M5:** the soak lengths of `docs/roadmap.md`, with the legacy bot one switch away.

### M1's criteria
The words are the plan's; **the numbers are proposed (2026-12-27) and await the owner.** `watch_summary.json` names each with `pass`, `fail` or `not_exercised`: "0 of 0" is no pass.

| Criterion | Passes when |
|---|---|
| `length` | 60 minutes to the end, the legacy bot farming in 80% of them. A shorter run that ends well is `not_exercised`; one that was cut short fails |
| `runes` | every `[Rune] Target position` of the legacy log was written while the agent saw a rune, up to 65 s after it last did (its watcher takes 60 s to believe that a rune is gone) or 5 s before |
| `lie_detectors` | every entry notice, text captcha, figure and Violetta window of the legacy log was seen by the agent within 5 s |
| `other_sightings` | the same for a death (5 s), the jail (10 s), max meso (15 s), the client's error box (up to 75 s earlier) and the login screen (up to 120 s earlier) |
| `events` | every sighting in the agent's log also came as an event, from when the events were listened to |
| `agent_capture` | the agent's median rate is at least 90% of legacy's in the same time, and in an ordinary minute 95% of its frames are under 100 ms old. `not_exercised` under 6 finished minutes, as the next but one |
| `no_input` | every status names the backend that cannot send, and nothing even tried (0 refused) |
| `legacy_capture` | legacy's median rate is at least 95% of the median of the 15 minutes before, and its 5th percentile at least 80% of it |
| `watchers` | all eight looked all the time, with their model |

- **Where legacy's numbers come from:** 14 long session logs of December 2026, without an agent. An hour's median lay between 0.96 and 1.04 of the 15 minutes before it in nine cases of ten, and its 5th percentile over 0.85 in 19 of 20. So an hour fails `legacy_capture` by chance in 4 or 5 cases of a hundred, and the guard ends one by chance in 11 of a hundred (a swap, a restart, a change of map): then it is run again.
- **An hour of farming** shows three or four runes, and often no Lie Detector and no death. Whether M1 is reached without one is the owner's to say.
- **Reported without a criterion:** what only the agent saw (legacy does not look while it is idle, solves or alerts), and how far the two positions of the player lie apart, which are read one after the other.

## Not in R6
Removing legacy code (R7), the orchestrator (R8), a secure transport for the API, and any change to how the legacy bot behaves beyond bug fixes.
