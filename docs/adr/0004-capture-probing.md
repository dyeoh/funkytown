# ADR-0004: One capture backend with a health check, client-area coordinates

- **Status:** accepted, amended 2026-12-14 (the decision below replaces the three-backend prober)
- **Date:** 2026-11-27

## Context
- **Three capture methods were tried:** WGC (Windows Graphics Capture), DXGI Desktop Duplication and GDI.
- **Measured on the fleet** (`src/modules/capture_bench.py`, November 2026): DXGI fails on Hyper-V GPU-PV VMs ("access lost", black frames); GDI is slower and staler; WGC capture of the game *window* was the fastest and freshest. Legacy removed everything else.
- **Unwritten images:** on GPU-PV about 15% of WGC images arrive with part of the buffer unwritten (zero alpha).
- **Click accuracy:** window borders and DPI scaling shifted clicks whenever the window frame and the client area were mixed up.

## Decision
- **One production backend:** WGC window capture. The `CaptureBackend` protocol stays, with a replay backend (frames from a recorded folder) and a fake for tests.
- **Two stages (ADR-0003):** the library's callback crops the client area, copies it and rejects unwritten images; the `CaptureWorker` converts to BGR and publishes a read-only `Frame` (image, sequence number, capture time) into the single-slot `FrameBuffer`.
- **Consumers wait on the buffer** for a frame newer than the one they have. Nobody polls. A solver that needs every frame for a burst registers a tap for its duration.
- **Health check in place of a prober:** the capture service restarts the session when the window is recreated or closed, when no image arrives while the window is visible, or after a run of unwritten images. It re-measures the window when the display changes.
- **Unwritten-image rule:** an image with some, not all, pixels at zero alpha is dropped, at most ten in a row. The black-tile rule is a diagnostic only: it fired on about 45% of normal images.
- **Cropping:** frames are always the client area. The process is per-monitor DPI aware, and a minimised window (zero client size) is not captured.
- **Coordinates:** all coordinates in contracts and vision are client-area pixels. Only the input backend converts them to screen coordinates, at dispatch.

## Consequences
- One code path to keep fast and correct; its numbers are in `docs/standards/performance.md`.
- Bare metal uses the same backend. If a machine turns up where WGC window capture fails, a second backend is added behind the protocol, with its own measurements.
- The selected backend and its statistics are reported in the status snapshot and in `FrameStats` events.

## Alternatives considered
- **A prober choosing among three backends at run time** (the original decision): two of the three were measured as unusable or worse on every machine we have.
- **Screen coordinates in contracts:** brittle under DPI scaling and window moves.
