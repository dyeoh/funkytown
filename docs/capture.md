# Capture System

## Overview

The Capture module (`src/modules/capture.py`) provides screen capture with automatic backend selection and adaptive frame rate. It captures the game window, detects the minimap, tracks player position via template matching, and shares frame data with all other modules.

## Architecture

### 3-Tier Backend Chain

Backend selection happens at import time with automatic fallback. Backends undergo **runtime validation** at startup — if they import successfully but fail to capture frames (bettercam on Hyper-V, WGC DirectX errors), they fall through to the next backend automatically. Additionally, if a backend starts failing **during operation** (3 consecutive screenshot failures), `_next_backend()` switches to the next backend in the chain without restarting. All paths converge on `_fallback_to_mss()` as the final safety net.

| Priority | Backend | API | Best For | Limitation |
|----------|---------|-----|----------|------------|
| 1 | **bettercam** | DXGI Desktop Duplication | Bare metal, highest FPS | DXGI duplicator can go stale on Hyper-V GPU-PV VMs; monkey-patches recover automatically |
| 2 | **windows-capture** | Windows Graphics Capture (WGC) | VMs, DWM compositor | Requires Windows 10 1903+; DirectX errors on some VM configs |
| 3 | **mss** | GDI BitBlt | Universal fallback | ~75 FPS max, highest CPU |

Import-time selection picks the first available backend and applies monkey-patches. Then `_create_backend()` validates bettercam with retry-capable test grabs before committing to it:

```python
# Import-time: picks first importable backend + applies patches
_CAPTURE_BACKEND = None
try:
    import bettercam
    _CAPTURE_BACKEND = 'bettercam'
    # Monkey-patches applied here (see below)
except (ValueError, OSError, ImportError):
    ...

# Runtime: _create_backend() validates with retries
def _create_backend(self):
    if _CAPTURE_BACKEND == 'bettercam':
        camera = bettercam.create(output_color="BGRA")
        for attempt in range(BETTERCAM_TEST_RETRIES):  # 3
            try:
                test_frame = camera.grab()
                if test_frame is not None:
                    cv2.cvtColor(test_frame, cv2.COLOR_BGRA2BGR)
                self.camera = camera
                return
            except Exception:
                time.sleep(BETTERCAM_TEST_DELAY)  # 0.5s
        # Fall through to WGC → mss
```

### Hyper-V VM Patches (bettercam monkey-patches)

bettercam's DXGI calls can return `E_INVALIDARG (0x80070057)` on Hyper-V VMs when the duplicator state goes stale (GPU-PV driver changes, display mode switches). Four monkey-patches are applied at import time to handle this:

| Patch | Target | What It Does |
|-------|--------|--------------|
| `Duplicator.__post_init__` | `E_INVALIDARG` from `DuplicateOutput` during construction | Retries up to 5 times with 300ms delays and output desc refresh between attempts |
| `Duplicator.update_frame` | `E_INVALIDARG` from `AcquireNextFrame` during grabs | Returns `False` (same as `ACCESS_LOST`), triggering `_on_output_change` recovery |
| `BetterCam._on_output_change` | Infinite retry loop in upstream code | Caps at 5 attempts with 300ms delays; raises on persistent failure so fallback chain continues |
| `BetterCam.__del__` | `AttributeError` during interpreter shutdown | Suppresses errors when `is_capturing` attr is missing |

Recovery flow on VMs — two failure points are handled:

**During construction** (`bettercam.create()`):
1. `Duplicator.__post_init__` calls `DuplicateOutput` → gets `E_INVALIDARG`
2. Patch retries with `output.update_desc()` between attempts (refreshes DXGI output state)
3. `_create_backend` retries the full `create() + grab()` cycle up to 3 times with 1s delays
4. Between retries, the `DXFactory` singleton is destroyed and recreated — this obtains fresh DXGI adapters, D3D devices, and `IDXGIOutput1` COM pointers (just clearing the camera cache reuses the same stale interfaces)

**During operation** (`camera.grab()`):
1. `update_frame()` → `AcquireNextFrame` gets `E_INVALIDARG` → returns `False`
2. `_grab()` sees `False` → calls `_on_output_change()`
3. `_on_output_change` releases and rebuilds the duplicator + stage surface (up to 5 attempts)
4. Next `grab()` uses the fresh duplicator

### WGC Camera Adapter

The `_WGCCamera` class wraps the windows-capture callback API into bettercam's synchronous `grab(region=)` interface:

- Uses **monitor capture** (not window capture) so coordinates match bettercam exactly
- Frames arrive via callback on a dedicated thread, copied to avoid Rust buffer invalidation
- Thread-safe retrieval via `grab()` with optional screen-space region cropping
- `start()` / `grab(region=)` / `release()` match bettercam's camera interface

```python
class _WGCCamera:
    def __init__(self):
        self._frame = None
        self._lock = threading.Lock()
        # WindowsCapture with monitor_index=1 (primary monitor)

    def grab(self, region=None):
        with self._lock:
            frame = self._frame
        if frame is None:
            return None
        if region:
            left, top, right, bottom = region
            return frame[top:bottom, left:right]
        return frame
```

### Adaptive FPS

The capture loop dynamically adjusts frame rate based on bot state:

| State | FPS | Rationale |
|-------|-----|-----------|
| ENABLED (active) | 60 | Full speed for real-time detection |
| IDLE / other | 15 | Reduce CPU while monitoring |

## How It Works

### Capture Loop

1. **Frame acquisition** — Grabs a screen region covering the game window via the selected backend
2. **BGRA→BGR conversion** — Converts 4-channel BGRA output (bettercam/wgc) to 3-channel BGR so all downstream `cv2` calls work uniformly
3. **Minimap detection** — Locates the minimap within the frame using template matching
3. **Player tracking** — Finds the player marker on the minimap via template matching with sub-pixel refinement (parabolic interpolation)
4. **Position calculation** — Converts pixel coordinates to relative position (0.0–1.0) via `convert_to_relative()`
5. **Frame sharing** — Stores the frame in `config.capture.frame` for use by Notifier, RuneSolver, and detection modules

### Sub-Pixel Position Detection

Template matching uses parabolic refinement (`_subpixel_refine()` in `src/common/utils.py`) to achieve ~0.001 relative position resolution from integer pixel matches on the ~238px minimap:

```python
def _subpixel_refine(result, py, px):
    # Fit parabola to 3-point correlation neighborhood
    left, center, right = result[py, px-1], result[py, px], result[py, px+1]
    denom = 2.0 * (left - 2.0 * center + right)
    sub_x = px - (left - right) / denom
    # Same for Y axis
```

### High-Resolution Timer

Windows system timer is set to 1ms resolution at startup (`timeBeginPeriod(1)` in `main.py`) so `time.sleep()` calls throughout the capture and movement systems are accurate to ~1ms instead of the default ~15ms.

### Runtime Backend Failover

If a backend fails repeatedly during operation (e.g. GPU driver reset, display disconnect), the system automatically switches to the next backend without requiring a restart:

1. `screenshot()` tracks consecutive failures via `_screenshot_failures`
2. After `MAX_SCREENSHOT_FAILURES` (3) consecutive failures, `_next_backend()` is called
3. The old camera is released and the next backend in the chain is activated
4. The failure counter resets and capture continues seamlessly

## Configuration

| Setting | Default | Description |
|---------|---------|-------------|
| Adaptive FPS | 60/15 | Active/idle frame rates |
| MAX_SCREENSHOT_FAILURES | 3 | Consecutive failures before backend switch |
| Monitor index | 1 | Primary monitor (WGC backend) |
| DPI awareness | Enabled | `SetProcessDPIAware()` on startup |

## Key Files

| File | Purpose |
|------|---------|
| [src/modules/capture.py](../src/modules/capture.py) | Main capture module with backend selection, `_WGCCamera` adapter, capture loop |
| [src/common/utils.py](../src/common/utils.py) | `_subpixel_refine()`, `multi_match()`, `convert_to_relative()` |
| [main.py](../main.py) | `timeBeginPeriod(1)` high-resolution timer setup |
