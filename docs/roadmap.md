# Roadmap

The order in which the rewrite replaces the legacy bot. It supersedes the P0 to P9 list of November 2026 (see ADR-0009 for why the order changed).

## Done
- Foundation: `contracts`, `core`, CI, strict lint and typing.
- Assets: the WZ asset pipeline with its live parity gate.
- Movement: the closed-loop horizontal walker (`maple_agent.movement`).

## Phases
| Phase | Content | Branch | Goes live on the fleet |
|---|---|---|---|
| R0 | Architecture refresh: documents, ADRs, enforcement tooling | `docs/architecture-refresh` | no change on the VMs |
| R1 | `vision`: capture frame path (backend, worker, frame buffer, unwritten-image rule, stats, recorder folders), adopted by the legacy `Capture`. Offline delivery of dependencies and a build stamp. | `port/capture` | yes, behind an adapter |
| R2 | `vision`: minimap finder, calibration with the per-map cache, player tracker, run on the capture worker and adopted by the legacy `Capture` (`port/minimap`). `input`: key table, driver backend, KeyGuard, key state, device self-test, adopted by the legacy `vkeys` (`port/input`); timed presses and cursor paths stay for R6. | `port/minimap`, `port/input` | yes, behind an adapter |
| R3 | `vision`: matching and the WZ asset registry. First part (`port/matching`): the legacy matcher (grayscale cache, scaled templates, multi-hit search with sprite masks, regions, hashes) in `maple_vision.matching`, adopted by the legacy `utils`. Second part, first slice (`port/asset-registry`): the asset registry in `maple_vision.assets`, adopted by the legacy `load_game_asset`, with a start-up check of the sprites legacy uses. Second part, second slice (`port/asset-templates`): the legacy `load_template` serves the 31 screenshot templates the manifest pins from the registry, decoded with legacy's flag, and the start-up check covers them; the Lie Detector's OK button sprites pinned in place of a stale entry. Third slice (`port/asset-tools`): `maple-assets extract --add-only`, which adds manifest entries and changes nothing else, and a second manifest entry (`<id>.legacy_crop`) for a crop legacy still loads whose catalog entry pins a game sprite; all 89 screenshot templates legacy loads with `load_template` are pinned and checked at start-up. Still to come in R3: the pinned templates three callers read with `cv2.imread`, and the switch to WZ templates with ADR-0005's parity gate, which needs a labelled replay corpus. Declared assets come with the controllers (R6). | `port/matching`, `port/asset-registry`, `port/asset-templates`, `port/asset-tools` | yes, behind an adapter |
| R4 | `solver` library: rune, captcha, entry notice, figure tracker, Violetta. **Rune ported** (`port/solver-rune`): the package with the model manifest (`assets/models.toml`), the rune network and the service client, adopted by the legacy `rune_solver`; parity green, the live check and the soak are still to run. **Captcha reader ported** (`port/solver-captcha`): the three networks, their vote and the answer with the NPC and monster names (`maple_solver.captcha`), adopted by the legacy `captcha_solver`; parity green, the live check and the soak are still to run; **Text Lie Detector ported** (`port/solver-liedetector`): the panel and its strip, the pass notice, the readings' frames, the attempts and the answer to type (`maple_solver.lie_detector`), adopted by the legacy `src/detection/lie_detector.py` and `src/game/lie_detector.py`, which keep the input, the waits, the capture's frames and the session record; parity green on the recorded pictures and 18 simulated solves, the live check and the soak are still to run; **Entry notice ported** (`port/solver-notice`): the stroke picture, the match at every tilt, the text lines and the bars, the detector (upright, dim, turned), the clicker's tracker and the learned text check (`maple_solver.entry_notice`, its weights in the model manifest, its template pinned in the asset manifest), adopted by the legacy `src/detection/starburst.py` and `src/detection/starburst_text.py`; the clicker's own decisions (when a click counted, when the notice has gone) stay in `src/modules/starburst_clicker.py` for now (`docs/port-backlog.md`); parity green on every recorded entry notice picture, real-frame sequences and 2,000 scripted runs, the live check and the soak are still to run; **Violetta ported** (`port/solver-violetta`): the figure network (now in the model manifest), the reveal, the window and its buttons, the global fit of a shuffle of one move or two, the two greedy passes behind it and the turns (`maple_solver.violetta`), adopted by the legacy `src/detection/violetta_fit.py` and `src/detection/violetta_tracker.py`; the clicks and their retries stay in `src/modules/violetta_solver.py`, and its sprites are not pinned yet (`docs/port-backlog.md`); parity green on every Violetta picture and shuffle in the repository and on the 17 recorded rounds, the live check and the soak are still to run. **Figure tracker ported** (`port/solver-figure`), the last part: the lock-on in the countdown and the standby window, the path tracker and the older filter tracker with everything under them, the choice between the two and the filter taking over (`maple_solver.figure`), adopted by the legacy modules of `src/detection/figure`; the mouse, the waits, the round's log and the banner stay in `src/modules/figure_solver.py`, and its sprites are not pinned yet (`docs/port-backlog.md`); parity green on every figure picture in the repository, the bundled frames of one recorded round, drawn rounds and, on the development PC, the 24 recorded rounds, the live check and the soak are still to run | `port/solver-*` | yes |
| R5 | Control surface: commands, snapshots, events; local API. **Part 1, the surface inside the agent** (`port/control-core`): the command side of `maple_contracts.api.v1` made to say what ADR-0007 says (one envelope, its life, its outcome as a lookup and an event), what the legacy status server serves carried into the contract, and `maple_agent.control` with its budgets; no network code. **Part 2, the local API** (`port/control-api`): `maple_agent.api`, the standard library's HTTP server on `ControlClient` with exactly the contract's routes, the token, `api.bind_host` and `api.port`, events as a server-sent stream, the memory readout, the debug files, the logs and the version. **Part 3, the life of the token** (`port/control-token`): the agent makes the first one, a running agent takes a new one without a restart, and a command line stands in for the UI. R5 is complete but for going live: the agent core (R6) starts the API and gives it the frames, the metrics and the real folders. v1 is not frozen yet: it freezes when an agent first serves it, in R6 (the owner's decision, 2026-12-24; ADR-0011), and may be corrected until then. | `port/control-core`, `port/control-api`, `port/control-token` | with R6 |
| R6 | Agent core (context, lanes, routine engine, command books), watchdogs, game and login controllers. `ui`: the PySide6 window as a client of the local API. | `port/agent-*`, `port/ui` | cutover per VM after a soak |
| R7 | Remove the legacy shell. Version `2.0.0`. | `port/cutover` | yes |
| R8 | Orchestrator on the local network, with its web UI | `port/orchestrator` | host only |

## Exit gate of every phase
1. The merge gates in `CONTRIBUTING.md` are green.
2. Parity tests against `legacy-baseline` pass and the phase's rows in `docs/port-backlog.md` are deleted.
3. The live check has run on one VM and its numbers are in the pull request, next to legacy's. R5 has no live part of its own: it is held by contract and integration tests, and goes live with R6.
4. For R1 to R4: the legacy bot uses the package through its adapter, has soaked on one VM, and the legacy copy is deleted.

## Soaks
| What | Soak |
|---|---|
| A leaf package adopted by legacy (R1 to R4) | 24 h farming on one VM, then the second VM |
| Agent cutover (R6) | 4 h farm parity, then 48 h unattended on one VM, then 72 h per VM |

## After the rewrite
Work that is planned but waits for R7, with what would pull it forward.
| Work | Why it waits | Pulled forward by | Plan |
|---|---|---|---|
| Figure tracker: trustworthy labels, then fewer lapses | It passes (seven of seven live rounds to 2026-12-15); legacy takes bug fixes only | A failed figure round, or a measured lapse over 0.5 s on the grey look | `docs/plans/figure-tracker.md` |

## Future features
Built when a need shows up, not before. Each one gets its own ADR.
| Feature | What would trigger it | Notes |
|---|---|---|
| Remote orchestration (agents outside the orchestrator's network, or a mix) | A machine that cannot run standalone and is not on the local network | The agent opens an outgoing connection over a private VPN; typed commands only (ADR-0007) |
| Central captcha solving | Model memory per instance competing with the host's RAM, or a model too heavy for a CPU | The captcha solver gains an HTTP back end like the rune solver's (ADR-0008) |
| A GPUI window (Rust) in place of the Qt one | Wanting a lighter or faster UI than Qt gives, once the Qt UI and the local API have settled | Possible without touching the agent: the UI is a separate process that needs only the agent's API, and a Rust client can be generated from the OpenAPI snapshot (ADR-0002) |
| Minimap sizes from WZ data | R2, if the manifest gains per-map minimap sizes and routines name their map id | Would replace the on-disk minimap cache |
