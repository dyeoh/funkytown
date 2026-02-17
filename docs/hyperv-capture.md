# Hyper-V GPU Passthrough & bettercam Reliability

## Overview

bettercam uses DXGI Desktop Duplication, which captures the framebuffer at the OS level. On bare metal, this is fast and reliable. On Hyper-V VMs with GPU passthrough (GPU-PV), the virtual GPU driver exposes a **synthetic DXGI adapter** whose duplicator state can go stale unpredictably: display mode changes, VM checkpoint/resume, GPU-PV driver renegotiation, or VM resume after sleep all cause `E_INVALIDARG (0x80070057)` errors that break frame capture.

**Result:** bettercam may import successfully but fail at runtime, or capture stale/black frames silently.

## Current Mitigations

The Funkytown codebase already implements four monkey-patches applied at import time to handle the most common failure modes:

| Patch | Target | Mechanism |
|-------|--------|-----------|
| `Duplicator.__post_init__` | `E_INVALIDARG` during `bettercam.create()` | Retries `DuplicateOutput` up to 5 times with 300ms delays and `output.update_desc()` between attempts |
| `Duplicator.update_frame` | `E_INVALIDARG` during `camera.grab()` | Returns `False` (same as `ACCESS_LOST`), triggering `_on_output_change` recovery |
| `BetterCam._on_output_change` | Infinite retry loop | Caps at 5 attempts with 300ms delays; raises on persistent failure so fallback chain continues |
| `BetterCam.__del__` | Cleanup errors at interpreter shutdown | Suppresses `AttributeError` on missing `is_capturing` attr |

### Runtime Startup Validation

`_create_backend()` adds another layer: test-grab-and-validate on startup with a full 3-retry cycle. Between retries, the `DXFactory` singleton is destroyed and recreated, obtaining fresh DXGI adapters, D3D devices, and `IDXGIOutput1` COM pointers. This is crucial because **just clearing the camera cache reuses the same stale interfaces**.

```python
# Recreate the DXFactory singleton from scratch
_factory = getattr(bettercam, '__factory')
_factory._camera_instances.clear()
_DXF = type(_factory)
_DXF._instances.pop(_DXF, None)
setattr(bettercam, '__factory', _DXF())
```

### Automatic Backend Fallback

If bettercam exhausts all startup retries, the system automatically falls back to the next backend in the chain (WGC → mss). If bettercam fails **during operation** (3 consecutive screenshot failures), `_next_backend()` switches backends without restarting.

---

## Hyper-V Configuration: Improve Duplicator Stability

These settings reduce the frequency of stale duplicator errors on the VM side:

### 1. Disable Enhanced Session Mode

Enhanced Session uses RDP, which **completely breaks DXGI Desktop Duplication**. Use **Basic Session** instead (direct console without RDP), or use alternatives like Parsec/Moonlight that leave the console session attached.

```powershell
# Disable Enhanced Session via Hyper-V Manager
# Or programmatically (requires Host admin):
Set-VMConsoleAccess -ComputerName <HostName> -VMName <VMName> `
    -AllowConsoleConnection $false
```

### 2. Pin GPU Partition

Auto-negotiated GPU partitions cause renegotiation events that invalidate the DXGI duplicator. Use a fixed partition size:

```powershell
Set-VMGpuPartitionAdapter -VMName "YourVM" `
    -MinPartitionVRAM 80000000 `
    -MaxPartitionVRAM 100000000 `
    -OptimalPartitionVRAM 100000000
```

Check current allocation:
```powershell
Get-VMGpuPartitionAdapter -VMName "YourVM"
```

### 3. Disable Display Sleep/Timeout

Any display power state change kills the duplicator. Inside the VM:

```powershell
# Disable display sleep (AC power)
powercfg /change monitor-timeout-ac 0

# Disable standby
powercfg /change standby-timeout-ac 0

# Verify
powercfg /query SCHEME_CURRENT SUB_VIDEO VIDEOIDLEDETECT_SETTING
```

### 4. Use Fixed Resolution

Resizing the VM window or changing display resolution triggers `_on_output_change()`. On GPU-PV, the rebuild can fail or go stale. Keep the guest resolution fixed at a standard size (e.g., 1366×768).

### 5. Upgrade to Windows 11 22H2+

GPU-PV DXGI behavior improved significantly in Windows 11 22H2 and later. Windows 10 build 19045 (the last Windows 10 release) is the worst case for DXGI DD stability on GPU-PV.

---

## Application-Side Enhancements

### Silent Stale Frame Detection

The current patches handle **errors**, but DXGI DD can also silently return all-black frames without raising an exception. Add a watchdog that detects stale frames and proactively rebuilds the duplicator:

```python
import numpy as np

# In Capture._main loop, after _screenshot()
_stale_frame_count = 0
_STALE_FRAME_THRESHOLD = 5

def _screenshot(self):
    # ... existing capture code ...
    frame = self.camera.grab()
    
    # Detect stale duplicator (all-black frames)
    if frame is not None and np.max(frame) == 0:
        _stale_frame_count += 1
        if _stale_frame_count > _STALE_FRAME_THRESHOLD:
            try:
                self.camera._on_output_change()
                _stale_frame_count = 0
                print('[Capture] Stale duplicator detected; rebuilding...')
            except Exception as e:
                print(f'[Capture] Stale frame recovery failed: {e}')
                self._next_backend()
    else:
        _stale_frame_count = 0
```

### Hyper-V Detection & Forced Backend Selection

For maximum reliability on known Hyper-V VMs, detect the environment at startup and skip bettercam entirely, going straight to WGC (which uses the DWM compositor — GPU-PV-aware by design):

```python
def _is_hyperv_vm():
    """Detect Hyper-V VM via WMI."""
    try:
        result = subprocess.run(
            ['wmic', 'computersystem', 'get', 'model'],
            capture_output=True, text=True, timeout=5
        )
        return 'Virtual Machine' in result.stdout
    except Exception:
        return False

# In capture.py, at import time:
if _is_hyperv_vm():
    print('[Capture] Detected Hyper-V VM; skipping bettercam, using WGC')
    _CAPTURE_BACKEND = 'bypass_bettercam'  # Force WGC at initialization
```

---

## Recommendation: Choose the Right Backend for Your Environment

### Bare Metal
- Use **bettercam** (DXGI DD)
- Fastest, lowest latency, best for high-speed input response
- Current patches + runtime validation are sufficient

### Hyper-V with GPU-PV (Windows 10)
- **Use WGC** (windows-capture) — bettercam is not reliable enough
- DWM compositor is GPU-PV-aware; no stale duplicator states
- FPS is similar to bettercam; latency is acceptable
- Either auto-fallback via `MAX_SCREENSHOT_FAILURES`, or detect VM at startup and force WGC

### Hyper-V with GPU-PV (Windows 11 22H2+)
- Try **bettercam first** with current patches
- If failures occur, fall back to WGC
- Improved DXGI DD stability on newer Windows 11 makes this viable

### Nested/Synthetic GPU (no passthrough)
- **Use mss** (GDI BitBlt)
- No access to DXGI; WGC may fail with DirectX errors
- ~75 FPS max is acceptable for automation (input doesn't benefit from 120+ FPS)

---

## Troubleshooting Checklist

| Symptom | Likely Cause | Fix |
|---------|--------------|-----|
| `E_INVALIDARG` at startup | GPU-PV duplicator stale at boot | Check Windows version; `_create_backend()` retries should handle this |
| Frequent backend switches mid-session | Display/GPU renegotiation; stale frames | Disable display sleep; pin GPU partition; check for unfocused window |
| All-black frames but no errors | Silent duplicator staleness | Enable the stale frame watchdog (see above) |
| Enhanced Session → immediate failure | RDP breaks DXGI DD | Switch to Basic Session |
| `wmic computersystem` hangs on VM startup | WMI slow in some VM configs | Skip VM detection; let auto-fallback handle it |

---

## Key Files

| File | Purpose |
|------|---------|
| [src/modules/capture.py](../src/modules/capture.py) | Monkey-patches, `_create_backend()`, `_next_backend()`, `_WGCCamera` adapter |
| [docs/capture.md](./capture.md) | General capture system architecture and 3-tier backend chain |

---

## References

- DXGI Desktop Duplication: https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/desktop-dup-api
- Windows Graphics Capture: https://learn.microsoft.com/en-us/windows/uwp/audio-video-camera/simple-imft-video-capture
- Hyper-V GPU-PV driver: https://learn.microsoft.com/en-us/virtualization/hyper-v-on-windows/user-guide/gpu-passthroughs
