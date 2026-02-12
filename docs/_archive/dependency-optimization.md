# Dependency Optimization

## Problem Statement

Three dependencies had better-performing or lighter-weight alternatives available:

1. **`mss`** (screen capture) — uses legacy GDI BitBlt, capped at ~75 FPS with ~8-12ms latency per grab
2. **`pygame`** (audio) — entire game engine (~30 MB) imported solely for `mixer.music` to play alert MP3s, adding ~200-400ms to startup
3. **`keyboard`** (key state) — installs a system-wide `WH_KEYBOARD_LL` hook with a buggy `atexit` handler that could block keyboard input system-wide after exit

## Root Cause

- **mss**: BitBlt is a Windows GDI function from the 1990s. DXGI Desktop Duplication (available since Windows 8) provides direct GPU framebuffer access with significantly lower latency and higher throughput.
- **pygame**: SDL initialization overhead is unnecessary when the only feature used is MP3/WAV playback. The `miniaudio` C library provides the same capability with 1/30th the install size.
- **keyboard**: The `WH_KEYBOARD_LL` hook is a low-level keyboard hook that intercepts all keyboard input system-wide. For simple "is this key pressed?" queries, Win32 `GetAsyncKeyState` reads the key state table directly without any hooks.

## Solution

### 1. Screen capture: 3-tier backend chain

**Affected files:** `src/modules/capture.py`, `src/detection/detection.py`

**Architecture:**

Capture uses a priority chain — the first available backend wins:

| Priority | Backend | API | Use case | FPS | Latency |
|----------|---------|-----|----------|-----|---------|
| 1st | `bettercam` | DXGI Desktop Duplication | Bare metal / full GPU | ~240+ | ~3-5ms |
| 2nd | `windows-capture` | WGC (DWM compositor) | Hyper-V VMs with GPU-PV | ~240+ | Low |
| 3rd | `mss` | GDI BitBlt | Universal fallback | ~75 | ~8-12ms |

**Why 3 tiers:**
- `bettercam` uses `IDXGIOutputDuplication` which requires direct DXGI 1.2 access. On Hyper-V GPU-PV VMs, the paravirtualized GPU driver doesn't implement this — `bettercam.create()` throws `ValueError`/`OSError`.
- `windows-capture` uses Windows Graphics Capture (WGC), which captures through the DWM compositor. DWM is operational on GPU-PV VMs (it's how the desktop renders), so WGC works where DXGI DD fails.
- `mss` is the universal GDI BitBlt fallback — works everywhere but is CPU-bound and slowest.

**What changed (original mss → bettercam migration):**
- Replaced `mss.mss()` context manager + `sct.grab(dict)` with `bettercam.create()` + `camera.grab(region=tuple)`
- `bettercam` returns numpy arrays natively (BGRA format) — no `np.asarray()` wrapper needed
- Removed `mss.windows.CAPTUREBLT = 0` hack (not needed with DXGI)
- `bettercam.grab()` returns `None` when no new frame has been rendered; the code falls back to the previous frame
- Camera created once before the main loop (bettercam is a singleton per device/output)

**What changed (windows-capture WGC addition):**
- Added `_WGCCamera` adapter class in `capture.py` that wraps WGC's callback-based API into bettercam's synchronous `grab(region=)` interface
- Uses monitor capture (not window capture) so coordinate systems are identical across all 3 backends
- WGC runs on a dedicated thread via `start_free_threaded()`; `on_frame_arrived` callback copies each frame into a thread-safe buffer
- `grab(region=)` returns the latest buffered frame cropped to the requested screen-space region
- `draw_border=False` prevents WGC from showing a yellow capture indicator

**Performance impact:**
- Bare metal: ~240 FPS (bettercam, unchanged)
- Hyper-V VM: ~75 FPS → ~240+ FPS (mss → windows-capture)
- All backends: Camera created once instead of per-recalibration, eliminating bettercam singleton warnings

### 2. `pygame` → `miniaudio`

**Affected files:** `src/modules/notifier.py`

**What changed:**
- Replaced `pygame.mixer.init()` / `pygame.mixer.music` with a lightweight `_AudioPlayer` class wrapping `miniaudio`
- `_AudioPlayer` provides the same interface: `load(path)`, `set_volume(vol)`, `play(loops)`, `stop()`
- Audio decoding and playback run in a daemon thread using `miniaudio.PlaybackDevice`
- Supports the same formats: MP3, WAV, OGG, FLAC

**Performance impact:**
- Install size: ~30 MB → ~1 MB
- Import time: ~200-400ms → ~20ms (no SDL initialization)
- Runtime performance: identical (both use native C decoders)

### 3. `keyboard` → `ctypes GetAsyncKeyState`

**Affected files:** `src/common/key_state.py` (new), `src/common/vkeys.py`, `src/modules/listener.py`, `src/modules/notifier.py`, `src/gui/interfaces.py`, `src/modules/gui.py`, `main.py`

**What changed:**
- Created `src/common/key_state.py` with `is_pressed(key)` and `read_key()` functions using `ctypes.windll.user32.GetAsyncKeyState`
- Replaced all `import keyboard as kb` / `kb.is_pressed()` calls with `key_state.is_pressed()`
- Replaced `kb.read_key()` in GUI keybinding capture with `key_state.read_key()`
- Removed `keyboard.unhook_all()` from cleanup — no hooks to clean up
- Simplified `_cleanup_system_hooks()` to only handle interception driver cleanup

**Performance impact:**
- No system-wide hooks installed — eliminates the `WH_KEYBOARD_LL` hook entirely
- No risk of keyboard input blocking after crash/exit (the bug that required the atexit workaround)
- `GetAsyncKeyState` is a single Win32 call per key (~0.001ms) vs hook-based state tracking
- Zero dependencies — uses only `ctypes` (stdlib)

## Updated requirements.txt

**Removed:**
- `keyboard` — replaced by `src/common/key_state.py` (ctypes, no dependency)
- `pygame` — replaced by `miniaudio`

**Added:**
- `bettercam` — DXGI Desktop Duplication screen capture (primary)
- `windows-capture` — WGC screen capture via DWM compositor (Hyper-V fallback)
- `miniaudio` — lightweight audio playback

**Retained as fallback:**
- `mss` — GDI BitBlt screen capture (universal fallback if both bettercam and windows-capture fail)

## Testing

1. **Screen capture (bare metal)**: Verify minimap detection and player position tracking work at startup. Check that frame capture continues smoothly after alt-tabbing. Console should show `[Capture] Using bettercam`.
2. **Screen capture (Hyper-V VM)**: Same verification on a GPU-PV VM. Console should show `[Capture] Using windows-capture (WGC Desktop Compositor)`. If windows-capture is not installed, should fall back to `[Capture] Using mss`.
2. **Audio alerts**: Trigger a rune alert or other-player ping. Verify the siren alert plays and loops until Start/stop key is pressed.
3. **Key state polling**: Verify all hotkeys work (F3-F10). Test keybinding capture in GUI settings. Verify `release_all_keys()` correctly detects held keys.

## Related Issues

- `keyboard-hook-cleanup.md` — documents the original WH_KEYBOARD_LL bug that is now fully eliminated
- `performance-optimizations.md` — screen capture pipeline optimization
- `startup-optimizations.md` — faster startup from lighter imports
