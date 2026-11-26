# ADR-0004: Capture backends chosen by probing, client-area coordinates

- **Status:** accepted
- **Date:** 2026-11-27

## Context
- **Three capture backends exist:**
  - WGC (Windows Graphics Capture);
  - DXGI Desktop Duplication (bettercam);
  - GDI (mss).
- **Behaviour differs by device:**
  - DXGI returns `ACCESS_LOST` or black frames on Hyper-V GPU-PV VMs without a display and after session changes.
  - WGC works on bare metal and on GPU-PV, and captures the client area.
  - GDI always works but is slower.
- **Legacy:** switched to WGC by default with client-area measurement (refactor-login-flow) and falls back after N empty grabs.
- **Click accuracy:** window borders and DPI scaling shifted clicks whenever the window frame and the client area were mixed up.

## Decision
- **Interface:** one `CaptureBackend` protocol with WGC, DXGI and GDI implementations.
- **Probing:**
  - On first run and whenever the device changes, the prober tests each backend in order (default WGC, DXGI, GDI).
  - Each backend gets 30 frames and must pass four checks: frames are not black, the size matches the client rect, frames aren't stale (the content changes), and p95 latency is within budget.
  - The best passing backend is kept, and the result is cached per device.
- **Re-probing:** after 3–5 consecutive bad frames, and immediately on `WM_DISPLAYCHANGE` or session connect/disconnect.
- **Cropping:** frames are always the client area (`GetClientRect` + `ClientToScreen`).
- **Coordinates:** all coordinates in contracts and vision are client-area pixels. Only the input backend converts them to screen coordinates, at dispatch.

## Consequences
- The same agent binary works on bare metal and on VMs without per-device configuration.
- The probe adds about 1–2 s at startup. The selected backend is reported in `/v1/status` and in `FrameStats` events.

## Alternatives considered
- **A fixed backend per deployment:** breaks silently when drivers or sessions change.
- **Screen coordinates in contracts:** brittle under DPI scaling and window moves.
