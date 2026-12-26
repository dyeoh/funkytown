# maple-solver

What the bot works out from pictures, as a library (ADR-0008): a picture in, an answer out. Today that is the rune (a crop of the rune's arrows in, the directions out), the Lie Detector's text captcha (a run of strip frames in, the text to type out), the text Lie Detector around it (frames in: the panel, its strip, the pass notice, and what to do next), the windows of its minigames and the jail behind it (frames in: which is on screen and where), the Lie Detector's entry notice (frames in: where the moving notice is, whether it is confirmed, whether a sighting is still the notice, and whether its text is the notice's own), the Violetta minigame (window crops in, the slot she ends in out, turn by turn) and the figure-tracking minigame (play-area frames in, the point the cursor belongs on out).

| Module | Use it for |
|---|---|
| `manifest` | `read_manifest(path)`: the model manifest (`assets/models.toml`), one `ModelEntry` per model with its file, size, sha256, research commit and evaluations. `check_file(entry)` before a runtime gets the file. `ModelError` and `NoModel` carry a `ModelFault` and the reason. |
| `loading` | `ModelSlot`: one model loaded once, in the background (`preload()`) or on first use (`get(deadline)`); a failed load is `NoModel`, never an exception, and is not retried |
| `rune.network` | `load_rune_network(manifest)`: the rune YOLO network through OpenCV's DNN module, checked against the manifest. `RuneNetwork.read(crop)` gives the directions; `inspect(crop)` every step's numbers. The decoding (`decode`, `detect`, `nms_keep`, `left_to_right`) and `rune.json` (`read_settings`). |
| `rune.api` | `RuneApiClient`: the rune service's HTTP API (`POST <base_url>/predict`). Every failure is an `ApiReading` with an `ApiFailure`. |
| `rune.solver` | `RuneSolver.solve(crops, mode=...)`: local mode or API mode, each with the other as fallback; a `RuneAnswer` with the directions and the trail of steps |
| `captcha.reader` | `load_captcha_reader(manifest)`: the three captcha networks (each a `frames` and a `head` ONNX file, `captcha_<network>_<part>` in the manifest) with their settings (`reader.json`), checked. `CaptchaReader.read(strips, names=...)` gives a `CaptchaReading`; `crop_strip` cuts the strip from a frame. A network with other letters than the settings is `NetworkClassesError`. |
| `captcha.answer` | `vote`: the networks' answer by joint CTC likelihood; `name_answer`: the answer with the NPC and monster names weighed in (a preference among readings, never a filter), within a time limit on an injected clock |
| `captcha.ctc` | CTC decoding of one network's columns: `best_path`, `ctc_log_likelihood`, `prefix_beam`; the networks' fusion over frames (`fuse`) |
| `captcha.names` | `NameList` (`kind`: a piece of a name or a join of two; `spelling`: symbols put back) and `read_name_list(path)` |
| `lie_detector.panel` | `PanelFinder.find(frame)`: the text Lie Detector's panel by its layout (score and top-left); `strip_score`, `layout_score`, `strip_box`, `input_point`; `PanelDetector`: a panel confirmed over checks, said once per sighting |
| `lie_detector.minigames` | `TitleFinder(titles).find(frame)`: the figure or the Violetta window by its "LIE DETECTOR" title; `window_box` where the window lies; `MinigameDetector`: a window confirmed, said once per appearance |
| `lie_detector.room_of_truth` | `RoomOfTruthDetector(label)`: the jail a failed Lie Detector leads to, said once a stay |
| `lie_detector.pass_notice` | `PassNotice(text, ok_sprites)`: the "successfully passed" notice by its text line; `find(frame, region)` gives its OK button's centre (taken from the line when the cursor hides the button), `shows_at` the check before a click. The pictures are the caller's, from the asset registry. |
| `lie_detector.strips` | `StripReading`: the frames of one reading, fed one at a time; which go in, the dips, when the panel counts as gone, and whether there are enough |
| `lie_detector.attempts` | `run_attempts(at, steps, clock=...)`: the attempts at one Lie Detector, handing each step (read, find the panel, type, park the cursor, wait for the outcome, note) to the caller's `AttemptSteps`; `OutcomeWatch` and `HumanWatch`: the frames after an answer and while a person answers; `farthest_corner`, `slice_deadline` |
| `lie_detector.keys` | `answer_to_type(reading, use_names=...)`: the names' answer or the vote; `key_of(ch)`: the key and Shift for a character |
| `entry_notice.strokes` | `stroke_map` (what the notice is matched on: strokes one or two pixels wide in any colour channel, capped) and `edge_map` (what its text lines are measured on) |
| `entry_notice.matching` | `NoticeMatcher(template)`: the text template matched on a frame's stroke picture (`score_frame`), a frame turned back for a tilted notice (`best_match`, `turned_back`), the share of every text line at a sighting (`lines_present`); `Sighting`; the bars (`is_notice`, `still_notice`, `has_every_line`), `best_of` over tilts, `tilts_near`, `find_notice`, `notice_crop`. `NoticeLook` is what the detector and the tracker need of a matcher. The template is the caller's, from the asset registry |
| `entry_notice.track` | a run of sightings over time (`extended`) and whether it wanders as the notice does (`drifts_like_the_notice`) |
| `entry_notice.detector` | `NoticeDetector(look, clock)`: says when the notice is on screen, upright, dim (a match under the bar that behaves like the notice for a second) or turned (a round of tilts, a pinned tilt, then followed) |
| `entry_notice.tracker` | `NoticeTracker(look, tilt, seen)`: one notice followed for the clicker, at its tilt and any other, held under the bar near its place, and tracked after a click |
| `entry_notice.text` | `text_score(weights, frame, sighting)`: the learned second look at a sighting's text (`cutout`, `features`), `is_other_text`; `load_text_weights(entry)` reads the weight vector (`entry_notice_text` in the manifest), checked |
| `violetta.stage` | the four slots, what a `Figure` and a `Frame` are; `off_slot`, `motion_only`, `in_time_order` |
| `violetta.window` | `buttons_active(window)`: the window takes the answer now; `window_present(window, frame_sprite)`. A window is the 441x318 crop; finding it is the caller's |
| `violetta.reveal` | `RevealReader(special, plain)`: the slot the made-up Violetta starts in, by the arrow over her and by her face. The sprites are the caller's |
| `violetta.figures` | `load_figure_net(entry)`: the figure network (`violetta_figures` in the manifest), checked; `FigureFinder(net).figures(window, t)`: the figures in a crop, from it and the two before |
| `violetta.tracklets`, `violetta.paths` | detections chained while there is no doubt whose they are; the cheapest chains from slot to slot and what they cost |
| `violetta.fit` | `fit_shuffle(frames, slots, rest_y)`: one move decided at once, a `Fit` with its margin; `observed`, `tracks` for looking into one |
| `violetta.moves` | `fit_moves(...)`: a whole shuffle, cut where all four stand still in the slots when two moves explain it better |
| `violetta.two_pass` | `pin_two_pass(frames)`: the greedy passes that answer when the fit has none |
| `violetta.shuffle` | `pin_shuffle(frames)`: a shuffle's answer (`Pinned`), whatever happens |
| `violetta.tracker` | `ViolettaTracker(finder, ...)`: `update(window, t)` gives a `TurnResult` when an answer window opens; `slot` None means her slot is not known: do not click |
| `figure.lock` | `LockFinder`: the still white target in the countdown, `update(play_bgr, t)` until it gives the lock; `mask` its shape. `is_standby(frame, rect, sprite)`: the window that only announces the round. A play area is the 758x508 crop at `PLAY_RECT` of the window; finding the window is the caller's |
| `figure.choice` | `make_tracker(lock_xy, lock_mask, t0, kind)`: the tracker for a round; `SafeTracker`: the path tracker, and the filter from its last point when it fails; `kind_for(paths_tracker=...)` |
| `figure.paths` | `PathTracker`: several possible paths at once on what moves by itself. `update(play_bgr, t, earlier)` gives the cursor point; `aim_state()` what the cursor needs until the next one |
| `figure.tracker` | `FigureTracker`, the same interface: the pose filter with the motion tracker as a second opinion; `taking_over(...)` goes on from another tracker's state |
| `figure.own_motion` | `OwnMotion(template)`: how much of a pose's outline moves against the background and is new; `look(...)` once per field, then call it with poses |
| `figure.pose_filter`, `figure.cues` | the particle filter of rigid poses, and the image cues its poses are scored on |
| `figure.motion`, `figure.appearance`, `figure.step_clock` | the motion tracker (leftover optical flow, a Kalman filter), the target's look it follows for a while, and how many game frames a gap stands for |
| `figure.background` | the background's motion between two fields (`fit_background`, `QuadraticBackground`), a second layer taken out (`remove_layer2`), `FieldMotion`: one round's fields |
| `figure.template`, `figure.cursor`, `figure.field` | the silhouette at any angle and its symmetry; the smoothed cursor point and our crosshair in the picture; a frame as the trackers see it (`prepare`), units and shared types |

## Rules
- **Solvers never send input** and never capture the screen. The caller passes the pictures (for the rune, a function that gives the current crop) and acts on the answer itself. Where a solve is a sequence of steps (the text Lie Detector), the solver decides each step and hands it to the caller, which reads, types, clicks, waits and records.
- **No settings are read here.** What a solver needs (the mode, the service's address, timeouts) is passed in; a value that may change while the bot runs is passed as a function.
- **A model is a file listed in the manifest.** It is used only when its size and sha256 match. A missing file, a Git LFS pointer, another file in its place, a wrong settings file or a runtime that cannot read it is "no model" with a reason (`NoModel`), never a crash.
- **Heavy models load in the background** (`ModelSlot.preload`), never on the bot thread. A caller that needs the model sooner waits for it, up to a deadline.
- **A model's own settings stay beside it** (the rune's `rune.json`, the captcha reader's `reader.json`): their shape is the solver's own. The manifest says which settings file goes with which model. A model made of several files (the captcha reader: three networks of two files each) has one entry per file, all naming the one settings file.
- **Data that is not a model** (the captcha's name list) is read from a path the caller passes, and is not in the manifest. A learned weight vector is a model (the entry notice's text check, `entry_notice_text`): it has a research commit and evaluation numbers, and the manifest checks it like a network file.
- **Pictures a solver matches against** (the pass notice's text line and OK sprites, the minigame windows' titles, the jail's label, the entry notice's text template, Violetta's sprites, the figure's standby window) are the caller's, loaded through the asset registry (`assets/manifest.json`, ADR-0005; Violetta's and the figure's are not pinned yet, `docs/port-backlog.md`); the solver never reads a picture file.
- **Ported code keeps legacy's behaviour**, checked by the parity tests (`tests/parity/test_rune_parity.py`, `tests/parity/test_captcha_parity.py`, `tests/parity/test_lie_detector_parity.py`, `tests/parity/test_entry_notice_parity.py`, `tests/parity/test_violetta_parity.py`, `tests/parity/test_figure_parity.py`, `tests/parity/test_watchers_parity.py`). What looked wrong on the way is listed in `docs/port-backlog.md`, not fixed in the port.

## Public API
<!-- public-api:start -->
Generated by `python -m maple_devtools.checks --write`. Do not edit between the markers.

| Module | Public names |
|---|---|
| `maple_solver.captcha.answer` | `CaptchaReading`, `NameAnswer`, `name_answer`, `one_letter_edits`, `vote` |
| `maple_solver.captcha.ctc` | `best_path`, `ctc_log_likelihood`, `fuse`, `log_softmax`, `prefix_beam` |
| `maple_solver.captcha.names` | `NameKind`, `NameList`, `letters_of`, `read_name_list` |
| `maple_solver.captcha.reader` | `CaptchaNetwork`, `CaptchaReader`, `Net`, `NetworkClassesError`, `ReaderSettings`, `check_classes`, `crop_strip`, `load_captcha_reader`, `network_entry_id`, `read_reader_settings`, `reader_settings_path`, `strip_blob` |
| `maple_solver.entry_notice.detector` | `NoticeDetector` |
| `maple_solver.entry_notice.matching` | `NoticeLook`, `NoticeMatcher`, `Sighting`, `TemplateMissingError`, `best_of`, `find_notice`, `has_every_line`, `is_notice`, `line_bands`, `match_at_tilt`, `min_score`, `notice_crop`, `same_place`, `still_notice`, `tilts_near`, `turned_back` |
| `maple_solver.entry_notice.strokes` | `edge_map`, `square_kernel`, `stroke_map`, `stroke_table` |
| `maple_solver.entry_notice.text` | `TextWeightsError`, `cutout`, `features`, `is_other_text`, `load_text_weights`, `text_score`, `weights_size` |
| `maple_solver.entry_notice.track` | `better`, `distance`, `drifts_like_the_notice`, `extended` |
| `maple_solver.entry_notice.tracker` | `NoticeTracker` |
| `maple_solver.figure.appearance` | `Appearance` |
| `maple_solver.figure.background` | `FieldMotion`, `NodeGrid`, `QuadraticBackground`, `bg_field`, `fit_background`, `inner_mask`, `node_grid`, `remove_layer2`, `sourced` |
| `maple_solver.figure.choice` | `SafeTracker`, `kind_for`, `make_tracker` |
| `maple_solver.figure.cues` | `DiscSampler`, `LetterMask`, `Maps`, `PoseSampler`, `Sampler`, `cover_crosshair`, `cues`, `difference`, `neutral` |
| `maple_solver.figure.cursor` | `CursorFilter`, `OneEuro`, `cursor_disc` |
| `maple_solver.figure.field` | `AimState`, `SharedField`, `field_shift`, `flow_between`, `grown`, `is_repeat`, `no_stopwatch`, `peak_offset`, `pixel_grid`, `prepare`, `since`, `tint_of` |
| `maple_solver.figure.lock` | `LockFinder`, `blue_glow`, `find_lock`, `in_countdown_band`, `is_standby`, `most_complete`, `repair_lock`, `sized_blobs`, `white_blobs` |
| `maple_solver.figure.motion` | `MotionTracker` |
| `maple_solver.figure.own_motion` | `OwnMotion`, `outline` |
| `maple_solver.figure.paths` | `GreyFields`, `PathTracker` |
| `maple_solver.figure.pose_filter` | `PoseFilter`, `pose_scores` |
| `maple_solver.figure.step_clock` | `StepClock` |
| `maple_solver.figure.template` | `Template`, `aim_point`, `edge_map`, `symmetry_period` |
| `maple_solver.figure.tracker` | `FigureTracker` |
| `maple_solver.lie_detector.attempts` | `AttemptReading`, `AttemptSteps`, `HumanLook`, `HumanWatch`, `Note`, `Outcome`, `OutcomeSeen`, `OutcomeWatch`, `Verdict`, `farthest_corner`, `run_attempts`, `shown_panel`, `slice_deadline`, `strip_shows` |
| `maple_solver.lie_detector.keys` | `Answers`, `KeyStroke`, `answer_to_type`, `key_of` |
| `maple_solver.lie_detector.minigames` | `Minigame`, `MinigameDetector`, `TitleFinder`, `TitleMatch`, `WindowPlace`, `window_box`, `yellow_mask` |
| `maple_solver.lie_detector.panel` | `PanelDetector`, `PanelFinder`, `PanelMatch`, `best_near`, `input_point`, `layout_score`, `outline_template`, `strip_box`, `strip_score` |
| `maple_solver.lie_detector.pass_notice` | `OkButton`, `OkSprite`, `PassNotice` |
| `maple_solver.lie_detector.room_of_truth` | `RoomOfTruthDetector`, `dark_share`, `find_label`, `label_score` |
| `maple_solver.lie_detector.strips` | `ReadEnd`, `StripReading`, `StripStep`, `next_low_checks` |
| `maple_solver.loading` | `ModelSlot`, `describe` |
| `maple_solver.manifest` | `Evaluation`, `ModelEntry`, `ModelError`, `ModelFault`, `ModelManifest`, `NoModel`, `check_file`, `read_manifest`, `sha256_of` |
| `maple_solver.rune.api` | `ApiFailure`, `ApiReading`, `Post`, `RuneApiClient`, `RuneApiSettings` |
| `maple_solver.rune.network` | `Network`, `RuneDetections`, `RuneNetwork`, `RuneSettings`, `decode`, `detect`, `forward`, `is_colour_picture`, `left_to_right`, `load_rune_network`, `nms_keep`, `read_settings`, `self_test` |
| `maple_solver.rune.solver` | `Fallback`, `FallbackReason`, `ModelFailure`, `ModelReading`, `RuneAnswer`, `RuneMode`, `RuneSolver` |
| `maple_solver.violetta.figures` | `FigureFinder`, `FigureNet`, `decode`, `load_figure_net` |
| `maple_solver.violetta.fit` | `Fit`, `fit_shuffle`, `observed`, `tracks` |
| `maple_solver.violetta.moves` | `Moves`, `fit_moves`, `rests_between_moves` |
| `maple_solver.violetta.paths` | `best_paths`, `link_cost`, `links_between`, `momentum_costs`, `slot_ends`, `walk_misfit` |
| `maple_solver.violetta.reveal` | `RevealReader`, `masked_score` |
| `maple_solver.violetta.shuffle` | `Pinned`, `pin_shuffle` |
| `maple_solver.violetta.stage` | `in_time_order`, `motion_only`, `off_slot` |
| `maple_solver.violetta.tracker` | `Finder`, `TurnResult`, `ViolettaTracker` |
| `maple_solver.violetta.tracklets` | `Tracklet`, `build_tracklets`, `log_size`, `slope` |
| `maple_solver.violetta.two_pass` | `pin_two_pass`, `track_from_rest` |
| `maple_solver.violetta.window` | `buttons_active`, `window_present` |
<!-- public-api:end -->

## Dependencies
- **Depends on:** `maple-core`, `numpy`, `opencv-python-headless` (the networks run through its DNN module), `requests` (the rune service's client).
- **Imports from maple:** `maple_core` (enforced by import-linter: never `maple_input`, the agent or a capture, UI or web-framework library).

## Tests
`uv run pytest packages/solver` runs on any platform with stand-in networks and a fake rune service on 127.0.0.1; nothing leaves the machine. The tests that need the real rune model (Git LFS) are marked `model` and skip without it; leave them out with `-m "not live and not slow and not bench and not model"`. The captcha networks (15 MB) and the Violetta network (0.6 MB) are in git, not Git LFS, so their tests on recorded strips and windows always run. The Lie Detector's and the entry notice's tests run on the recorded panels, notices and entry notices in `tests/fixtures/lie_detector`, with their pictures loaded through `maple_vision.assets` (a test-only import: the package itself takes them from its caller). The figure trackers' run on the recorded countdowns, the bundled frames of a recorded round (`assets/detection/figure/bench_clip.npz`) and drawn rounds. Benchmarks: `uv run pytest packages/solver -m bench` (the full rune read needs its model). Parity with the legacy code: `uv run pytest tests/parity/test_rune_parity.py tests/parity/test_captcha_parity.py tests/parity/test_lie_detector_parity.py tests/parity/test_entry_notice_parity.py tests/parity/test_violetta_parity.py tests/parity/test_figure_parity.py tests/parity/test_watchers_parity.py`.
