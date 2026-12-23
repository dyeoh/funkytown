# Plan: figure tracker and its labels

Status: **deferred** (decided 2026-12-15). The tracker passes; this work waits until the rewrite is done, unless one of the triggers below fires.

## Why it waits
- Since the fixes of 2026-12-10 the figure-tracking Lie Detector has been met seven times on the fleet and passed seven times, on both looks and five shapes.
- Legacy takes bug fixes only (ADR-0009). Changing the tracker now would move the parity reference that R4 ports against.
- R4 ports the tracker as it is. The changes below are made afterwards, in `maple_solver`.

## Triggers that pull it forward
- A figure round fails on a VM.
- Step 3 below is done early and shows a lapse on the grey look longer than 0.5 s that is not explained by a wrong label.
- The game changes the minigame's look.

Steps 1 to 3 touch no bot code (they live in the research repository, `bubut`). They can be done at any time, for example while a soak runs, and they are the only way to learn how much margin the seven passes had.

## What is known (2026-12-15)
**The task.** A textured background pans and warps. Copies of one shape (decoys) are drawn into it. The target starts solid white and still, then moves and turns on its own path and fades to transparent within 1 to 2 s. After the fade only its motion against the background tells it from a decoy. The cursor must stay on it for 9 to 10 s.

**Two looks.**
| Look | Background | Distinct fields a second | Target speed (from the tracker's estimate) |
|---|---|---|---|
| sand | relief texture, embossed decoy outlines | 23 to 26 | 100 to 150 px/s |
| grey | waving checkerboard, decoys with dark and light rims | 14 | 230 to 350 px/s |

**Seven live rounds, all passed.** The bot's recorded mouse position was compared with the offline auto-label (`lie_detector.figure_seg.autolabel`):
| Round | VM | Look, shape | Mouse on the label | Longest disagreement | Furthest apart |
|---|---|---|---|---|---|
| 2026-12-10 03:12 | Maple | sand, circle | 42% | 4.40 s | 304 px |
| 2026-12-13 12:14 | Maple | sand, triangle | 60% | 1.25 s | 176 px |
| 2026-12-13 13:40 | Maple | sand, triangle | 66% | 0.67 s | 49 px |
| 2026-12-13 20:02 | Maple2 | sand, triangle | 16% | 7.45 s | 385 px |
| 2026-12-13 23:41 | Maple2 | sand, square | 64% | 0.94 s | 122 px |
| 2026-12-14 12:00 | Maple2 | grey, two-fold shape | 20% | 1.75 s | 63 px |
| 2026-12-14 17:35 | Maple2 | grey, thin chevron | 5% | 2.33 s | 132 px |

**The operator's verdict on the replays.** The cursor is on the target most of the time, with moments where it stops following it, and the rounds still pass. The label outline sometimes loses the target completely. So the table measures the labeller's faults more than the tracker's.

**The tracker's own logs.** Sand rounds: effective particle count median about 70 of 128. Grey rounds: median 54 and 13, tenth percentile 11 and 2; one round flagged 56 of its 137 fields as outliers. The filter keeps losing the target in the grey look and finding it again.

**Why the labeller fails** (Gemini's review, which matches the replays). After the fade the target has almost no edge contrast, while every decoy keeps strong edges and never accelerates. The labeller rewards edge match and smooth motion, so a path parked on a decoy scores best. The START text over the target at launch misleads the first frames.

## Open questions to settle before building
- What the faded target does to the picture: bends the texture under it (Gemini's reading of two still sheets) or washes it out (what `cues.py` assumes). Step 2 measures it.
- The target's real speed. The speeds above come from the tracker's estimate, jumps included.
- Why only 14 distinct fields a second arrive in the grey look while the recorder saves about 30 images a second: the game's own rate, or the "new field" test missing changes.
- The pass rule. A lapse of about 0.27 s on to a decoy was forgiven once (2026-12-10). Whether the game counts total time, an unbroken hold or something else is unknown.

## Steps
1. **Anchors.** A small tool to click the target at 3 to 5 moments of a round; the labeller's path is solved through those points as hard constraints. Anchor every recorded round. On a passed round, a label more than 25 px from the recorded cursor for over 0.4 s is flagged for a look. The cursor is never used to make a label, so the labels stay independent of the tracker.
2. **Stabilised background, offline.** Register every frame straight to one reference frame taken after START has gone (never chain frame-to-frame warps: they drift). Take a median over time: the decoys are part of the background and stay, the target is not and goes. Score label candidates after the fade by the difference from that median, not by edge match. Mask START, SUCCESS and the crosshair first. This also answers the first open question.
3. **Score the live rounds.** The recorded live cursor against the anchored labels: share of time on the shape, longest lapse, number of lapses over 0.25 s, time to recover. Re-running the tracker on live recordings is not a clean test, because the game drew the crosshair where the live tracker pointed.
4. **Tracker changes, cheapest first, each scored with step 3 and on the human-player clips.**
   - Scale the motion noise with the gap between fields; keep a share of particles for sharp turns; a little jitter after resampling when the effective count is low.
   - Fade the rim-gradient cue out once the target has faded; mask START.
   - Soften the likelihood so one bad field cannot empty the filter.
   - A running background model carried forward with the flow already computed, and "differs from the background" as a cue. If step 2 shows the idea works offline.
   - Track velocity per particle analytically, so the particles cover position and angle only.
   - More particles, if the budget allows after vectorising the sampling.
   - Drop the disc-averaged motion tracker only after the background cue has replaced what it does.
5. **Log for the pass rule.** Time of every field, every cursor output and the exact SUCCESS frame, kept per round. A SUCCESS that comes at different times in different rounds would point to a cumulative score.

## Not taken from the review
- Deliberate cursor freezes on live rounds to find the game's tolerance: a failed Lie Detector sends a real character to the Room of Truth.
- The suggested numbers (likelihood temperature 2.5, 20% turn particles, 256 particles) are starting guesses. They are tuned against step 3, not adopted.
- The bot's cursor as a prior for labels: it would make the yardstick depend on what it measures.

## Where things are
| What | Where |
|---|---|
| Live tracker | `maple_solver.figure` (ported in R4, as it was), through `src/detection/figure/` and `src/modules/figure_solver.py` |
| Research code, labeller, scoring | `bubut`: `lie_detector/figure_seg/` (`autolabel.py`, `evaluate.py`, `review.py`) |
| Recorded rounds | `bubut`: `datasets/raw_recordings/<vm>/<round>_figure/` (pulled with `tools/pull_minigames.py`; the VMs keep only the newest 30 rounds) |
| Auto-labels and their videos | `bubut`: `datasets/figure_labels/` |
| Review videos of the seven rounds, and the script that made them | `bubut`: `datasets/replays/figure_live_review/` (`review_round.py`) |

Violetta and the captcha got four and three new real rounds in the same pull. Neither has been scored on them yet; score first, retrain only where a network misreads.
