# maple-vision

What the bot sees: the capture frame path (R1), the minimap with the player's position (R2), template matching and the asset registry (R3), and the dialogs, messages and runes the agent's watchers look for (R6).

| Module | Use it for |
|---|---|
| `frames` | `Frame` (a read-only BGR image with its sequence number and capture time) and `FrameBuffer`: `latest()`, `wait_newer(seq, deadline, abort)`, burst taps |
| `capture.service` | `CaptureService`: runs a backend, converts and publishes frames, keeps statistics, restarts an unhealthy session |
| `capture.wgc` | `WgcWindowBackend`: Windows Graphics Capture of the game window, cropped to the client area |
| `capture.replay` | Frame folders (PNG frames plus `frames.jsonl`) and `ReplayBackend`, which plays one back with its original timing |
| `capture.unwritten` | The rule that drops images the GPU had not finished writing |
| `capture.window` | Finding the game window and measuring its client area |
| `capture.stats` | Images per second, image age and drops per reporting window |
| `encoding` | `encode_jpeg(image, quality)` and `encode_png(image)`: a picture as a file's bytes, for the local API |
| `minimap.tracker` | `MinimapTracker`: on the capture worker, for every frame, the calibration in force and the player's position, as a `TrackerOutput` in an `OutputSlot` (`latest()`, `wait_newer(seq, deadline, abort)`) |
| `minimap.calibration` | `MinimapCalibrator`: which box is the minimap and when to decide again (before the game, cached, doubtful, confirm before saving); `request()` asks for a new calibration from any thread |
| `minimap.finder` | `find_border`: the minimap's border as a closed ring, or by its straight sides when the cursor cuts it; `plausible`, `picture_box`; every threshold in `FinderSettings` |
| `minimap.cache` | `MapBoxStore`: the measured box of each map on disk, in the legacy bot's file format |
| `minimap.player` | `PlayerMatcher`: the player's marker on the minimap picture, by the game's own sprite, also when the minimap's edge cuts it by up to half (its centre then lies up to the edge itself); `PlayerPosition` |
| `minimap.rune` | `RuneFinder(symbol).find(picture, scale)`: a rune's symbol on the minimap picture, by its own colour |
| `minimap.box` | `Box`, a rectangle in client-area pixels |
| `notices.dialogs` | `DialogFinder(dialog, template).find(gray, scale)`: a dialog or screen by one picture of it: `REVIVE`, `GAME_MENU`, `DISCONNECTED`, `LOGIN` |
| `notices.meso_cap` | `BannerFinder`: the red max meso message in its place; `MesoCapDetector`: sure after strong hits that recur within a window |
| `capture.client_dialog` | `find_client_dialog(WindowsDesktop())`: the native error box the client shows before it exits, which no frame shows. It only looks |
| `matching.search` | `find_all`: every place a template scores at least a threshold in a grayscale image, best first, near hits dropped, the best refined between pixels; a BGRA sprite is scored on its own pixels only (`score_map`); `Hit`; `refine_peak` |
| `matching.gray` | `GrayCache`: the grayscale of the last image, kept with the image itself so a new image never gets an old one's |
| `matching.scale` | `TemplateScaler`, `resize_template`, `scale_offset`: templates and offsets cut at the reference client (1366x768) resized to the client in use |
| `matching.region` | `named_region` (halves, quarters, the minimap area) and `crop`: the part of a frame to match in |
| `matching.fingerprint` | `dhash`, `distance`, `resembles`: a cheap look at whether a picture is roughly there before a match |
| `assets.registry` | `AssetRegistry`: images by asset id from the files `assets/manifest.json` pins (ADR-0005), each checked (sha256, then width, height and alpha) as it is loaded, then decoded as stored or, on request, in gray or colour by OpenCV's reader (`Decode`); `entry_for_file` finds the entry that pins a file by its exact name; `require(ids)` checks a set at once and raises one `AssetError` naming every `AssetProblem` (`AssetFault`: unknown, outside the assets folder, missing, changed, size, unreadable) |

## Rules
- **Frames are shared and read-only.** Copy before drawing on one.
- **Nobody polls.** Wait on the buffer with a `Deadline`; register a tap for a burst that must not miss a frame.
- **Coordinates are client-area pixels** (ADR-0004).
- **Trackers run on the capture worker, after the frame is published**, and must be quick: the marker match is budgeted, a border search happens only when the minimap is calibrated. A tracker that raises is reported once and skipped.
- **A position that was not found is `None`.** `TrackerOutput.position` is this frame's own match; `last_known` is the newest one found on any frame.
- **Positions are in the unit routines store**: both axes divided by the minimap picture's width.
- **An asset is served only as pinned.** `AssetRegistry.load` hands back the image as stored (a sprite keeps its alpha), a new array each time, or raises; a component checks what it needs at start-up with `require`. Loading is start-up work, not per frame.
- **Gray comes from the file reader, not from a conversion.** `load(id, decode=Decode.GRAY)` checks the file as stored, then decodes it again with `IMREAD_GRAYSCALE`. That is what `cv2.imread(path, 0)` gives; converting the stored image with `cvtColor` gives other pixels (up to 71 levels apart on the legacy screenshot templates).
- **Match in a region, not the whole frame.** A template is passed at the client's scale (`TemplateScaler`), and the matcher is the legacy one, kept equal to it by `tests/parity/test_matching_parity.py`.

## Public API
<!-- public-api:start -->
Generated by `python -m maple_devtools.checks --write`. Do not edit between the markers.

| Module | Public names |
|---|---|
| `maple_vision.assets.registry` | `AssetError`, `AssetFault`, `AssetProblem`, `AssetRegistry`, `Decode` |
| `maple_vision.capture.backend` | `BackendState`, `CaptureBackend`, `ClientGeometry`, `FakeBackend`, `RawImage`, `crop_client` |
| `maple_vision.capture.client_dialog` | `ClientDialog`, `Desktop`, `WindowsDesktop`, `find_client_dialog` |
| `maple_vision.capture.replay` | `FrameFolderError`, `FrameFolderWriter`, `RecordedFrame`, `ReplayBackend`, `read_frames`, `read_image`, `read_index` |
| `maple_vision.capture.service` | `CaptureService`, `CaptureSettings`, `FrameTracker` |
| `maple_vision.capture.stats` | `CaptureSnapshot`, `CaptureStats`, `percentile` |
| `maple_vision.capture.unwritten` | `UnwrittenGate`, `has_unwritten_pixels`, `tile_centres`, `torn_tiles` |
| `maple_vision.capture.wgc` | `WgcWindowBackend`, `open_game_window` |
| `maple_vision.capture.window` | `exists`, `find_game_window`, `is_minimised`, `make_dpi_aware`, `measure` |
| `maple_vision.encoding` | `encode_jpeg`, `encode_png` |
| `maple_vision.frames` | `Frame`, `FrameBuffer`, `FrameTap`, `as_image` |
| `maple_vision.matching.fingerprint` | `dhash`, `distance`, `resembles` |
| `maple_vision.matching.gray` | `GrayCache`, `to_gray` |
| `maple_vision.matching.region` | `crop`, `named_region` |
| `maple_vision.matching.scale` | `TemplateScaler`, `at_reference`, `resize_template`, `scale_offset` |
| `maple_vision.matching.search` | `Hit`, `find_all`, `fits`, `refine_peak`, `score_map` |
| `maple_vision.minimap.box` | `Box` |
| `maple_vision.minimap.cache` | `MapBoxStore` |
| `maple_vision.minimap.calibration` | `Calibration`, `CalibrationContext`, `CalibrationSettings`, `GamePhase`, `MinimapCalibrator`, `Source` |
| `maple_vision.minimap.finder` | `FinderSettings`, `find_border`, `find_by_sides`, `measure`, `picture_box`, `plausible`, `search_area` |
| `maple_vision.minimap.player` | `MatchSettings`, `PlayerMatcher`, `PlayerPosition`, `relative` |
| `maple_vision.minimap.rune` | `RuneFinder`, `only_the_symbols_colour` |
| `maple_vision.minimap.tracker` | `MinimapSnapshot`, `MinimapTracker`, `OutputSlot`, `TrackContext`, `TrackerOutput`, `TrackerSettings` |
| `maple_vision.notices.dialogs` | `Dialog`, `DialogFinder`, `Found`, `middle` |
| `maple_vision.notices.meso_cap` | `BannerFinder`, `BannerMatch`, `MesoCapDetector`, `as_recorded`, `red_text` |
<!-- public-api:end -->

## Dependencies
- **Depends on:** `maple-contracts`, `maple-core`, `numpy`, `opencv-python-headless`, and `windows-capture` on Windows.
- **Imports from maple:** `maple_contracts`, `maple_core` (enforced by import-linter).

## Tests
`uv run pytest packages/vision` runs on any platform with fake and replay backends. The WGC backend is exercised on Windows only. Benchmarks: `uv run pytest packages/vision -m bench`. The asset registry against the legacy sprite loader: `uv run pytest tests/parity/test_asset_registry_parity.py`; against the legacy screenshot-template loader: `uv run pytest tests/parity/test_template_registry_parity.py`; on a game machine's own files: `tests/live/assets`. The dialogs, the max meso message, the rune and the client's error box against the legacy notifier: `uv run pytest tests/parity/test_watchers_parity.py tests/parity/test_client_dialog_parity.py`.
