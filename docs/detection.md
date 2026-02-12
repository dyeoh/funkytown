# Detection System

## Overview

The detection system provides computer vision capabilities for reading game state from screen captures. It handles template matching for UI elements, rune arrow detection via a TensorFlow model and local CV, and minimap analysis for player/object tracking.

## Architecture

### Template Matching Pipeline

`src/common/utils.py` provides `multi_match()` — the core CV function used across all modules:

1. **ROI cropping** — Never searches the full frame; callers provide a region of interest
2. **dHash pre-screen** — Optional perceptual hash check to skip unchanged frames (64-bit hamming distance)
3. **Template matching** — `cv2.matchTemplate()` with `TM_CCOEFF_NORMED`
4. **Thresholding** — Configurable confidence threshold per template
5. **Non-Maximum Suppression (NMS)** — Eliminates overlapping detections using IoU-based suppression
6. **Sub-pixel refinement** — Parabolic interpolation on the 3-point correlation neighborhood for ~0.1–0.3 pixel accuracy

### Template Organization

Templates are loaded at module import time from `assets/`:

| Category | Examples | Used By |
|----------|----------|---------|
| UI elements | Revive dialog, Ardent popup, max meso, end chat | Notifier |
| Minimap markers | Rune symbol, other players | Notifier |
| Menu elements | Quickslot menu icon, character header | Bot |
| Game state | World map icon, exposed indicator | Notifier |

Thresholds are stored in a centralized `thresholds` dict in `src/common/templates.py`.

### Frame Differencing

For high-frequency checks (rune detection, other-player detection), dHash-based frame differencing avoids redundant template matching on unchanged minimap regions:

```python
# 64-bit perceptual hash — fast, rotation-invariant
hash_current = dhash(minimap_crop)
if hamming_distance(hash_current, hash_previous) < threshold:
    skip  # Frame hasn't changed enough
```

## Rune Solver

The rune solver (`src/modules/rune_solver.py`) provides two backends, selectable via GUI:

### API Solver (default)

Sends the rune puzzle screenshot to an external solver service at `RUNE_SOLVER_BASE_URL` (default: `http://127.0.0.1:8001`):

1. Captures rune region from existing frame (`config.capture.frame[143:371, 381:957]`)
2. Encodes as PNG and POST to `/solve` endpoint
3. Returns arrow directions list (e.g., `['up', 'down', 'left', 'right']`)

### Local Solver

Uses OpenCV gradient analysis without external dependencies:

1. **Capture** — Crops rune region from existing capture frame (no separate screen grab)
2. **Preprocessing** — Color-agnostic gradient detection using Sobel operators on grayscale
3. **Arrow detection** — Traces gradient flow to determine arrow direction
4. **Contour fallback** — If gradient tracing fails, falls back to contour analysis
5. **Validation** — Expects exactly 4 arrows; retries on fewer

### TensorFlow Model (Legacy)

A saved TensorFlow model at `assets/models/rune_model_rnn_filtered_cannied/` provides arrow classification via `src/detection/detection.py`:

1. **Color filtering** — HSV mask isolating orange-to-green range
2. **Edge detection** — Canny edge detection on filtered image
3. **Inference** — TF `serving_default` signature produces bounding boxes + classes
4. **Filtering** — Confidence threshold (`MIN_CONFIDENCE = 0.5`), max 4 detections

The label map (`assets/label_map.pbtxt`) maps class IDs to arrow directions.

## How It Works

### Rune Detection Flow (Notifier)

1. Color-filter minimap crop for rune symbol (HSV range: orange-red)
   - `filter_color()` auto-converts BGRA→BGR before HSV conversion (handles bettercam's 4-channel output)
2. Template match against `RUNE_TEMPLATE`
3. If found, record rune position and alert bot
4. Bot navigates to rune, interacts, then solver runs

### Other Player Detection (Notifier)

1. Color-filter minimap crop for other-player markers (HSV range: red)
   - Same BGRA→BGR handling as rune detection
2. Template match against `OTHER_TEMPLATE`
3. If found, trigger channel change

### Death/Revival Detection (Notifier)

1. Template match current frame against `REVIVE_TEMPLATE`
2. If matched, enter REVIVING state and handle revival dialog

### Click Verification

`src/common/click_verify.py` uses ROI pixel-change detection to verify UI clicks actually registered (see [input.md](input.md) for details).

## Configuration

| Setting | Location | Description |
|---------|----------|-------------|
| Rune Solver Mode | GUI > Automation | `'api'` or `'local'` |
| RUNE_SOLVER_BASE_URL | Environment variable | API endpoint (default: `http://127.0.0.1:8001`) |
| MIN_CONFIDENCE | `detection.py` | TF model confidence threshold (0.5) |
| Template thresholds | `src/common/templates.py` | Per-template match confidence |

## Key Files

| File | Purpose |
|------|---------|
| [src/modules/rune_solver.py](../src/modules/rune_solver.py) | Rune solver dispatch, API and local solver backends |
| [src/detection/detection.py](../src/detection/detection.py) | TensorFlow arrow detection model |
| [src/common/utils.py](../src/common/utils.py) | `multi_match()`, NMS, sub-pixel refinement, color filtering |
| [src/common/templates.py](../src/common/templates.py) | Template images and threshold configs |
| [assets/models/](../assets/models/) | TF saved model for rune arrow classification |
